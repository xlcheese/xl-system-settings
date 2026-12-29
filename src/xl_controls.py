"""Quick controls for the Overview. Each one appears only if this computer has it."""

import glob
import math
import os
import sys

import gi
from gi.repository import Gdk, Gio, GLib, GObject, Gtk, Pango

import xl_timing

DBUS_FLAGS = Gio.DBusCallFlags.NO_AUTO_START
COLOR_SCHEMA = "org.cinnamon.settings-daemon.plugins.color"
NOTIFICATION_SCHEMA = "org.cinnamon.desktop.notifications"
LOWEST_BRIGHTNESS = 5  # 0 turns some laptop screens completely off


CSS = b"""
toolbar.xl-bar { padding: 0; border: none; background: none; box-shadow: none; }
toolbar.xl-bar button { padding: 4px; margin: 0; }
toolbar.xl-favorite button { padding: 4px 1px; }
toolbar.xl-favorite label { padding: 0; }
flowbox.xl-grid > flowboxchild { padding: 0; }
.xl-grid progressbar trough { min-width: 50px; }
button.xl-plain, button.xl-plain:hover, button.xl-plain:active {
    background: none; border-color: transparent; box-shadow: none; }
frame.xl-card, frame.xl-card > border { border-radius: 8px; }
"""


def load_css():
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    Gtk.IconTheme.get_default().append_search_path(
        os.path.join(os.path.dirname(os.path.realpath(__file__)), "icons"))


# Icon that may be missing -> the one that comes with this program
OWN_ICONS = {"emblem-ok-symbolic": "xl-ok-symbolic"}


def find_icon(name):
    """The name under which this computer has the icon.

    Icon themes drop icons now and then. Mint's own set has most of them with
    "xsi-" in front, and a few come with this program.
    """
    theme = Gtk.IconTheme.get_default()
    for candidate in (name, f"xsi-{name}"):
        if theme.has_icon(candidate):
            return candidate
    return OWN_ICONS.get(name, name)  # has_icon() does not see these


def toolbar_button(content):
    """A real toolbar button, so that the theme draws it like one.

    Returns (widget to place, button to connect to).
    """
    bar = Gtk.Toolbar(show_arrow=False, valign=Gtk.Align.CENTER)
    bar.get_style_context().add_class("xl-bar")
    item = Gtk.ToolButton(icon_widget=content)
    item.set_expand(True)
    bar.insert(item, 0)
    button = item.get_child()
    button.set_can_focus(True)
    return bar, button


class Link(Gtk.Box):
    """An icon with a name and a line of detail. Clicking any of it opens something.

    Only the icon lights up, so every row looks the same whatever its text.
    Without an action it looks the same, but does not react.
    """

    def __init__(self, icon, name, action=None, tooltip=None, lines_up=True):
        super().__init__(valign=Gtk.Align.CENTER)
        self.action = action
        self.icon = Gtk.Image()
        self.set_icon(icon)
        bar, self.button = toolbar_button(self.icon)
        self.button.get_accessible().set_name(name)
        self.pack_start(bar, False, False, 0)

        # The space before the text belongs to the text, so there is no gap in the link.
        labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER,
                         margin_start=5)
        self.name = Gtk.Label(label=name, xalign=0, ellipsize=Pango.EllipsizeMode.END if lines_up
                              else Pango.EllipsizeMode.NONE)
        labels.pack_start(self.name, False, False, 0)
        self.detail = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.detail.get_style_context().add_class("dim-label")
        self.detail.set_no_show_all(True)
        labels.pack_start(self.detail, False, False, 0)
        text = Gtk.EventBox(visible_window=False)
        text.add(labels)
        self.pack_start(text, True, True, 0)

        self.set_tooltip_text(tooltip)
        if action is None:
            # Not "insensitive", which would draw the icon gray.
            self.button.get_style_context().add_class("xl-plain")
            self.button.set_can_focus(False)
        else:
            self.button.connect("clicked", self.clicked)
            text.connect("enter-notify-event", self.on_text_hover, True)
            text.connect("leave-notify-event", self.on_text_hover, False)
            text.connect("button-release-event", self.on_text_release)
        self.show_all()

    def clicked(self, *_args):
        self.action()

    def on_text_hover(self, _text, _event, inside):
        if inside:
            self.button.set_state_flags(Gtk.StateFlags.PRELIGHT, False)
        else:
            self.button.unset_state_flags(Gtk.StateFlags.PRELIGHT)

    def on_text_release(self, text, event):
        size = text.get_allocation()
        if event.button == 1 and 0 <= event.x < size.width and 0 <= event.y < size.height:
            self.clicked()
            return True
        return False

    def set_icon(self, name):
        self.icon.set_from_icon_name(find_icon(name), Gtk.IconSize.LARGE_TOOLBAR)
        self.icon.set_pixel_size(24)  # some themes have only a very large version of an icon

    def set_name_text(self, text):
        self.name.set_text(text)
        self.button.get_accessible().set_name(text)

    def set_detail(self, text):
        self.detail.set_text(text or "")
        self.detail.set_visible(bool(text))


class Busy(Gtk.DrawingArea):
    """A small "please wait" animation that is cheap to draw.

    Gtk.Spinner redraws on every frame of the screen. Without graphics
    acceleration, as in a virtual machine, that can take all the time there
    is, and nothing else in the window gets a turn.
    """

    DOTS = 8

    def __init__(self):
        super().__init__(valign=Gtk.Align.CENTER)
        self.set_size_request(16, 16)
        self.timer = 0
        self.position = 0
        self.connect("draw", self.on_draw)
        self.connect("destroy", lambda *_: self.stop())

    def start(self):
        if not self.timer:
            self.timer = GLib.timeout_add(200, self.advance)
            self.queue_draw()

    def stop(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
            self.queue_draw()

    def advance(self):
        self.position = (self.position + 1) % self.DOTS
        self.queue_draw()
        return GLib.SOURCE_CONTINUE

    def on_draw(self, _area, context):
        if not self.timer:
            return
        style = self.get_style_context()
        color = style.get_color(style.get_state())
        size = min(self.get_allocated_width(), self.get_allocated_height())
        for dot in range(self.DOTS):
            angle = 2 * math.pi * dot / self.DOTS
            age = (self.position - dot) % self.DOTS
            context.set_source_rgba(color.red, color.green, color.blue, 1 - 0.85 * age / self.DOTS)
            context.arc(size / 2 + math.cos(angle) * size * 0.38,
                        size / 2 + math.sin(angle) * size * 0.38, size * 0.09, 0, 2 * math.pi)
            context.fill()


def log(name, error):
    print(f"Quick control {name}: {error}", file=sys.stderr)


class Control(Gtk.FlowBoxChild):
    """An icon, a name, a line of detail, and possibly a switch or a slider."""

    opener = None  # set by QuickControls: opener(pages) returns an action, or None

    def __init__(self, icon, name, *pages):
        super().__init__(can_focus=False)
        self.updating = False
        self.name = name
        self.box = Gtk.Box(spacing=6, margin_top=4, margin_bottom=4, margin_start=4, margin_end=12)
        self.link = Link(icon, name, Control.opener(pages), "Open settings", lines_up=False)
        self.detail = self.link.detail
        self.box.pack_start(self.link, False, True, 0)
        self.add(self.box)
        self.box.show_all()
        self.set_no_show_all(True)  # hidden until the hardware is found

    def set_icon(self, name):
        self.link.set_icon(name)

    def set_detail(self, text):
        self.link.set_detail(text)

    def add_switch(self):
        self.switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.switch.get_accessible().set_name(self.name)
        self.switch.connect("notify::active", self.on_switch)
        self.box.pack_end(self.switch, False, False, 0)
        self.switch.show()

    def show_switch(self, active):
        self.updating = True
        self.switch.set_active(active)
        self.updating = False

    def on_switch(self, switch, _param):
        if not self.updating:
            self.change(switch.get_active())

    def add_slider(self, lowest):
        self.slider = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lowest, 100, 5)
        self.slider.set_draw_value(False)
        self.slider.get_accessible().set_name(self.name)
        self.slider.connect("value-changed", self.on_slider)
        # Scrolling the page must not change a slider under the pointer.
        self.slider.connect("scroll-event", lambda widget, _event:
                            GObject.signal_stop_emission_by_name(widget, "scroll-event"))
        self.box.pack_end(self.slider, True, True, 0)
        self.slider.show()

    def show_slider(self, value):
        if abs(self.slider.get_value() - value) >= 1:
            self.updating = True
            self.slider.set_value(value)
            self.updating = False

    def on_slider(self, slider):
        if not self.updating:
            self.change(slider.get_value())


class SettingControl(Control):
    """A switch for one of Cinnamon's own settings."""

    def __init__(self, icon, name, page, schema, key, inverted=False):
        super().__init__(icon, name, page)
        self.add_switch()
        found = Gio.SettingsSchemaSource.get_default().lookup(schema, True)
        if found is None or not found.has_key(key):
            return
        self.key, self.inverted = key, inverted
        self.settings = Gio.Settings(schema_id=schema)
        self.settings.connect(f"changed::{key}", self.update)
        self.update()
        self.show()

    def update(self, *_args):
        self.show_switch(self.settings.get_boolean(self.key) != self.inverted)

    def change(self, active):
        self.settings.set_boolean(self.key, active != self.inverted)


class Volume(Control):
    def __init__(self):
        super().__init__("audio-x-generic-symbolic", "Volume", "sound")
        self.add_slider(0)
        self.stream = None
        self.changing = False
        self.handlers = []
        gi.require_version("Cvc", "1.0")
        from gi.repository import Cvc
        self.ready = Cvc.MixerControlState.READY
        self.mixer = Cvc.MixerControl(name="xl-system-settings")
        self.mixer.connect("state-changed", self.find_stream)
        self.mixer.connect("default-sink-changed", self.find_stream)
        # In front of the slider, like Mint's own sound menu.
        self.mute_icon = Gtk.Image()
        bar, self.mute = toolbar_button(self.mute_icon)
        self.mute.connect("clicked", self.on_mute)
        self.box.pack_start(bar, False, False, 0)
        bar.show_all()
        self.mixer.open()

    def find_stream(self, *_args):
        for handler in self.handlers:
            self.stream.disconnect(handler)
        self.handlers = []
        self.stream = self.mixer.get_default_sink() if self.mixer.get_state() == self.ready else None
        if self.stream is not None:
            self.handlers = [self.stream.connect(f"notify::{name}", self.update)
                             for name in ("volume", "is-muted")]
            self.update()
        self.set_visible(self.stream is not None)

    def update(self, *_args):
        if self.changing:
            return
        muted = self.stream.get_is_muted()
        # Not get_volume(), which Mint 27 does not have.
        value = 0 if muted else round(self.stream.props.volume / self.mixer.get_vol_max_norm() * 100)
        level = "muted" if value == 0 else "low" if value < 34 else "medium" if value < 67 else "high"
        self.mute_icon.set_from_icon_name(
            find_icon(f"audio-volume-{level}-symbolic"), Gtk.IconSize.BUTTON)
        self.mute.set_tooltip_text("Unmute" if muted else "Mute")
        self.show_slider(min(value, 100))

    def change(self, value):
        # These calls report back at once, while only half of the change is made.
        self.changing = True
        if self.stream.get_is_muted() != (value == 0):
            self.stream.change_is_muted(value == 0)
        self.stream.set_volume(int(value * self.mixer.get_vol_max_norm() / 100))
        self.stream.push_volume()
        self.changing = False

    def on_mute(self, _button):
        self.stream.change_is_muted(not self.stream.get_is_muted())


class ProxyControl(Control):
    """A control that follows one D-Bus object, whenever its service is running."""

    def follow(self, bus, name, path, interface):
        self.proxy = None

        def ready(_source, result):
            try:
                self.proxy = Gio.DBusProxy.new_for_bus_finish(result)
            except GLib.Error as e:
                log(self.name, e)
                return
            self.proxy.connect("g-properties-changed", self.update)
            self.proxy.connect("g-signal", self.update)
            self.proxy.connect("notify::g-name-owner", self.update)
            self.update()
        Gio.DBusProxy.new_for_bus(bus, Gio.DBusProxyFlags.DO_NOT_AUTO_START, None,
                                  name, path, interface, None, ready)

    def value(self, name, default=None):
        found = self.proxy.get_cached_property(name)
        return default if found is None else found.unpack()


class Brightness(ProxyControl):
    def __init__(self):
        super().__init__("display-brightness-symbolic", "Brightness", "power:brightness")
        self.add_slider(LOWEST_BRIGHTNESS)
        self.busy = False
        self.wanted = None
        self.follow(Gio.BusType.SESSION, "org.cinnamon.SettingsDaemon.Power",
                    "/org/cinnamon/SettingsDaemon/Power",
                    "org.cinnamon.SettingsDaemon.Power.Screen")

    def update(self, *_args):
        if self.proxy.get_name_owner() is None:
            self.hide()
            return

        def done(proxy, result):
            try:
                value = proxy.call_finish(result).unpack()[0]
            except GLib.Error:  # no screen with adjustable brightness
                self.hide()
                return
            if not self.busy:
                self.show_slider(max(value, LOWEST_BRIGHTNESS))
            self.show()
        self.proxy.call("GetPercentage", None, DBUS_FLAGS, -1, None, done)

    def change(self, value):
        self.wanted = int(value)
        if not self.busy:
            self.send()

    def send(self):
        """Send one change at a time, always the latest."""
        value, self.wanted, self.busy = self.wanted, None, True

        def done(proxy, result):
            self.busy = False
            try:
                proxy.call_finish(result)
            except GLib.Error as e:
                log(self.name, e)
            if self.wanted is not None:
                self.send()
        self.proxy.call("SetPercentage", GLib.Variant("(u)", (value,)), DBUS_FLAGS, -1, None, done)


class Battery(ProxyControl):
    def __init__(self):
        super().__init__("battery-good-symbolic", "Battery", "power")
        self.follow(Gio.BusType.SYSTEM, "org.freedesktop.UPower",
                    "/org/freedesktop/UPower/devices/DisplayDevice", "org.freedesktop.UPower.Device")

    def update(self, *_args):
        present = self.proxy.get_name_owner() is not None and \
            self.value("Type") == 2 and self.value("IsPresent", False)
        if present:
            self.set_icon(self.value("IconName") or "battery-good-symbolic")
            parts = [f"{self.value('Percentage', 0):.0f}%"]
            state = self.value("State")
            if state == 1:
                parts.append("charging")
                parts.append(self.duration(self.value("TimeToFull", 0), "until full"))
            elif state == 2:
                parts.append(self.duration(self.value("TimeToEmpty", 0), "left"))
            elif state == 4:
                parts.append("fully charged")
            self.set_detail(", ".join(part for part in parts if part))
        self.set_visible(present)

    @staticmethod
    def duration(seconds, suffix):
        minutes = seconds // 60
        if minutes < 1:
            return ""
        hours, minutes = divmod(minutes, 60)
        return f"{hours} h {minutes} min {suffix}" if hours else f"{minutes} min {suffix}"


class WiFi(Control):
    def __init__(self):
        super().__init__("network-wireless-symbolic", "Wi-Fi", "network")
        self.add_switch()
        self.client = None
        self.watched = {}
        gi.require_version("NM", "1.0")
        from gi.repository import NM
        self.nm = NM
        NM.Client.new_async(None, self.on_client)

    def on_client(self, _source, result):
        try:
            self.client = self.nm.Client.new_finish(result)
        except GLib.Error as e:
            log(self.name, e)
            return
        for signal in ("notify::wireless-enabled", "notify::wireless-hardware-enabled",
                       "notify::nm-running", "notify::active-connections",
                       "device-added", "device-removed"):
            self.client.connect(signal, self.update)
        self.update()

    def update(self, *_args):
        devices = [d for d in self.client.get_devices() or []
                   if d.get_device_type() == self.nm.DeviceType.WIFI]
        for device in devices:
            if device not in self.watched:
                self.watched[device] = device.connect("state-changed", self.update)
        on = self.client.wireless_get_enabled()
        usable = self.client.wireless_hardware_get_enabled()
        self.switch.set_sensitive(usable)
        self.show_switch(on and usable)
        if not usable:
            detail = "Turned off by a hardware switch"
        elif not on:
            detail = "Off"
        else:
            names = [d.get_active_connection().get_id() for d in devices
                     if d.get_state() == self.nm.DeviceState.ACTIVATED and d.get_active_connection()]
            detail = ", ".join(names) or "Not connected"
        self.set_detail(detail)
        self.set_visible(bool(devices) and self.client.get_nm_running())

    def change(self, active):
        def done(client, result):
            try:
                client.dbus_set_property_finish(result)
            except GLib.Error as e:
                log(self.name, e)
                self.update()
        self.client.dbus_set_property(
            "/org/freedesktop/NetworkManager", "org.freedesktop.NetworkManager",
            "WirelessEnabled", GLib.Variant("b", active), -1, None, done)


class Bluetooth(Control):
    BLUEZ = "org.bluez"
    ADAPTER = "org.bluez.Adapter1"

    def __init__(self):
        super().__init__("bluetooth-symbolic", "Bluetooth", "blueman-manager", "blueberry")
        self.add_switch()
        self.adapters = {}
        self.reading = 0
        self.system = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        self.session = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        none = Gio.DBusSignalFlags.NONE
        manager, properties = "org.freedesktop.DBus.ObjectManager", "org.freedesktop.DBus.Properties"
        self.system.signal_subscribe(self.BLUEZ, manager, None, None, None, none, self.on_objects)
        self.system.signal_subscribe(self.BLUEZ, properties, "PropertiesChanged", None,
                                     self.ADAPTER, none, self.read_soon)
        self.system.signal_subscribe(self.BLUEZ, properties, "PropertiesChanged", None,
                                     "org.bluez.Device1", none, self.on_device)
        Gio.bus_watch_name(Gio.BusType.SYSTEM, self.BLUEZ, Gio.BusNameWatcherFlags.NONE,
                           self.read_soon, self.on_gone)

    def on_objects(self, _bus, _sender, _path, _interface, _signal, parameters):
        self.read_soon()

    def on_device(self, _bus, _sender, _path, _interface, _signal, parameters):
        if "Connected" in parameters.unpack()[1]:  # ignore signal strength updates
            self.read_soon()

    def on_gone(self, *_args):
        self.adapters = {}
        self.hide()

    def read_soon(self, *_args):
        if not self.reading:
            self.reading = GLib.timeout_add(150, self.read)

    def read(self):
        self.reading = 0

        def done(bus, result):
            try:
                objects = bus.call_finish(result).unpack()[0]
            except GLib.Error:
                self.on_gone()
                return
            self.adapters = {path: found[self.ADAPTER].get("Powered", False)
                             for path, found in objects.items() if self.ADAPTER in found}
            connected = [found["org.bluez.Device1"].get("Alias", "")
                         for found in objects.values()
                         if found.get("org.bluez.Device1", {}).get("Connected")]
            on = any(self.adapters.values())
            self.show_switch(on)
            self.set_detail("Off" if not on else ", ".join(filter(None, connected)) or "On")
            # Some laptops disconnect the adapter completely while Bluetooth is off.
            self.set_visible(bool(self.adapters) or self.has_radio())
        self.system.call(self.BLUEZ, "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects",
                         None, GLib.VariantType("(a{oa{sa{sv}}})"), DBUS_FLAGS, -1, None, done)
        return GLib.SOURCE_REMOVE

    @staticmethod
    def has_radio():
        for path in glob.glob("/sys/class/rfkill/*/type"):
            try:
                with open(path) as f:
                    if f.read().strip() == "bluetooth":
                        return True
            except OSError:
                pass
        return False

    def change(self, active):
        """Ask Mint's Bluetooth applet first, so that both agree; or else BlueZ."""
        def done(bus, result):
            try:
                bus.call_finish(result)
                self.read_soon()
            except GLib.Error:
                self.set_adapters(active)
        self.session.call("org.blueman.Applet", "/org/blueman/Applet", "org.blueman.Applet",
                          "SetBluetoothStatus", GLib.Variant("(b)", (active,)), None,
                          DBUS_FLAGS, 5000, None, done)

    def set_adapters(self, active):
        def done(bus, result):
            try:
                bus.call_finish(result)
            except GLib.Error as e:
                log(self.name, e)
            self.read_soon()
        for path in self.adapters:
            self.system.call(self.BLUEZ, path, "org.freedesktop.DBus.Properties", "Set",
                             GLib.Variant("(ssv)", (self.ADAPTER, "Powered", GLib.Variant("b", active))),
                             None, DBUS_FLAGS, -1, None, done)
        if not self.adapters:
            self.read_soon()


class QuickControls(Gtk.FlowBox):
    def __init__(self, opener):
        Control.opener = staticmethod(opener)
        super().__init__(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                         min_children_per_line=2, max_children_per_line=2, column_spacing=12)
        self.get_style_context().add_class("xl-grid")
        self.waiting = [
                ("Volume", Volume),
                ("Brightness", Brightness),
                ("Wi-Fi", WiFi),
                ("Bluetooth", Bluetooth),
                ("Night Light", lambda: SettingControl("night-light-symbolic", "Night Light",
                                                       "nightlight", COLOR_SCHEMA, "night-light-enabled")),
                ("Do Not Disturb", lambda: SettingControl(
                    "notifications-disabled-symbolic", "Do Not Disturb",
                    "notifications", NOTIFICATION_SCHEMA, "display-notifications", inverted=True)),
                ("Battery", Battery)]

    def start(self, finished):
        """Add the controls one at a time, so that the window keeps responding."""
        def add_next():
            if not self.waiting:
                finished()
                return GLib.SOURCE_REMOVE
            name, make = self.waiting.pop(0)
            xl_timing.step(f"quick control: {name}")
            try:
                self.add(make())
            except (GLib.Error, ImportError, ValueError, AttributeError) as e:
                log(name, e)  # one missing library must not take the others with it
            return GLib.SOURCE_CONTINUE
        # Not an "idle" task: those wait for as long as anything on the screen is moving.
        GLib.timeout_add(10, add_next)
