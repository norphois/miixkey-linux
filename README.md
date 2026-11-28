# miixkey-linux

[![Tests](https://github.com/norphois/miixkey-linux/actions/workflows/tests.yml/badge.svg)](https://github.com/norphois/miixkey-linux/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Platform: Fedora](https://img.shields.io/badge/platform-Fedora%20(KDE%20%7C%20GNOME)-informational)

**Unofficial Linux companion app for the MiixPro MiixKey v2 hardware password manager.**

The manufacturer ships companion apps for Windows and macOS only. miixkey-linux fills that gap:
a Qt desktop app for KDE Plasma and GNOME with a tray icon, plus a `miixkey` command line tool. It manages the password
database on the device, keeps it in sync with KeePassXC, sets the clock, and shows passkeys and
smart card keys. It also handles keyboard scripts, wallpapers, backups and firmware updates.

![Overview page of miixkey-linux](docs/screenshots/overview.png)

> [!IMPORTANT]
> This project is **not affiliated with or endorsed by MiixPro**. It is an independent clean-room
> implementation. The published macOS source (0.9.4) was used only as a reference for file formats
> and firmware limits; no code was copied. Use it at your own risk. Keep backups, and see
> [Safety first](#safety-first).

## Features

| Area | What you can do |
|---|---|
| **Device** | Status at a glance with traffic-light health checks; guided setup checklist; self-test with a secret-free diagnostic report; automatic mount and time sync on plug-in |
| **Passwords** | Edit entries on the device or in KeePassXC with live firmware limits; password generator; import from Bitwarden, Chrome, Firefox and CSV; TOTP from QR codes |
| **Database** | Check any `.kdbx` for device compatibility, convert it to the firmware profile, repair entries, upload it; KDBX 4.1 files are uploaded as an in-memory 4.0 copy |
| **KeePassXC sync** | Two-way comparison and merge with a preview of both directions |
| **Security checks** | Weak, duplicate, old and too-long passwords; optional breach check (HIBP, k-anonymity); 2FA recommendations from 2fa.directory |
| **Passkeys (FIDO2)** | Info, PIN retry counter, list and delete single passkeys, change PIN – **deliberately no reset** |
| **OpenPGP & PIV** | Keys, certificates and PIN counters of the smart card; change PINs and export keys via GnuPG / yubico-piv-tool |
| **SSH** | Create or adopt FIDO2 (`ed25519-sk`) keys and install them on servers; OpenPGP keys via gpg-agent |
| **Linux integration** | Lock the screen on unplug, sign Git commits, `sudo` and login by touch (pam_u2f) – your password keeps working |
| **Emergency & duress** | Explain, upload and remove `emg.kdbx` / `drs.kdbx`; generate a believable decoy database |
| **Content** | Ducky script editor with syntax check and templates; wallpaper editor with RGB565 preview and found-it template |
| **Maintenance** | Versioned database backups; encrypted full backup and migration; printable emergency sheet (PDF); firmware download with SHA-256 check |
| **Extras** | Card inventory of the five cards; Jade wallet and Chameleon (NFC/RFID) helpers; keyboard layout test |

The interface is available in English, German, French and Italian and follows the system language.

<table>
  <tr>
    <td><img src="docs/screenshots/setup.png" alt="Setup checklist"></td>
    <td><img src="docs/screenshots/passkeys.png" alt="Passkeys page"></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/entries.png" alt="Password entries editor"></td>
    <td><img src="docs/screenshots/wallpaper.png" alt="Wallpaper editor"></td>
  </tr>
</table>

## Installation

miixkey-linux runs on **Fedora 44 or newer with KDE Plasma or GNOME**. It is packaged as an RPM,
so `dnf` pulls in every dependency (PySide6, pykeepass, python-fido2, pyscard, pcsc-lite, CCID,
OpenSC, libfido2, GnuPG, udisks2 …), plus the right helpers for your desktop.

```sh
git clone https://github.com/norphois/miixkey-linux.git
cd miixkey-linux
./install.sh            # builds the RPM in a Fedora container (podman) and installs it with dnf
./install.sh --remove   # uninstall
```

The package also:

- starts the time sync automatically whenever the MiixKey is plugged in (`journalctl -u miixkey-timesync`);
- registers the MiixKey with the CCID smart card driver (OpenPGP/PIV), again after every driver update;
- adds **MiixKey** to the application menu and enables the tray icon at login on first start.

> [!NOTE]
> **GNOME:** GNOME has no tray area by default. The package installs the *AppIndicator and
> KStatusNotifierItem Support* extension; enable it once in the **Extensions** app (or log out and
> in again) to keep MiixKey running in the background. Without it MiixKey still works, but only
> while its window is open, and messages arrive as normal desktop notifications.

### Supported systems

| System | Status |
|---|---|
| Fedora, KDE Plasma | developed and tested with real hardware |
| Fedora, GNOME | supported |
| Other distributions and desktops (Debian, Ubuntu, Arch, niri, …) | not supported – may work, pull requests welcome |

This is a spare-time project. There are no packages for other distributions and no promise of
support. The code is plain Python 3.11+, so it should run wherever its dependencies are available
(see the [development setup](docs/MANUAL.md#other-distributions--development-setup)).

## Quick start

1. Start **MiixKey** from the application menu (or `miixkey gui`).
2. Plug in the MiixKey and unlock it. Confirm once that this is your own device.
3. Open **Setup** and work through the checklist. Each step jumps to the page where it is done.

The full walk-through is in the **[user manual](docs/MANUAL.md)**.

## Command line

```sh
miixkey status                     # device, network, drive, database
miixkey timesync                   # set the device clock now
miixkey check [FILE]               # device compatibility of a database (default: the one on the device)
miixkey header FILE                # format of a KDBX file without the password
miixkey deploy FILE [--replace]    # check, back up, upload, store the import password
miixkey fido [info|list|change-pin]
miixkey card                       # OpenPGP / PIV overview (read-only)
miixkey gui [--tray]
```

All commands are listed in the [manual](docs/MANUAL.md#command-line-reference) and via `miixkey --help`.

## Safety first

The MiixKey holds secrets that cannot be recreated – above all its **passkeys**. The app is built
around that:

- There is **no FIDO reset**, no factory reset and no wipe anywhere in the code.
- FIDO PINs are never stored, never sent automatically and never retried. With 3 or fewer remaining
  attempts the app refuses to send a PIN at all.
- Every database upload is checked against the firmware limits and backed up first.
- The master password is written only to a mounted device you confirmed as yours. The firmware
  clears it after the import.
- Master passwords are remembered only if you want (never / session / system keyring).

Found a security problem? Please read [SECURITY.md](SECURITY.md) and report it privately.

## Documentation

- [User manual](docs/MANUAL.md) – installation, every page, command line, troubleshooting
- [Firmware notes](docs/MANUAL.md#firmware-facts) – what the device accepts and how it talks to the computer
- [Changelog](CHANGELOG.md)
- [Contributing](CONTRIBUTING.md)

## License

[MIT](LICENSE) © 2026 Patrick Eyring

MiixKey and MiixPro are names of their respective owners and are used here only to describe
compatibility.
