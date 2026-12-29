#!/usr/bin/python3
# xl-System Settings: Cinnamon's System Settings with a sidebar and an Overview.
#
# This program contains no settings pages of its own. It loads the installed
# cinnamon-settings, subclasses its main window, and replaces the icon grid
# with a list. Every page is Cinnamon's own code, unmodified.
#
# Copyright (C) 2026 Wesley Hayslip
# Developed with the help of Claude, an AI assistant by Anthropic
# License: GPL-2.0-or-later (same as Cinnamon)

import argparse
import importlib.util
import inspect
import json
import locale
import os
import signal
import subprocess
import sys
import traceback
from types import SimpleNamespace

APP_ID = "xl-system-settings"
APP_NAME = "xl-System Settings"
ICON = "io.github.xlcheese.XlSystemSettings"
VERSION = "0.9.4"  # keep the same as in debian/changelog
WEBSITE = "https://github.com/xlcheese/xl-system-settings"
HERE = os.path.dirname(os.path.realpath(__file__))
CS_DIR = os.environ.get("CINNAMON_SETTINGS_DIR", "/usr/share/cinnamon/cinnamon-settings")
CS_MAIN = os.path.join(CS_DIR, "cinnamon-settings.py")
STATE_FILE = os.path.join(
    os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), APP_ID, "state.json")
OLD_STATE_FILE = STATE_FILE.replace(APP_ID, "cinnamon-settings-sidebar")  # version 1.0
KEYBOARD_DELAY_MS = 120  # wait for arrow keys to settle before loading a page
HISTORY_DELAY_MS = 1000  # pages passed faster than this are not added to Back
LAUNCH_MS = 1500  # show the busy pointer this long after starting a program
OVERVIEW = "overview"
# Pages that Mint replaced: old page -> newer program. The old one can be left over.
REPLACED = {"user": "mintsysadm-settings-user"}
WIDTH = 960  # the narrowest window: half of a 1920 pixel wide screen
HEIGHT = 700
SMALLEST_MARGIN = 12  # beside a page that needs the room


def parse_args():
    parser = argparse.ArgumentParser(
        prog=APP_ID, description="Cinnamon System Settings with a sidebar")
    parser.add_argument("page", nargs="?", help="page to open, for example: overview, themes, sound")
    parser.add_argument("--list", action="store_true", help="list the available pages and exit")
    parser.add_argument("--timing", action="store_true",
                        help="show what the program is doing while it starts, to find delays")
    return parser.parse_args()


def load_cinnamon_settings():
    """Import the installed cinnamon-settings without running its main block."""
    if not os.path.exists(CS_MAIN):
        sys.exit(f"{CS_MAIN} was not found. This program needs the Cinnamon desktop.")
    # Its modules expect to run from their own folder with no arguments.
    sys.argv = [CS_MAIN]
    sys.path[0] = CS_DIR
    try:
        locale.setlocale(locale.LC_ALL, "")
    except locale.Error:
        pass
    spec = importlib.util.spec_from_file_location("cinnamon_settings_main", CS_MAIN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    # The rest mirrors what the original does in its main block.
    module.signal = signal
    import config
    config.PARSED_ARGS = argparse.Namespace(module=None, tab=None, sort=None, panel=None)
    try:
        import xapp.os
        xapp.os.add_network_proxy_to_env()
    except Exception:
        try:  # Cinnamon 6.6 and older
            import urllib.request
            from bin import proxygsettings
            proxies = proxygsettings.get_proxy_settings()
            if proxies:
                urllib.request.install_opener(
                    urllib.request.build_opener(urllib.request.ProxyHandler(proxies)))
        except Exception as e:
            print(f"Network proxy support unavailable: {e}", file=sys.stderr)
    return module


# Ubuntu and Mint report every Python error with apport, which reads the whole list
# of packages first. In a window that is still in use, that freezes it for seconds.
sys.excepthook = sys.__excepthook__

ARGS = parse_args()
sys.path.append(HERE)
import xl_timing  # noqa: E402

if ARGS.timing:
    xl_timing.enable()
cs = load_cinnamon_settings()
xl_timing.step("loaded Cinnamon's settings program")

from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402  (versions are set by cinnamon-settings)

import xl_backup  # noqa: E402
import xl_embed  # noqa: E402
from xl_controls import find_icon  # noqa: E402
from xl_overview import Overview, bold  # noqa: E402

GLib.set_prgname(APP_ID)


def load_state():
    for path in (STATE_FILE, OLD_STATE_FILE):
        try:
            with open(path) as f:
                state = json.load(f)
            if isinstance(state, dict):
                return state
        except (OSError, ValueError):
            pass
    return {}


def save_state(state):
    try:
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        with open(STATE_FILE + ".new", "w") as f:
            json.dump(state, f)
        os.replace(STATE_FILE + ".new", STATE_FILE)
    except OSError as e:
        print(f"Could not save the window state: {e}", file=sys.stderr)


class PageRow(Gtk.ListBoxRow):
    def __init__(self, page, category_index, own_window):
        super().__init__()
        self.side_page = page.sp
        self.page_id = page.name
        self.category_index = category_index

        box = Gtk.Box(spacing=10, margin_start=12, margin_end=10, margin_top=5, margin_bottom=5)
        icon = Gtk.Image.new_from_icon_name(page.sp.icon, Gtk.IconSize.LARGE_TOOLBAR)
        icon.set_pixel_size(24)
        box.pack_start(icon, False, False, 0)
        label = Gtk.Label(label=page.sp.name, xalign=0, ellipsize=Pango.EllipsizeMode.END)
        box.pack_start(label, True, True, 0)
        if own_window:
            marker = Gtk.Image.new_from_icon_name(find_icon("window-new-symbolic"), Gtk.IconSize.MENU)
            marker.get_style_context().add_class("dim-label")
            box.pack_end(marker, False, False, 0)
            self.set_tooltip_text("Opens in its own window")
        self.add(box)


class SidebarWindow(cs.MainWindow):
    """cinnamon-settings' window, with a sidebar instead of the icon grid."""

    # Replaces the part of the original that builds the icon grid.
    def init_settings_overview(self):
        self.pending = 0
        self.settle = 0
        self.shown_page = None
        self.shown_row = None
        self.starting = []
        self.embedded = {}  # program -> (widget, program), or None if it did not work
        self.grown = None  # (size before, size after) while a wide page is showing
        self.history = []
        self.position = -1
        self.state = load_state()
        self.favorite_ids = self.id_list("favorites")
        self.less_used = self.id_list("less_used")
        self.cinnamon_version = ""  # the Overview fills this in

        self.load_python_modules()
        xl_timing.step("loaded the settings pages")
        order = [category["id"] for category in cs.CATEGORIES]
        pages = [p for p in self.sidePages if p.cat in order]
        pages.sort(key=lambda p: (order.index(p.cat), locale.strxfrm(p.sp.name)))

        ids = [p.name for p in pages]
        pages = [p for p in pages if REPLACED.get(p.name) not in ids]
        ids = [p.name for p in pages]
        self.favorite_ids = self.current_ids(self.favorite_ids, ids)
        self.less_used = self.current_ids(self.less_used, ids)
        self.page_ids = set(ids)

        self.build_layout()
        xl_timing.step("built the layout")
        overview = SimpleNamespace(name="Overview", icon="go-home", is_standalone=False,
                                   keywords="home, start, favorites, updates, notifications")
        self.list.add(PageRow(SimpleNamespace(sp=overview, name=OVERVIEW), -1, False))
        for page in pages:
            self.list.add(PageRow(page, order.index(page.cat), self.own_window(page.sp)))

        self.list.show_all()
        names = self.list.get_preferred_width()[1]
        self.sidebar_width = min(230, max(180, names + 4))  # longer names end in "..."
        self.sidebar.set_size_request(self.sidebar_width, -1)
        self.window.get_child().set_size_request(WIDTH, -1)

        self.window.set_title(APP_NAME)
        Gtk.Window.set_default_icon_name(ICON)  # for the dialogs
        self.window.set_icon_name(ICON)
        self.window.set_default_size(*self.saved_size())
        self.window.connect("key-press-event", self.on_shortcut)
        self.window.connect("button-press-event", self.on_mouse_button)
        self.window.connect("delete-event", self.on_close)
        self.window.show_all()
        self.button_back.hide()
        self.extra.hide()
        xl_timing.step("showed the window")

        self.select_first_page()

    def build_layout(self):
        # Search moves from the old header into the sidebar.
        self.search_entry.get_parent().remove(self.search_entry)
        self.search_entry.set_halign(Gtk.Align.FILL)
        self.search_entry.set_width_chars(18)
        for side in ("start", "end", "top", "bottom"):
            getattr(self.search_entry, f"set_margin_{side}")(8)
        self.search_entry.connect("activate", self.on_search_activate)
        self.search_entry.connect("key-press-event", self.on_search_key)

        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.BROWSE)
        self.list.set_header_func(self.update_header)
        self.list.set_sort_func(self.compare_rows)
        self.list.connect("button-press-event", self.on_list_button)
        self.list.connect("popup-menu", self.on_list_menu_key)
        self.list.set_filter_func(self.matches_search)
        self.list.connect("row-selected", self.on_row_selected)
        self.list.connect("row-activated", self.on_row_activated)
        nothing_found = Gtk.Label(label="No matching settings", margin=20)
        nothing_found.show()
        self.list.set_placeholder(nothing_found)

        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        scroller.add(self.list)
        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        sidebar.get_style_context().add_class("sidebar")
        sidebar.pack_start(self.search_entry, False, False, 0)
        sidebar.pack_start(scroller, True, True, 0)
        self.sidebar = sidebar

        # The page title takes the place of the Back button.
        self.title = Gtk.Label(xalign=0, margin_start=8, ellipsize=Pango.EllipsizeMode.END,
                               attributes=bold())
        self.title.set_size_request(-1, 34)  # same header height with and without tabs
        self.button_back.get_parent().pack_start(self.title, False, False, 0)
        self.star = Gtk.Button(relief=Gtk.ReliefStyle.NONE, valign=Gtk.Align.CENTER,
                               focus_on_click=False, image=Gtk.Image())
        self.star.connect("clicked", lambda *_: self.toggle_favorite(self.shown_row.page_id))
        self.button_back.get_parent().pack_start(self.star, False, False, 0)
        # Controls that some pages show in the middle, where others have their tabs.
        self.extra = Gtk.Box()
        row = self.stack_switcher.get_parent()
        row.remove(self.stack_switcher)
        middle = Gtk.Box(valign=Gtk.Align.CENTER)
        middle.pack_start(self.stack_switcher, False, False, 0)
        middle.pack_start(self.extra, False, False, 0)
        row.set_center_widget(middle)

        # A page for apps that run in their own window, and for errors.
        self.info_icon = Gtk.Image(pixel_size=64)
        self.info_label = Gtk.Label(justify=Gtk.Justification.CENTER, wrap=True, max_width_chars=50)
        self.info_button = Gtk.Button(halign=Gtk.Align.CENTER)
        self.info_button.connect("clicked", lambda *_: self.info_action())
        self.info_action = lambda: None
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16,
                       halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        for widget in (self.info_icon, self.info_label, self.info_button):
            info.pack_start(widget, False, False, 0)
        info.show_all()
        self.main_stack.add_named(info, "info_page")
        # One wide page must not keep all the others wide.
        self.main_stack.set_hhomogeneous(False)
        self.header_stack.set_hhomogeneous(False)
        self.overview = Overview(self)
        self.main_stack.add_named(self.overview, "overview_page")

        main_box = self.window.get_child()
        self.window.remove(main_box)
        layout = Gtk.Box()
        layout.pack_start(sidebar, False, False, 0)
        layout.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)
        layout.pack_start(main_box, True, True, 0)
        self.window.add(layout)

        self.build_headerbar()

    def build_headerbar(self):
        bar = Gtk.HeaderBar(show_close_button=True, title=APP_NAME, has_subtitle=False)
        self.back_button = self.bar_button("go-previous-symbolic", "Back (Alt+Left)")
        self.back_button.connect("clicked", lambda *_: self.go_back())
        self.forward_button = self.bar_button("go-next-symbolic", "Forward (Alt+Right)")
        self.forward_button.connect("clicked", lambda *_: self.go_forward())
        menu_button = Gtk.MenuButton(
            image=Gtk.Image.new_from_icon_name(find_icon("open-menu-symbolic"), Gtk.IconSize.BUTTON),
            tooltip_text="Menu", valign=Gtk.Align.CENTER)
        menu_button.set_popup(self.build_menu())
        self.menu_button = menu_button
        bar.pack_start(menu_button)
        bar.pack_start(self.back_button)
        bar.pack_start(self.forward_button)
        self.window.set_titlebar(bar)

    @staticmethod
    def bar_button(icon, tooltip):
        return Gtk.Button(image=Gtk.Image.new_from_icon_name(find_icon(icon), Gtk.IconSize.BUTTON),
                          tooltip_text=tooltip, valign=Gtk.Align.CENTER, sensitive=False,
                          relief=Gtk.ReliefStyle.NONE)

    # ---- Menu ----

    def build_menu(self):
        menu = Gtk.Menu()

        def add(label, action, parent=menu):
            item = Gtk.MenuItem(label=label)
            item.connect("activate", lambda *_: action())
            parent.append(item)
            return item

        open_to = Gtk.Menu()
        group = None
        for label, value in (("Overview", OVERVIEW), ("Last page used", "last")):
            item = Gtk.RadioMenuItem(label=label, group=group)
            group = group or item
            item.set_active(self.state.get("open_to", OVERVIEW) == value)
            item.connect("toggled", self.on_open_to, value)
            open_to.append(item)
        parent = Gtk.MenuItem(label="Open to")
        parent.set_submenu(open_to)
        menu.append(parent)
        self.less_used_item = add("", lambda: self.toggle_less_used(self.shown_row))
        self.reset_item = add("Put all pages back in place", self.reset_less_used)
        menu.append(Gtk.SeparatorMenuItem())
        add("Back up Cinnamon settings…", self.on_back_up)
        add("Restore Cinnamon settings…", self.on_restore)
        menu.append(Gtk.SeparatorMenuItem())
        if os.environ.get("XDG_SESSION_TYPE") != "wayland":  # Cinnamon cannot restart on Wayland
            add("Restart Cinnamon", self.restart_cinnamon)
        add("Looking Glass", self.open_looking_glass)
        menu.append(Gtk.SeparatorMenuItem())
        add("Keyboard shortcuts", self.show_shortcuts)
        add("About", self.show_about)
        menu.show_all()
        menu.connect("show", self.update_menu)
        return menu

    def update_menu(self, menu):
        row = self.shown_row
        movable = row is not None and row.page_id != OVERVIEW
        self.less_used_item.set_sensitive(movable)
        if not movable:
            self.less_used_item.set_label("Move this page to Less used")
        else:
            self.less_used_item.set_label(self.less_used_label(row))
        self.reset_item.set_sensitive(bool(self.less_used))

    def on_open_to(self, item, value):
        if item.get_active():
            self.state["open_to"] = value
            save_state(self.state)

    def restart_cinnamon(self):
        def done(bus, result):
            try:
                bus.call_finish(result)
            except GLib.Error as e:
                # Cinnamon may restart before it answers, so only a missing service is an error.
                if e.matches(Gio.dbus_error_quark(), Gio.DBusError.SERVICE_UNKNOWN):
                    self.message("Cinnamon could not be restarted", "Cinnamon is not running.",
                                 Gtk.MessageType.ERROR)
        Gio.bus_get_sync(Gio.BusType.SESSION, None).call(
            "org.Cinnamon", "/org/Cinnamon", "org.Cinnamon", "RestartCinnamon",
            GLib.Variant("(b)", (True,)), None, Gio.DBusCallFlags.NO_AUTO_START, -1, None, done)

    def open_looking_glass(self):
        def done(bus, result):
            try:
                bus.call_finish(result)
            except GLib.Error as e:
                self.message("Looking Glass could not be opened", e.message, Gtk.MessageType.ERROR)
        # The same call that the Cinnamon panel's Troubleshoot menu makes.
        Gio.bus_get_sync(Gio.BusType.SESSION, None).call(
            "org.Cinnamon.Melange", "/org/Cinnamon/Melange", "org.Cinnamon.Melange", "show",
            None, None, Gio.DBusCallFlags.NONE, -1, None, done)

    def message(self, title, text, kind=Gtk.MessageType.INFO, action=None):
        """Show a message. With an action, returns True if the user chose it."""
        dialog = Gtk.MessageDialog(transient_for=self.window, modal=True, message_type=kind,
                                   text=title, secondary_text=text)
        if action:
            dialog.add_button("Cancel" if kind == Gtk.MessageType.WARNING else "Later",
                              Gtk.ResponseType.CANCEL)
            dialog.add_button(action, Gtk.ResponseType.OK)
        else:
            dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        response = dialog.run()
        dialog.destroy()
        return response == Gtk.ResponseType.OK

    def choose_file(self, title, button, action):
        dialog = Gtk.FileChooserDialog(title=title, transient_for=self.window, modal=True,
                                       action=action, do_overwrite_confirmation=True)
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, button, Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        file_filter = Gtk.FileFilter()
        file_filter.set_name("Backups (*.zip)")
        file_filter.add_pattern("*.zip")
        dialog.add_filter(file_filter)
        dialog.set_current_folder(
            GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOCUMENTS) or GLib.get_home_dir())
        if action == Gtk.FileChooserAction.SAVE:
            today = GLib.DateTime.new_now_local().format("%Y-%m-%d")
            dialog.set_current_name(f"Cinnamon settings {today}.zip")
        path = dialog.get_filename() if dialog.run() == Gtk.ResponseType.OK else None
        dialog.destroy()
        return path

    def on_back_up(self):
        path = self.choose_file("Back up Cinnamon settings", "Save", Gtk.FileChooserAction.SAVE)
        if path is None:
            return
        try:
            xl_backup.back_up(path)
        except xl_backup.BackupError as e:
            self.message("The backup was not made", str(e), Gtk.MessageType.ERROR)
        else:
            self.message("Backup saved", path)

    def on_restore(self):
        path = self.choose_file("Restore Cinnamon settings", "Open", Gtk.FileChooserAction.OPEN)
        if path is None:
            return
        try:
            created = xl_backup.read_backup(path)[0].get("created", "an unknown date")
            if not self.message(
                    f"Restore the settings from {created}?",
                    "This replaces your current Cinnamon settings, panels and applets. "
                    "Your current settings are saved first.\n\n"
                    "A backup can contain applets, which are programs. "
                    "Only restore a backup that you made yourself.",
                    Gtk.MessageType.WARNING, "Restore"):
                return
            safety = xl_backup.restore(path)
        except xl_backup.BackupError as e:
            self.message("The backup was not restored", str(e), Gtk.MessageType.ERROR)
            return
        text = f"Your previous settings are saved in:\n{safety}\n\n"
        if os.environ.get("XDG_SESSION_TYPE") == "wayland":
            self.message("Settings restored", text + "Log out and back in to finish.")
        elif self.message("Settings restored", text + "Restart Cinnamon to finish.",
                          action="Restart Cinnamon"):
            self.restart_cinnamon()

    def show_shortcuts(self):
        rows = (("Up / Down", "Previous or next page in the list"),
                ("Ctrl+Page Up / Page Down", "Previous or next page, from anywhere"),
                ("Alt+Left / Right", "Back or forward (or the side buttons of the mouse)"),
                ("Alt+Home", "Overview"),
                ("Ctrl+D", "Add or remove a favorite"),
                ("Ctrl+F", "Search"),
                ("Enter", "Open the best search result"),
                ("F10", "Menu"),
                ("Right-click a page", "Favorite it, or move it to Less used"))
        dialog = Gtk.Dialog(title="Keyboard shortcuts", transient_for=self.window, modal=True,
                            resizable=False)
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        grid = Gtk.Grid(column_spacing=24, row_spacing=10, margin=20)
        for i, (keys, text) in enumerate(rows):
            grid.attach(Gtk.Label(label=keys, xalign=0, attributes=bold()), 0, i, 1, 1)
            grid.attach(Gtk.Label(label=text, xalign=0), 1, i, 1, 1)
        dialog.get_content_area().add(grid)
        dialog.show_all()
        dialog.run()
        dialog.destroy()

    def show_about(self):
        dialog = Gtk.AboutDialog(
            transient_for=self.window, modal=True, program_name=APP_NAME, version=VERSION,
            comments="A tidy home for Linux Mint's System Settings,\n"
                     "with a sidebar, favorites and quick controls.",
            website=WEBSITE, website_label="Website",
            copyright="Copyright © 2026 Wesley Hayslip\n"
                      "Developed with the help of Claude, an AI assistant by Anthropic",
            authors=["Wesley Hayslip"], license_type=Gtk.License.GPL_2_0)
        dialog.add_credit_section("Settings pages by", ["The Linux Mint team"])
        try:
            dialog.set_logo(Gtk.IconTheme.get_default().load_icon(ICON, 128, 0))
        except GLib.Error:
            dialog.set_logo_icon_name(ICON)
        dialog.run()
        dialog.destroy()

    # ---- Favorites and less used pages ----

    def id_list(self, name):
        value = self.state.get(name)
        return [i for i in value if isinstance(i, str)] if isinstance(value, list) else []

    @staticmethod
    def current_ids(chosen, ids):
        """Follow a page that was replaced by a newer one."""
        renamed = [REPLACED[i] if i not in ids and REPLACED.get(i) in ids else i for i in chosen]
        return list(dict.fromkeys(renamed))

    def find_row(self, page_id):
        return next((r for r in self.list.get_children() if r.page_id == page_id), None)

    def favorite_rows(self):
        rows = {row.page_id: row for row in self.list.get_children()}
        return [rows[i] for i in self.favorite_ids if i in rows]

    def set_favorites(self, visible_ids):
        # Keep favorites whose program is not installed right now.
        missing = [i for i in self.favorite_ids if self.find_row(i) is None]
        self.favorite_ids = visible_ids + missing
        self.state["favorites"] = self.favorite_ids
        save_state(self.state)
        self.overview.show_favorites()
        self.update_star()

    def toggle_favorite(self, page_id):
        if page_id == OVERVIEW:
            return
        ids = [row.page_id for row in self.favorite_rows()]
        if page_id in ids:
            self.favorite_ids.remove(page_id)
            ids.remove(page_id)
        else:
            ids.append(page_id)
        self.set_favorites(ids)

    def update_star(self):
        page_id = self.shown_row.page_id if self.shown_row else OVERVIEW
        self.star.set_visible(page_id != OVERVIEW)
        starred = page_id in self.favorite_ids
        self.star.get_image().set_from_icon_name(
            find_icon("starred-symbolic" if starred else "non-starred-symbolic"),
            Gtk.IconSize.BUTTON)
        self.star.set_tooltip_text(self.favorite_label(page_id) + " (Ctrl+D)")

    def favorite_label(self, page_id):
        return "Remove from favorites" if page_id in self.favorite_ids else "Add to favorites"

    def less_used_label(self, row):
        name = row.side_page.name
        return f"Move {name} back in place" if row.page_id in self.less_used \
            else f"Move {name} to Less used"

    def toggle_less_used(self, row):
        if row.page_id in self.less_used:
            self.less_used.remove(row.page_id)
        else:
            self.less_used.append(row.page_id)
        self.save_less_used()

    def reset_less_used(self):
        self.less_used.clear()
        self.save_less_used()

    def save_less_used(self):
        self.state["less_used"] = self.less_used
        save_state(self.state)
        self.list.invalidate_sort()
        self.list.invalidate_headers()

    def on_list_button(self, listbox, event):
        if not event.triggers_context_menu():
            return False
        row = listbox.get_row_at_y(int(event.y))
        if row is not None and row.page_id != OVERVIEW:
            self.row_menu(row).popup_at_pointer(event)
        return True

    def on_list_menu_key(self, listbox):
        row = listbox.get_focus_child()
        if row is None or row.page_id == OVERVIEW:
            return False
        self.row_menu(row).popup_at_widget(row, Gdk.Gravity.SOUTH, Gdk.Gravity.NORTH, None)
        return True

    def row_menu(self, row):
        menu = Gtk.Menu(attach_widget=row)
        for label, action in (
                (self.favorite_label(row.page_id), lambda *_: self.toggle_favorite(row.page_id)),
                (self.less_used_label(row), lambda *_: self.toggle_less_used(row))):
            item = Gtk.MenuItem(label=label)
            item.connect("activate", action)
            menu.append(item)
        menu.show_all()
        return menu

    # ---- The list ----

    def group_of(self, row):
        """-1 is Overview, then Cinnamon's own categories, then Less used."""
        return len(cs.CATEGORIES) if row.page_id in self.less_used else row.category_index

    def compare_rows(self, a, b):
        key_a = (self.group_of(a), locale.strxfrm(a.side_page.name))
        key_b = (self.group_of(b), locale.strxfrm(b.side_page.name))
        return (key_a > key_b) - (key_a < key_b)

    def update_header(self, row, before):
        group = self.group_of(row)
        if group < 0 or (before is not None and self.group_of(before) == group):
            row.set_header(None)
            return
        text = cs.CATEGORIES[group]["label"] if group < len(cs.CATEGORIES) else "Less used"
        label = Gtk.Label(label=text, xalign=0, margin_start=12, margin_top=12, margin_bottom=4,
                          attributes=bold())
        label.get_style_context().add_class("dim-label")
        label.show()
        row.set_header(label)

    def matches_search(self, row):
        text = self.strip_accents(self.search_entry.get_text().strip().lower())
        page = row.side_page
        return text in self.strip_accents(f"{page.name}\n{page.keywords}".lower())

    def visible_rows(self):
        return [row for row in self.list.get_children() if self.matches_search(row)]

    def onSearchTextChanged(self, widget):
        self.list.invalidate_filter()
        self.list.invalidate_headers()

    def best_match(self):
        """The first page whose name matches, or else the first keyword match."""
        rows = self.visible_rows()
        text = self.strip_accents(self.search_entry.get_text().strip().lower())
        names = {row: self.strip_accents(row.side_page.name.lower()) for row in rows}
        return min(rows, default=None, key=lambda row: (
            not names[row].startswith(text), text not in names[row]))

    def on_search_activate(self, entry):
        row = self.best_match()
        if row is not None:
            self.list.select_row(row)
            self.on_row_activated(self.list, row)

    def on_search_key(self, entry, event):
        if event.keyval == Gdk.KEY_Down:
            rows = self.visible_rows()
            if rows:
                self.list.select_row(rows[0])
                rows[0].grab_focus()
            return True
        if event.keyval == Gdk.KEY_Escape and entry.get_text():
            entry.set_text("")
            return True
        return False

    def on_row_selected(self, listbox, row):
        """Arrow keys: show the page, but never start a separate program."""
        self.cancel_pending()
        if row is not None:
            self.pending = GLib.timeout_add(KEYBOARD_DELAY_MS, self.show_pending, row)

    def show_pending(self, row):
        self.pending = 0
        self.show_page(row)
        return GLib.SOURCE_REMOVE

    def on_row_activated(self, listbox, row):
        """Click or Enter: show the page, and start it if it is a separate program."""
        self.cancel_pending()
        self.show_page(row, settled=True)
        if self.own_window(row.side_page):
            self.launch(row.side_page)

    def cancel_pending(self):
        if self.pending:
            GLib.source_remove(self.pending)
            self.pending = 0

    def select_first_page(self):
        rows = self.list.get_children()
        if not rows:
            self.show_info("dialog-error", "No settings pages could be loaded.")
            return
        wanted = cs_page_alias(ARGS.page)
        if wanted and self.find_row(wanted) is None:
            wanted = REPLACED.get(wanted, wanted)
        if wanted and self.find_row(wanted) is None:
            print(f"Page '{ARGS.page}' was not found. Try --list.", file=sys.stderr)
            wanted = None
        if not wanted and self.state.get("open_to") == "last":
            wanted = self.state.get("page")
        self.show_and_select(self.find_row(wanted) or self.find_row(OVERVIEW))

    def show_and_select(self, row, settled=True):
        """Go to a page from outside the list."""
        if not self.matches_search(row):
            self.search_entry.set_text("")
        self.list.select_row(row)
        self.cancel_pending()
        self.show_page(row, settled)
        row.grab_focus()

    def open_page(self, page_id):
        """Open a page from the Overview. "power:brightness" also picks a tab.

        A separate program just starts, and the Overview stays.
        """
        page_id, _, tab = page_id.partition(":")
        row = self.find_row(page_id)
        if row is None:
            return
        page = row.side_page
        if self.own_window(page):
            self.launch(page)
            return
        self.show_and_select(row)
        if self.own_window(page):  # it could not be shown here after all
            self.launch(page)
        if tab and page.stack is not None and page.stack.get_child_by_name(tab) is not None:
            page.stack.set_visible_child_name(tab)

    def opener(self, page_ids):
        """An action that opens the first of these pages that exists, or None."""
        for page_id in page_ids:
            if page_id.partition(":")[0] in self.page_ids:
                return lambda: self.open_page(page_id)
        return None

    # ---- Back and forward ----

    def remember(self):
        """Add the shown page to the history."""
        self.cancel_settle()
        page_id = self.shown_row.page_id
        if self.position < 0 or self.history[self.position] != page_id:
            del self.history[self.position + 1:]
            self.history.append(page_id)
            self.position = len(self.history) - 1
        self.update_arrows()
        return GLib.SOURCE_REMOVE

    def on_settled(self):
        self.settle = 0
        return self.remember()

    def cancel_settle(self):
        if self.settle:
            GLib.source_remove(self.settle)
            self.settle = 0

    def between(self):
        """True while the shown page is only being passed with the arrow keys."""
        return self.position >= 0 and self.history[self.position] != self.shown_row.page_id

    def update_arrows(self):
        self.back_button.set_sensitive(self.position > 0 or self.between())
        self.forward_button.set_sensitive(self.position < len(self.history) - 1)

    def go_back(self):
        if self.between():
            self.go_to(self.position)
        elif self.position > 0:
            self.go_to(self.position - 1)

    def go_forward(self):
        if self.position < len(self.history) - 1:
            self.go_to(self.position + 1)

    def go_to(self, position):
        self.cancel_settle()
        self.position = position
        self.show_and_select(self.find_row(self.history[position]))
        self.update_arrows()

    # ---- Pages ----

    def show_page(self, row, settled=False):
        page = row.side_page
        if page is self.shown_page:
            if settled:
                self.remember()
            return
        size = self.normal_size()
        self.leave_page()
        self.shown_page = page
        self.shown_row = row
        self.state["page"] = row.page_id
        self.title.set_text(page.name)
        list_had_focus = self.list.get_focus_child() is not None
        self.extra.hide()

        if row.page_id == OVERVIEW:
            self.stack_switcher.set_stack(None)
            self.header_stack.set_visible_child_name("content_box")
            self.main_stack.set_visible_child_name("overview_page")
            self.overview.refresh()
        elif self.show_embedded(page):
            pass
        elif page.is_standalone:
            self.show_info(page.icon, f"{page.name} opens in its own window.",
                           "Open", lambda: self.launch(page))
        else:
            try:
                self.go_to_sidepage(page, user_action=True)
                if page.stack is None:
                    self.stack_switcher.set_stack(None)
                self.content_box_sw.get_vadjustment().set_value(0)
                self.narrow_page(page)
            except Exception:
                traceback.print_exc()
                self.current_sidepage = None
                self.show_info("dialog-warning", f"{page.name} could not be shown here.",
                               "Open in System Settings",
                               lambda: self.start_program(["cinnamon-settings", row.page_id]))
        self.window.set_icon_name(ICON)  # the original shows the icon of the page
        self.window.set_title(APP_NAME if row.page_id == OVERVIEW else f"{APP_NAME} > {page.name}")
        self.update_star()
        self.cancel_settle()
        if settled:
            self.remember()
        else:
            self.settle = GLib.timeout_add(HISTORY_DELAY_MS, self.on_settled)
            self.update_arrows()
        self.top_bar.set_size_request(-1, -1)  # the original pins it to the widest state so far
        self.fit_window(size)
        if list_had_focus:
            row.grab_focus()  # some pages take the focus, which would stop arrow keys

    def own_window(self, page):
        """True if this page is a separate program that cannot be shown in this window."""
        if not page.is_standalone:
            return False
        command = page.exec_name
        return not xl_embed.can_embed(command) or self.embedded.get(command, True) is None

    def show_embedded(self, page):
        """Show a separate program in this window. Returns False if that is not possible."""
        if not page.is_standalone or self.own_window(page):
            return False
        command = page.exec_name
        if command not in self.embedded:
            try:
                self.embedded[command] = xl_embed.load(command, self.window)
                self.main_stack.add_named(self.embedded[command][0], command)
                for widget in self.embedded[command][1].xl_controls:
                    widget.xl_command = command
                    self.extra.pack_start(widget, False, False, 0)
            except (Exception, SystemExit):
                traceback.print_exc()
                self.embedded[command] = None
                return False
        self.stack_switcher.set_stack(None)
        self.header_stack.set_visible_child_name("content_box")
        self.main_stack.set_visible_child_name(command)
        mine = [w for w in self.extra.get_children() if w.xl_command == command]
        for widget in self.extra.get_children():
            widget.set_visible(widget in mine)
        self.extra.set_visible(bool(mine))
        return True

    def narrow_page(self, page):
        """Make a page fit the narrowest window, if it can. Returns True if it changed.

        Cinnamon leaves 80 pixels free on both sides of its pages, which wide pages
        can do without. On Hot Corners, the drawing can be smaller.
        """
        content = self.main_stack.get_visible_child()
        extra = content.get_preferred_width()[0] - (WIDTH - self.sidebar_width - 1)
        if extra <= 0:
            return False
        drawing = getattr(getattr(page, "module", None), "cornerDisplay", None)
        width = drawing.get_size_request()[0] if drawing is not None else 0
        if width > 0:
            drawing.set_size_request(max(120, width - extra), -1)
            return width > 120

        # All tabs of a page get the same margins, so that nothing jumps between them.
        changed = False
        waiting = [content]
        while waiting:
            widget = waiting.pop()
            margin = min(widget.get_margin_start(), widget.get_margin_end())
            if margin >= 40:
                smaller = max(SMALLEST_MARGIN, margin - (extra + 1) // 2)
                widget.set_margin_start(smaller)
                widget.set_margin_end(smaller)
                changed = True
            elif isinstance(widget, Gtk.Container):
                waiting.extend(widget.get_children())
        return changed

    def normal_size(self):
        """The size the user chose, without what a wide page added to it."""
        size = tuple(self.window.get_size())
        if self.grown and size == self.grown[1]:
            return self.grown[0]
        return size

    def fit_window(self, size):
        """Return to the chosen size after a page that needed a wider window."""
        if not self.window.get_mapped() or self.window.is_maximized():
            return
        if tuple(self.window.get_size()) != size:
            self.window.resize(*size)
        self.grown = None

        def check():
            now = tuple(self.window.get_size())
            if now[0] > size[0] and self.shown_page is page:
                if self.narrow_page(page):  # something was added after the page opened
                    self.fit_window(size)
                else:
                    self.grown = (size, now)
            return GLib.SOURCE_REMOVE
        page = self.shown_page
        GLib.timeout_add(150, check)

    def leave_page(self):
        """What the original does when its Back button is pressed."""
        for child in self.content_box.get_children():
            child.hide()
            if child.get_name() == "c_box":
                for c_widget in child.get_children():
                    c_widget.hide()
        module = getattr(self.current_sidepage, "module", None)
        if module is not None and hasattr(module, "on_navigate_out_of_module"):
            try:
                module.on_navigate_out_of_module()
            except Exception:
                traceback.print_exc()
        self.current_sidepage = None

    def show_info(self, icon, text, button=None, action=None):
        self.stack_switcher.set_stack(None)
        self.info_icon.set_from_icon_name(icon, Gtk.IconSize.DIALOG)
        self.info_label.set_text(text)
        self.info_button.set_visible(button is not None)
        if button is not None:
            self.info_button.set_label(button)
            self.info_action = action
        self.header_stack.set_visible_child_name("content_box")
        self.main_stack.set_visible_child_name("info_page")

    def launch(self, page):
        self.launch_command(page.exec_name.split())

    def launch_command(self, command):
        """Start a separate program. A double click must not start it twice."""
        if command in self.starting:
            return
        self.starting.append(command)
        self.show_busy()

        def finished():
            self.starting.remove(command)
            self.show_busy()
            return GLib.SOURCE_REMOVE
        GLib.timeout_add(LAUNCH_MS, finished)
        self.start_program(command)

    def show_busy(self):
        window = self.window.get_window()
        if window is not None:
            window.set_cursor(Gdk.Cursor.new_from_name(window.get_display(), "progress")
                              if self.starting else None)

    def start_program(self, command):
        try:
            process = subprocess.Popen(command)
            GLib.child_watch_add(GLib.PRIORITY_DEFAULT, process.pid, lambda *_: None)
        except OSError as e:
            self.message(f"Could not start {command[0]}", e.strerror, Gtk.MessageType.ERROR)

    def maybe_resize(self, side_page):
        pass  # keep the window steady; tall pages scroll

    def back_to_icon_view(self, widget):
        pass  # there is no icon grid to go back to

    # ---- Window ----

    def on_shortcut(self, window, event):
        modifiers = event.state & Gtk.accelerator_get_default_mod_mask()
        if modifiers == Gdk.ModifierType.MOD1_MASK:
            action = {Gdk.KEY_Left: self.go_back, Gdk.KEY_Right: self.go_forward,
                      Gdk.KEY_Home: lambda: self.show_and_select(self.find_row(OVERVIEW))
                      }.get(event.keyval)
            if action:
                action()
            return action is not None
        if not modifiers and event.keyval == Gdk.KEY_F10:
            self.menu_button.clicked()
            return True
        if modifiers != Gdk.ModifierType.CONTROL_MASK:
            return False
        if event.keyval in (Gdk.KEY_d, Gdk.KEY_D):
            self.toggle_favorite(self.shown_row.page_id)
            return True
        if event.keyval in (Gdk.KEY_f, Gdk.KEY_F):
            self.search_entry.grab_focus()
            return True
        step = {Gdk.KEY_Page_Down: 1, Gdk.KEY_Page_Up: -1}.get(event.keyval)
        if step is None:
            return False
        rows = self.visible_rows()
        if rows:
            current = self.list.get_selected_row()
            index = rows.index(current) + step if current in rows else 0
            row = rows[index % len(rows)]
            self.list.select_row(row)
            row.grab_focus()
        return True

    def on_mouse_button(self, window, event):
        action = {8: self.go_back, 9: self.go_forward}.get(event.button)
        if action:
            action()
        return action is not None

    def saved_size(self):
        size = self.state.get("size")
        if isinstance(size, list) and len(size) == 2 and all(isinstance(n, int) and n > 0 for n in size):
            # Older versions started at 1060 or about 980 wide. Keep any larger width.
            if self.state.get("version", "1.4") == "1.4" and size[0] <= 1070:
                return WIDTH, size[1]
            return size
        return WIDTH, HEIGHT

    def on_close(self, window, event):
        self.cancel_pending()
        self.cancel_settle()
        self.leave_page()
        if not window.is_maximized():
            self.state["size"] = list(self.normal_size())
            self.state["version"] = VERSION
        save_state(self.state)
        return False


def cs_page_alias(name):
    aliases = getattr(cs, "CS_MODULE_ALIASES", None) or getattr(cs, "ARG_REWRITE", {})
    return aliases.get(name, name)


def main():
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    # Cinnamon 6.4 and older take no arguments here.
    takes_args = len(inspect.signature(cs.MainWindow.__init__).parameters) > 1
    app = SidebarWindow(argparse.Namespace(module=None, tab=None, sort=None, panel=None)) \
        if takes_args else SidebarWindow()
    if ARGS.list:
        for row in app.list.get_children():
            print(f"{row.page_id:32} {row.side_page.name}")
        return
    if ARGS.timing:
        GLib.timeout_add(100, xl_timing.beat)
    app.run(None)


if __name__ == "__main__":
    main()
