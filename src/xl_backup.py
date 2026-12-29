"""Back up and restore Cinnamon's settings as one zip file.

Included: every setting under /org/cinnamon/, the options of each applet,
desklet and extension, and the ones the user downloaded.
"""

import configparser
import json
import os
import subprocess
import time
import zipfile

DCONF_DIR = "/org/cinnamon/"
FORMAT = "xl-system-settings-backup"
CONFIG_HOME = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
DATA_HOME = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
# Name inside the zip -> folder on this computer
FOLDERS = {
    "spice-options": os.path.join(CONFIG_HOME, "cinnamon", "spices"),
    "applets": os.path.join(DATA_HOME, "cinnamon", "applets"),
    "desklets": os.path.join(DATA_HOME, "cinnamon", "desklets"),
    "extensions": os.path.join(DATA_HOME, "cinnamon", "extensions"),
}
SAFETY_DIR = os.path.join(DATA_HOME, "xl-system-settings", "before-restore")


class BackupError(Exception):
    pass


def dconf(*args, text=None):
    try:
        result = subprocess.run(["dconf", *args], input=text, capture_output=True, text=True)
    except FileNotFoundError:
        raise BackupError("The 'dconf' program is missing. Install the dconf-cli package.")
    if result.returncode != 0:
        raise BackupError(result.stderr.strip() or "dconf failed")
    return result.stdout


def parse_keys(dump):
    """Return the full path of every key in a dconf dump."""
    parser = configparser.RawConfigParser(strict=False, delimiters=("=",),
                                          comment_prefixes=("#",), default_section="\0")
    parser.optionxform = str
    parser.read_string(dump)
    keys = set()
    for section in parser.sections():
        prefix = DCONF_DIR if section == "/" else f"{DCONF_DIR}{section}/"
        keys.update(prefix + key for key in parser.options(section))
    return keys


def back_up(path):
    settings = dconf("dump", DCONF_DIR)
    partial = path + ".part"
    try:
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("backup.json", json.dumps(
                {"format": FORMAT, "version": 1, "created": time.strftime("%Y-%m-%d %H:%M")}))
            archive.writestr("settings.ini", settings)
            for name, folder in FOLDERS.items():
                for root, _dirs, files in os.walk(folder):
                    for file in files:
                        full = os.path.join(root, file)
                        if os.path.isfile(full):
                            archive.write(full, os.path.join(name, os.path.relpath(full, folder)))
        os.replace(partial, path)
    except (OSError, ValueError) as e:
        if os.path.exists(partial):
            os.remove(partial)
        raise BackupError(str(e))


def read_backup(path):
    """Check a backup completely before anything is changed."""
    try:
        with zipfile.ZipFile(path) as archive:
            info = json.loads(archive.read("backup.json"))
            if info.get("format") != FORMAT or info.get("version") != 1:
                raise BackupError("This file is not a backup made by this program.")
            if archive.testzip() is not None:
                raise BackupError("The backup file is damaged.")
            settings = archive.read("settings.ini").decode("utf-8")
            keys = parse_keys(settings)
            files = {}
            for member in archive.infolist():
                if member.is_dir() or member.filename in ("backup.json", "settings.ini"):
                    continue
                name, _, relative = member.filename.partition("/")
                parts = relative.split("/")
                if name not in FOLDERS or not relative or any(p in ("", ".", "..") for p in parts):
                    raise BackupError("The backup contains an unexpected file.")
                files[member.filename] = os.path.join(FOLDERS[name], *parts)
    except BackupError:
        raise
    except (OSError, ValueError, KeyError, AttributeError, zipfile.BadZipFile, configparser.Error):
        raise BackupError("This file is not a backup made by this program.")
    if not keys:
        raise BackupError("The backup contains no settings.")
    return info, settings, keys, files


def write_files(path, files):
    with zipfile.ZipFile(path) as archive:
        for member, target in files.items():
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with archive.open(member) as source, open(target, "wb") as out:
                out.write(source.read())
            mode = archive.getinfo(member).external_attr >> 16 & 0o777
            if mode:
                os.chmod(target, mode | 0o600)


def restore(path):
    """Restore a backup. Returns the path of a backup of the settings it replaced."""
    _info, settings, keys, files = read_backup(path)
    os.makedirs(SAFETY_DIR, exist_ok=True)
    name = os.path.join(SAFETY_DIR, time.strftime("before-restore %Y-%m-%d %H.%M.%S"))
    safety, number = f"{name}.zip", 2
    while os.path.exists(safety):
        safety, number = f"{name} ({number}).zip", number + 1
    back_up(safety)
    before = dconf("dump", DCONF_DIR)

    # Cinnamon deletes an applet's options as soon as the applet leaves the panel.
    # So never clear everything first: put the files in place, load the settings in
    # one step, and only then reset the keys that the backup does not have.
    try:
        write_files(path, files)
        dconf("load", DCONF_DIR, text=settings)
        for key in sorted(parse_keys(before) - keys):
            dconf("reset", key)
    except (OSError, BackupError) as e:
        try:
            write_files(safety, read_backup(safety)[3])
            dconf("load", DCONF_DIR, text=before)
        except (OSError, BackupError):
            pass
        raise BackupError(f"{e}\n\nYour previous settings are saved in:\n{safety}")
    return safety
