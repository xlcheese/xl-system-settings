<p align="center"><img src="src/icons/hicolor/scalable/apps/io.github.xlcheese.XlSystemSettings.svg" width="128" alt=""></p>

<h1 align="center">xl-System Settings</h1>

A tidy home for Linux Mint's System Settings that helps you find what you're looking for.
Your settings open in one window, with a sidebar to quickly see and switch between them.
The Overview page gives you brief hardware information, Favorites for the settings you use
most, and a few Quick controls.

<p align="center"><a href="#install">Install on Linux Mint 22 and 27</a></p>

<p align="center">
  <img src="screenshots/xl-SystemSettingslighttheme.png" width="840"
       alt="xl-System Settings in a custom light theme">
</p>

| Mint's System Settings | xl-System Settings |
|---|---|
| ![Mint's System Settings, a grid of icons](screenshots/MintSystemSettings.png) | ![xl-System Settings, a sidebar and the Overview page](screenshots/xl-SystemSettingsSideBySide.png) |

It has no settings pages of its own. It loads the pages of the `cinnamon-settings`
already on your computer, so they look and behave the same and update with Cinnamon.
The original System Settings is not changed.

This is a 0.9 test version. It is developed on Linux Mint 22.3 (Cinnamon 6.6) and
Linux Mint 27 (Cinnamon 6.8). It needs Cinnamon 6.0 or newer.

## Screenshots

<table>
  <tr>
    <td width="50%"><img src="screenshots/xl-SystemSettingslighttheme.png" alt="Overview"><br>Overview, in a custom light theme</td>
    <td width="50%"><img src="screenshots/xl-SystemSettings.png" alt="Overview"><br>Overview, in a custom dark theme</td>
  </tr>
  <tr>
    <td><img src="screenshots/xl-SystemSettingsThemes.png" alt="Themes"><br>Themes</td>
    <td><img src="screenshots/xl-SystemSettingsBackgrounds.png" alt="Backgrounds"><br>Backgrounds, in a dark theme</td>
  </tr>
  <tr>
    <td><img src="screenshots/xl-SystemSettingsApplets.png" alt="Applets"><br>Applets</td>
    <td><img src="screenshots/xl-SystemSettingPowerManagement.png" alt="Power Management"><br>Power Management on a laptop</td>
  </tr>
</table>

## Overview

- **The computer:** Mint and Cinnamon versions, processor and graphics cards.
- **Favorites:** click the star next to a page's title. Drag to reorder, or right-click.
- **Quick controls:** volume, brightness, Wi-Fi, Bluetooth, Night Light, Do Not Disturb and
  battery. Each one appears only if the computer has it.
- **System status:** updates, disk space and memory, plus a needed restart and Mint's
  system reports when there are any.

Click an icon or its name to open the matching settings or program.

Languages, Input Method and Mint 27's Account Details are separate programs too, but they are
shown inside this window. If that fails, they open in their own window as before.

Other settings that are separate programs, such as System Information, just open when you click
them on the Overview. In the sidebar they also have a page, for the star and for Back.

## Less used

Right-click a page in the sidebar to move it to a "Less used" group at the bottom.
Search still finds it, and the menu can put every page back.

## Backup

The menu can save and restore everything under `/org/cinnamon/`, the options of applets,
desklets and extensions, and the ones you downloaded. Downloaded themes, icons and
wallpaper files are not included.

Restoring first saves the current settings in
`~/.local/share/xl-system-settings/before-restore/`.

A backup can contain applets, which are programs. Only restore backups you made yourself.

## Keyboard

| Key | Action |
|---|---|
| Up / Down | Previous or next page |
| Ctrl+Page Up / Page Down | The same, from anywhere in the window |
| Alt+Left / Right | Back or forward |
| Alt+Home | Overview |
| Ctrl+D | Add or remove a favorite |
| Ctrl+F | Search |
| F10 | Menu |

`xl-system-settings themes` opens one page. `--list` shows the page names.

## Menu

Besides backup and restore, the menu can restart Cinnamon and open Looking Glass,
Cinnamon's troubleshooting tool.

## Install

From the xl-apps PPA, so new versions come through Update Manager like any
other app:

```bash
sudo add-apt-repository ppa:xl-cheese/xl-apps
```

```bash
sudo apt update && sudo apt install xl-system-settings
```

Or download the `.deb` file from the
[Releases](https://github.com/xlcheese/xl-system-settings/releases) page, then run this in
the download folder:

    sudo apt install ./xl-system-settings_*_all.deb

Open **xl-System Settings** from the menu. Remove it with
`sudo apt remove xl-system-settings`.

To try it without installing: `python3 src/xl-system-settings.py`

To build the package yourself, install the tools with
`sudo apt install build-essential debhelper dh-python`, then run `./build-deb.sh`.
The result is in `dist/`.

## License

Copyright © 2026 Wesley Hayslip. Developed with the help of Claude, an AI assistant by
Anthropic. The settings pages are part of the Cinnamon desktop, by the Linux Mint team.

GPL-2.0-or-later, like Cinnamon. See [LICENSE](LICENSE).
