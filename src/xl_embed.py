"""Show Mint's Languages, Input Method and Account Details programs as pages of this window.

Their own code runs unmodified. It believes it has a window of its own; its
contents are placed in a page here instead. Anything unexpected raises an
exception, and the caller then starts the program in its own window as usual.
"""

import gettext
import importlib.util
import os
import subprocess
import sys
import threading
import xml.etree.ElementTree as ElementTree

from gi.repository import GLib, Gtk

try:
    import setproctitle
except ImportError:
    setproctitle = None

LOCALE_DIR = os.environ.get("XL_MINTLOCALE_DIR", "/usr/lib/linuxmint/mintlocale")
SYSADM_DIR = os.environ.get("XL_MINTSYSADM_DIR", "/usr/lib/linuxmint/mintsysadm")


class Program:
    def __init__(self, folder, file, class_name, *arguments):
        self.folder = folder
        self.path = os.path.join(folder, file)
        self.class_name = class_name  # the class that builds its window
        self.arguments = arguments


PROGRAMS = {
    "mintlocale": Program(LOCALE_DIR, "mintlocale.py", "MintLocale"),
    "mintlocale-im": Program(LOCALE_DIR, "im.py", "IM"),
    # Mint 27. It wants its Gtk.Application, but only stores it.
    "mintsysadm-settings-user": Program(SYSADM_DIR, "settings_user.py", "MainWindow", None),
}


def can_embed(command):
    return command in PROGRAMS and os.path.exists(PROGRAMS[command].path)


class StandIn:
    """Replaces a module in the program's code, with a few names changed."""

    def __init__(self, original, **changes):
        self.__dict__.update(changes)
        self._original = original

    def __getattr__(self, name):
        return getattr(self._original, name)


class PageWindow:
    """What the program gets instead of its own window."""

    def __init__(self, real_window, host):
        self.real_window = real_window
        self.host = host

    def __getattr__(self, name):
        return getattr(self.host, name)

    def get_window(self):
        # Used for the busy pointer. Only this page should show it.
        return self

    def set_cursor(self, cursor):
        window = self.host.get_window()
        if window is not None:
            window.set_cursor(cursor)

    def ignore(self, *_args, **_kwargs):
        pass

    # The page and its title belong to the main window.
    set_title = set_icon_name = connect = show = present = ignore

    def show_all(self):
        self.host.show_all()


class PageBuilder(Gtk.Builder):
    """Loads the program's window without ever putting it on the screen."""

    real_window = None  # set for each program by load()

    def add_from_file(self, path):
        tree = ElementTree.parse(path)
        window = tree.find(".//object[@id='main_window']")
        for prop in window.findall("property[@name='visible']"):
            window.remove(prop)
        result = self.add_from_string(ElementTree.tostring(tree.getroot(), encoding="unicode"))

        window = super().get_object("main_window")
        # An event box has its own area on the screen, for the busy pointer.
        host = Gtk.EventBox()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        host.add(box)
        title_bar = window.get_titlebar()
        controls = title_bar.get_custom_title() if isinstance(title_bar, Gtk.HeaderBar) else None
        if controls is not None:
            title_bar.set_custom_title(None)
            for widget in controls.get_children():
                widget.set_margin_top(0)
                widget.set_margin_bottom(0)
        content = window.get_child()
        window.remove(content)
        box.pack_start(content, True, True, 0)
        self.page_window = PageWindow(self.real_window, host)
        self.page_window.controls = [controls] if controls is not None else []
        self.empty_window = window  # keep it, or its "destroy" handlers would run
        return result

    def get_object(self, name):
        return self.page_window if name == "main_window" else super().get_object(name)


def refuse_to_exit(*_args):
    raise RuntimeError("the program wanted to quit")


def install_apt_parent(module):
    """Dialogs for installing packages need a real window to belong to."""
    if not hasattr(module, "aptkit"):
        return
    original = module.aptkit.simpleclient

    def client(parent=None):
        return original.SimpleAPTClient(getattr(parent, "real_window", parent))
    module.aptkit = StandIn(module.aptkit, simpleclient=StandIn(original, SimpleAPTClient=client))


def with_background_install(base):
    """The original waits for "Install / Remove Languages", which freezes its window."""
    if not hasattr(base, "button_install_remove_clicked"):
        return base

    class Installer(base):
        def button_install_remove_clicked(self, button):
            button.set_sensitive(False)

            def wait():
                try:
                    subprocess.run(["pkexec", "add-remove-locales"])
                except OSError as e:
                    print(f"add-remove-locales: {e}", file=sys.stderr)
                GLib.idle_add(finished)

            def finished():
                button.set_sensitive(True)
                for name in ("build_lang_list", "set_system_locale", "set_num_installed"):
                    if hasattr(self, name):
                        getattr(self, name)()
                return GLib.SOURCE_REMOVE
            threading.Thread(target=wait, daemon=True).start()
    return Installer


def load(command, real_window):
    """Build the program's page. Returns (widget, program); keep both."""
    source = PROGRAMS[command]
    if source.folder not in sys.path:
        sys.path.append(source.folder)  # it has modules of its own

    # Loading it changes the names and language file of the whole application.
    program_name, domain = GLib.get_prgname(), gettext.textdomain()
    process_name = setproctitle.getproctitle() if setproctitle else None
    try:
        spec = importlib.util.spec_from_file_location(
            "xl_embedded_" + command.replace("-", "_"), source.path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        GLib.set_prgname(program_name)
        gettext.textdomain(domain)
        if setproctitle:
            setproctitle.setproctitle(process_name)
    if hasattr(module, "APP"):  # the others already use a language file of their own
        translation = gettext.translation(
            module.APP, getattr(module, "LOCALE_DIR", None), fallback=True)
        module._ = translation.gettext
        module.gettext = StandIn(gettext, gettext=translation.gettext, ngettext=translation.ngettext)

    builder = type("Builder", (PageBuilder,), {"real_window": real_window})
    module.Gtk = StandIn(Gtk, Builder=builder, main_quit=lambda *_: None)
    if hasattr(module, "sys"):
        module.sys = StandIn(sys, exit=refuse_to_exit)  # it would close this whole window
    if hasattr(module, "XApp"):
        module.XApp = StandIn(module.XApp, set_window_icon_name=lambda *_: None)
    install_apt_parent(module)

    program = with_background_install(getattr(module, source.class_name))(*source.arguments)
    host = program.window.host
    program.xl_controls = program.window.controls  # shown in the row of the page's title
    if command == "mintsysadm-settings-user":
        host.show_all()  # normally done by its Gtk.Application
        program.window = real_window  # from now on only used as the parent of its dialogs
    toolbar = getattr(program, "toolbar", None)
    if isinstance(toolbar, Gtk.Toolbar) and not toolbar.get_children():
        toolbar.set_no_show_all(True)
        toolbar.hide()
    page = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
    page.add(host)
    host.get_child().show()
    host.show()
    page.show()
    return page, program
