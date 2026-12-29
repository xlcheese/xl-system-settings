"""The Overview page: the computer, favorites, quick controls and system status."""

import json
import os
import shlex
import shutil
import sys
import time

from gi.repository import Gdk, Gio, GLib, Gtk, Pango

import xl_hardware
import xl_timing
from xl_controls import Busy, Link, QuickControls, load_css, toolbar_button

HERE = os.path.dirname(os.path.realpath(__file__))
CHECK_AGAIN = 300  # seconds before coming back to the Overview repeats the slow checks
LOW_SPACE = 0.90  # warn when a disk is this full
DRAG_TARGET = [Gtk.TargetEntry.new("xl-favorite", Gtk.TargetFlags.SAME_APP, 0)]


def bold():
    attributes = Pango.AttrList()
    attributes.insert(Pango.attr_weight_new(Pango.Weight.BOLD))
    return attributes


def size_text(number):
    return GLib.format_size(int(number))


def memory_text(number):
    return GLib.format_size_full(int(number), GLib.FormatSizeFlags.IEC_UNITS)


class Overview(Gtk.ScrolledWindow):
    """owner is the main window; it opens pages and stores the favorites."""

    def __init__(self, owner):
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.owner = owner
        self.check_number = 0
        self.check_after = 0
        self.reports = []
        load_css()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=20, margin_top=8)
        self.add(box)

        self.build_computer(box)

        box.pack_start(self.heading("Favorites"), False, False, 0)
        self.hint = Gtk.Label(
            label="Click the star next to a page's title to keep it here.", xalign=0, wrap=True)
        self.hint.get_style_context().add_class("dim-label")
        self.hint.set_no_show_all(True)
        box.pack_start(self.hint, False, False, 0)
        self.favorites = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, max_children_per_line=20,
            halign=Gtk.Align.START)
        self.favorites.get_style_context().add_class("xl-grid")
        box.pack_start(self.favorites, False, False, 0)

        box.pack_start(self.heading("Quick controls"), False, False, 0)
        self.card(box).add(QuickControls(owner.opener))
        self.controls = box.get_children()[-1].get_child()
        # Keep the room they took last time, so that nothing moves when they appear.
        height = owner.state.get("controls_height")
        if isinstance(height, int) and 0 < height < 500:
            self.controls.set_size_request(-1, height)

        box.pack_start(self.heading("System status"), False, False, 0)
        self.build_status(box)
        self.show_all()
        self.ready = False  # True once the window has been drawn and the controls are there
        self.draw_handler = self.connect_after("draw", self.on_first_draw)

    def on_first_draw(self, *_args):
        """Everything that may take time waits until the window is on the screen."""
        self.disconnect(self.draw_handler)
        xl_timing.step("drew the Overview")
        GLib.timeout_add(100, lambda: self.controls.start(self.on_controls_ready) and False)
        return False

    def on_controls_ready(self):
        self.ready = True
        GLib.timeout_add(2500, self.on_controls_settled)
        self.run(["cinnamon", "--version"], self.show_version, lambda: None)
        # Looking for graphics cards can wake a sleeping one.
        self.run(["lspci", "-mm"], lambda output: self.show_cards(xl_hardware.graphics(output)),
                 lambda: None)
        self.check()

    def on_controls_settled(self):
        self.controls.set_size_request(-1, -1)
        if self.controls.get_mapped():
            self.owner.state["controls_height"] = self.controls.get_preferred_height()[1]
        return GLib.SOURCE_REMOVE

    @staticmethod
    def card(box):
        frame = Gtk.Frame()
        frame.get_style_context().add_class("view")
        frame.get_style_context().add_class("xl-card")
        box.pack_start(frame, False, False, 0)
        return frame

    def heading(self, text):
        label = Gtk.Label(label=text, xalign=0, margin_top=10, attributes=bold())
        return label

    # ---- Favorites ----

    def show_favorites(self):
        for child in self.favorites.get_children():
            child.destroy()
        rows = self.owner.favorite_rows()
        for row in rows:
            self.favorites.add(self.favorite_button(row))
        self.favorites.set_visible(bool(rows))
        self.hint.set_visible(not rows)

    def favorite_button(self, row):
        page = row.side_page
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        icon = Gtk.Image.new_from_icon_name(page.icon, Gtk.IconSize.DIALOG)
        icon.set_pixel_size(48)
        content.pack_start(icon, False, False, 0)
        content.pack_start(Gtk.Label(
            label=page.name, justify=Gtk.Justification.CENTER, wrap=True, lines=2,
            wrap_mode=Pango.WrapMode.WORD_CHAR, ellipsize=Pango.EllipsizeMode.END,
            width_chars=10, max_width_chars=10,
            valign=Gtk.Align.START), True, True, 0)
        bar, button = toolbar_button(content)
        bar.set_valign(Gtk.Align.FILL)
        bar.get_style_context().add_class("xl-favorite")
        button.page_id = row.page_id
        button.connect("clicked", lambda *_: self.owner.open_page(row.page_id))
        button.connect("button-press-event", self.on_button_press)
        button.connect("popup-menu", lambda b: self.popup(b, None) or True)

        button.drag_source_set(Gdk.ModifierType.BUTTON1_MASK, DRAG_TARGET, Gdk.DragAction.MOVE)
        button.drag_source_set_icon_name(page.icon)
        button.connect("drag-data-get", lambda b, _c, data, *_: data.set(
            data.get_target(), 8, b.page_id.encode()))
        button.drag_dest_set(Gtk.DestDefaults.ALL, DRAG_TARGET, Gdk.DragAction.MOVE)
        button.connect("drag-data-received", self.on_drop)
        child = Gtk.FlowBoxChild(can_focus=False)
        child.add(bar)
        child.button = button
        child.show_all()
        return child

    def on_drop(self, button, _context, _x, _y, data, _info, _time):
        dropped = (data.get_data() or b"").decode()
        target = button.page_id
        # Rebuild after the drag has finished; it destroys the dragged button.
        GLib.idle_add(lambda: self.move(dropped, target) and False)

    def move(self, page_id, target):
        order = [row.page_id for row in self.owner.favorite_rows()]
        if page_id in order and target in order and page_id != target:
            index = order.index(target)
            order.remove(page_id)
            order.insert(index, page_id)
            self.owner.set_favorites(order)

    def on_button_press(self, button, event):
        if event.triggers_context_menu():
            self.popup(button, event)
            return True
        return False

    def popup(self, button, event):
        order = [row.page_id for row in self.owner.favorite_rows()]
        index = order.index(button.page_id)
        menu = Gtk.Menu(attach_widget=button)

        def add(label, action, sensitive=True):
            item = Gtk.MenuItem(label=label, sensitive=sensitive)
            item.connect("activate", lambda *_: GLib.idle_add(lambda: action() and False))
            menu.append(item)
        add("Move left", lambda: self.move(button.page_id, order[index - 1]), index > 0)
        add("Move right", lambda: self.move(button.page_id, order[index + 1]), index < len(order) - 1)
        add("Remove from favorites", lambda: self.owner.toggle_favorite(button.page_id))
        menu.show_all()
        if event is not None:
            menu.popup_at_pointer(event)
        else:
            menu.popup_at_widget(button, Gdk.Gravity.SOUTH, Gdk.Gravity.NORTH, None)

    # ---- The computer ----

    @staticmethod
    def two_columns():
        return Gtk.Grid(column_homogeneous=True, column_spacing=12, margin=4)

    @staticmethod
    def place(grid, cells):
        """Put (widget, column, row, height) in the grid, keeping widgets already there."""
        for child in grid.get_children():
            grid.remove(child)
        for widget, column, row, height in cells:
            widget.set_hexpand(True)
            grid.attach(widget, column, row, 1, height)

    def build_computer(self, box):
        open_info = self.owner.opener(("info", "mintreport"))
        tip = "Open System Information" if open_info else None
        self.system = Link("computer-symbolic", GLib.get_os_info("PRETTY_NAME") or "Linux",
                           open_info, tip)
        name, cores = xl_hardware.processor()
        text = f"{name}, {cores} cores" if cores > 1 else name
        self.processor = Link("xl-cpu-symbolic", text, open_info, f"Processor: {text}")
        self.computer = self.two_columns()
        self.card(box).add(self.computer)

        # What was found last time, until it has been looked up again.
        known = self.owner.state.get("cinnamon_version")
        self.show_version(known if isinstance(known, str) else "")
        self.cards = None
        known = self.owner.state.get("graphics")
        self.show_cards(known if isinstance(known, list)
                        and all(isinstance(card, str) for card in known) else [])

    def show_version(self, output):
        version = output.split()[-1] if output.split() else ""
        self.owner.cinnamon_version = version
        self.owner.state["cinnamon_version"] = version
        self.system.set_detail(f"Cinnamon {version}, Linux {os.uname().release}" if version
                               else f"Linux {os.uname().release}")

    def show_cards(self, cards):
        if cards == self.cards:
            return
        self.cards = cards
        self.owner.state["graphics"] = cards
        open_info = self.owner.opener(("info", "mintreport"))
        links = [Link("xl-graphics-symbolic", card, open_info, f"Graphics: {card}") for card in cards]
        if len(links) > 1:
            # System and processor on the left, graphics cards on the right
            cells = [(self.system, 0, 0, 1), (self.processor, 0, 1, 1)]
            cells += [(link, 1, row, 1) for row, link in enumerate(links)]
        else:
            right = [self.processor] + links
            cells = [(self.system, 0, 0, len(right))]
            cells += [(link, 1, row, 1) for row, link in enumerate(right)]
        self.place(self.computer, cells)

    # ---- System status ----

    def build_status(self, box):
        self.status = self.two_columns()
        self.status.get_style_context().add_class("xl-grid")
        self.card(box).add(self.status)

        self.updates_row = Gtk.Box(spacing=8, margin_end=8)
        self.updates = Link("view-refresh-symbolic", "Checking for updates…",
                            lambda: self.open_and_recheck(["mintupdate"]), "Open Update Manager")
        self.updates_row.pack_start(self.updates, True, True, 0)
        # The spinner always keeps its space, so nothing moves when it starts or stops.
        self.spinner = Busy()
        self.updates_row.pack_end(self.spinner, False, False, 0)
        self.updates_row.show_all()
        self.can_update = bool(shutil.which("mintupdate-cli"))

        self.restart = Link("system-reboot-symbolic", "Restart needed", None,
                            "Installed updates take effect after a restart")
        self.report_links = []
        self.meters = []

    def arrange_status(self):
        """Updates beside the first notice, then disk beside memory, then other notices.

        The first notice has its place beside the updates, so when it arrives
        late nothing else moves.
        """
        notices = [self.restart] if os.path.exists("/var/run/reboot-required") else []
        notices += self.report_links
        if self.can_update:
            first = [self.updates_row] + notices[:1]
            rest = notices[1:]
        else:
            first, rest = notices[:2], notices[2:]
        cells = [(widget, column, 0, 1) for column, widget in enumerate(first)]
        cells += [(widget, i % 2, 1 + i // 2, 1) for i, widget in enumerate(self.meters)]
        below = 1 + (len(self.meters) + 1) // 2
        cells += [(widget, i % 2, below + i // 2, 1) for i, widget in enumerate(rest)]
        self.place(self.status, cells)

    def refresh(self):
        """Look again at everything that changes."""
        self.show_favorites()
        self.show_meters()
        if time.monotonic() < self.check_after:
            return
        if self.can_update:
            self.spinner.start()
        if self.ready:
            self.check()

    def open_and_recheck(self, command):
        """The user is about to deal with something, so look again on the next visit."""
        self.check_after = 0
        self.owner.launch_command(command)

    def check(self):
        """The slow checks: in the background, one after the other."""
        self.check_after = time.monotonic() + CHECK_AGAIN
        self.check_number += 1
        number = self.check_number

        def current(handler):
            # Ignore the answer to an older check.
            return lambda *args: handler(*args) if number == self.check_number else None

        def updates_done(output=None):
            self.show_updates(output)
            if os.path.exists("/usr/lib/linuxmint/mintreport/common.py"):
                self.run([sys.executable or "/usr/bin/python3", os.path.join(HERE, "xl_reports.py")],
                         current(lambda text: self.show_reports(json.loads(text))),
                         current(lambda: self.show_reports([])))

        if self.can_update:
            self.run(["mintupdate-cli", "list"], current(updates_done), current(updates_done))
        else:
            updates_done()

    @staticmethod
    def run(command, on_output, on_failure):
        """Run a command in the background, then call one of the two."""
        xl_timing.step(f"started {command[0]}" + (" (reports)" if "xl_reports" in command[-1] else ""))

        def done(process, result):
            xl_timing.step(f"{command[0]} finished")
            try:
                _ok, output, _err = process.communicate_utf8_finish(result)
                if not process.get_successful():
                    raise ValueError("it reported a failure")
                on_output(output or "")
            except (GLib.Error, ValueError) as e:
                print(f"{command[0]}: {e}", file=sys.stderr)
                on_failure()
        try:
            # "nice" lets the window go first when the computer is busy.
            Gio.Subprocess.new(
                ["nice"] + command, Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE
            ).communicate_utf8_async(None, None, done)
        except GLib.Error as e:
            print(f"{command[0]}: {e}", file=sys.stderr)
            on_failure()

    def show_updates(self, output):
        self.spinner.stop()
        if output is None:
            self.updates.set_icon("dialog-question-symbolic")
            self.updates.set_name_text("Could not check for updates")
            return
        types = [line.split()[0] for line in output.splitlines() if len(line.split()) >= 3]
        if not types:
            self.updates.set_icon("emblem-ok-symbolic")
            self.updates.set_name_text("Your system is up to date")
            return
        text = "1 update available" if len(types) == 1 else f"{len(types)} updates available"
        security = types.count("security")
        if security:
            text += f", {security} for security"
        self.updates.set_icon("software-update-available-symbolic")
        self.updates.set_name_text(text)

    def show_reports(self, titles):
        if titles == self.reports:
            return
        self.reports = titles
        self.report_links = [
            Link("dialog-information-symbolic", title,
                 lambda: self.open_and_recheck(["mintreport", "--reports"]),
                 f"{title}: open System Reports") for title in titles]
        self.arrange_status()

    @staticmethod
    def disks():
        """(name, path, total, free) for the system disk, and for Home if it is separate."""
        places = [("System disk", "/")]
        home = os.path.expanduser("~")
        try:
            if os.stat(home).st_dev != os.stat("/").st_dev:
                places.append(("Home disk", home))
        except OSError:
            pass
        result = []
        for name, path in places:
            try:
                usage = shutil.disk_usage(path)
                # used + free leaves out the space reserved for the system
                result.append((name, path, usage.used + usage.free, usage.free))
            except OSError:
                pass
        return result

    def show_meters(self):
        self.meters = []
        for name, path, total, free in self.disks():
            used = 1 - free / total if total else 0
            action, tip = self.owner.opener(("gnome-disks",)), "Open Disks"
            if action is None and shutil.which("baobab"):
                action = self.command_action(["baobab", path])
                tip = "See what is using the space"
            full = used >= LOW_SPACE
            self.add_meter("dialog-warning-symbolic" if full else "drive-harddisk-symbolic",
                           f"{name} is almost full" if full else name,
                           f"{size_text(free)} free of {size_text(total)}", used, action, tip)
        memory = {}
        try:
            with open("/proc/meminfo") as f:
                for line in f:
                    key, value = line.split(":")
                    memory[key] = int(value.split()[0]) * 1024
            total, free = memory["MemTotal"], memory["MemAvailable"]
        except (OSError, KeyError, ValueError):
            self.arrange_status()
            return
        monitor = self.find_system_monitor()
        action = self.command_action(monitor) if monitor else None
        self.add_meter("media-flash-symbolic", "Memory",
                       f"{memory_text(total - free)} used of {memory_text(total)}",
                       (total - free) / total, action, "Open System Monitor")
        self.arrange_status()

    @staticmethod
    def find_system_monitor():
        """The command of the installed system monitor, or None."""
        for name in ("org.x.superlight", "superlight",  # Mint 27
                     "org.gnome.SystemMonitor", "gnome-system-monitor", "gnome-system-monitor-kde",
                     "mate-system-monitor", "xfce4-taskmanager"):
            try:
                app = Gio.DesktopAppInfo.new(f"{name}.desktop")
            except TypeError:  # not installed
                continue
            command = [part for part in shlex.split(app.get_commandline() or "")
                       if not part.startswith("%")]
            if command:
                # Open GNOME's on the page with the memory graph.
                return command + ["-r"] if command == ["gnome-system-monitor"] else command
        return None

    def command_action(self, command):
        return lambda: self.owner.launch_command(command)

    def add_meter(self, icon, name, detail, fraction, action, tip):
        cell = Gtk.Box(spacing=8, margin_end=8)
        link = Link(icon, name, action, tip if action else None, lines_up=False)
        link.set_detail(detail)
        link.detail.set_ellipsize(Pango.EllipsizeMode.NONE)
        cell.pack_start(link, False, True, 0)
        cell.pack_start(Gtk.ProgressBar(fraction=min(1, fraction), valign=Gtk.Align.CENTER),
                        True, True, 0)
        cell.show_all()
        self.meters.append(cell)
