# miixkey-linux user manual

This manual covers version 0.25 of miixkey-linux, the unofficial Linux companion app for the
**MiixPro MiixKey v2**. It explains installation, the first setup, every page of the app, the
command line and what to do when something goes wrong.

- [1. Before you start](#1-before-you-start)
- [2. Installation](#2-installation)
- [3. How the MiixKey talks to the computer](#3-how-the-miixkey-talks-to-the-computer)
- [4. First setup](#4-first-setup)
- [5. Everyday tasks](#5-everyday-tasks)
- [6. The pages in detail](#6-the-pages-in-detail)
- [7. Command line reference](#command-line-reference)
- [8. Files and folders](#8-files-and-folders)
- [9. Firmware facts](#firmware-facts)
- [10. Troubleshooting](#10-troubleshooting)

---

## 1. Before you start

The MiixKey stores secrets that **cannot be recreated**. This applies above all to its passkeys
(FIDO2). If you lose them, you have to recover every affected account through the service's
recovery process. Please keep these rules in mind:

- Keep a **second sign-in method** (a second key or recovery codes) for important accounts.
- Create an **encrypted full backup** after setting up and after every larger change
  (page *Backup & migration*).
- Never enter the **duress PIN** for testing. It deletes data on the device immediately and for good.
- miixkey-linux never resets the FIDO module and never wipes the device. These functions are left
  out of the code on purpose.

## 2. Installation

### Fedora (recommended)

Requirements: Fedora 44 (or newer) with KDE Plasma or GNOME, `git`, `podman` and `sudo` rights.

```sh
git clone https://github.com/norphois/miixkey-linux.git
cd miixkey-linux
./install.sh
```

`install.sh` builds the RPM in a clean Fedora container and installs it with `dnf`. The RPM:

| Part | Purpose |
|---|---|
| `/usr/bin/miixkey` | command line tool and GUI launcher |
| `miixkey.desktop` | entry **MiixKey** in the application menu |
| udev rule `70-miixkey.rules` | access to the device for the logged-in user, starts the time sync on plug-in |
| `miixkey-timesync.service` | sends the time once the device's network interface is up |
| `ccid-register` helper | adds the MiixKey to the CCID smart card driver (needed for OpenPGP/PIV) |
| `pam-helper` helper | used by the app (with polkit) to set up `sudo`/login with the MiixKey |

Depending on the desktop, the RPM also recommends the matching password prompt for SSH
(`ksshaskpass` on KDE, `openssh-askpass` on GNOME) and, on GNOME, the tray extension.

### GNOME

GNOME shows no tray icons by default. To keep MiixKey running in the background:

1. Open the **Extensions** app (log out and in once if the extension is not listed yet).
2. Enable **AppIndicator and KStatusNotifierItem Support**.
3. Restart MiixKey.

Without the extension MiixKey works the same, with three differences: the window opens at every
start, closing the window quits the app, and messages appear as normal desktop notifications. The
autostart is only set up once a tray is available.

To update, pull the new version and run `./install.sh` again. To uninstall run
`./install.sh --remove`. Your settings and backups in your home folder stay untouched.

### Other distributions / development setup

Other distributions are not supported, but the app may work there. You need the Python packages
listed in `pyproject.toml` and the system tools listed in `packaging/miixkey.spec`.

```sh
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -e '.[gui,fido,smartcard,dev]'
.venv/bin/miixkey gui
```

In this setup the udev rule, the time sync service and the CCID registration are not installed.
You can copy them from `packaging/` by hand.

## 3. How the MiixKey talks to the computer

The device has two USB modes. You switch between them on the device under
*Settings → USB Mode*.

| Mode | What the computer sees | Used for |
|---|---|---|
| **Normal mode** | keyboard, FIDO HID, smart card reader (CCID), network interface (USB NCM) | typing passwords, passkeys, OpenPGP/PIV, time sync |
| **USB mode** | keyboard and a FAT drive | database, `MiixKeyConfig.txt`, scripts, wallpaper, firmware files |

Everything that changes **files** on the device (database, scripts, wallpaper, firmware) needs
**USB mode**. Passkeys, smart card functions and the time sync need **normal mode**.

> [!IMPORTANT]
> Always **eject** the drive in the app before you leave USB mode. The app flushes all writes
> and unmounts the drive. Otherwise the last changes can be lost and the FAT file system can be damaged.

## 4. First setup

![Setup checklist](screenshots/setup.png)

1. Start **MiixKey** from the application menu. On first start the app adds itself to autostart
   (tray icon only; on GNOME only once the tray extension is enabled). You can turn this off under
   *Settings*.
2. Plug in the MiixKey and unlock it on the device.
3. **Confirm your device.** The app shows the serial number and asks whether this is your own
   MiixKey. Compare the number with *Settings → About* on the device. Only a confirmed device ever
   receives your database password. This protects you against foreign or counterfeit devices.
4. Open the **Setup** page. It is a checklist of the recommended steps. Steps the app can detect
   are ticked automatically. Tick the others yourself when done. **Open** jumps to the right page.

The steps are:

| Step | Where |
|---|---|
| Firmware up to date | *Firmware* – enter the installed version (device: *Settings → About*) |
| Time zone | set it on the device (*Settings → System → Timezone*), enter the same value on *Overview* |
| Device name | *Overview* – useful if you own several keys |
| Keyboard test | *Keyboard test* – checks that every character arrives correctly |
| FIDO PIN set and written down | set with the first passkey; note where you keep it on the emergency sheet |
| OpenPGP/PIV PINs changed *(optional)* | *OpenPGP & PIV* – replace the factory PINs 123456 / 12345678 |
| KeePassXC file linked | *KeePassXC sync* – choose your main database |
| Database on the device | *Check database* or *KeePassXC sync* |
| Cards recorded in the inventory | *Card inventory* |
| SSH key *(optional)* | *SSH* |
| sudo per MiixKey *(optional)* | *Linux integration* |
| Second key / recovery codes | outside the app – for every important account |
| Full backup | *Backup & migration* |
| Emergency sheet | *Backup & migration* – print it, fill it in, keep it safe |

*Start over…* removes all manual ticks, for example after the device has been reset. Your data
and settings stay unchanged.

## 5. Everyday tasks

### Upload your KeePassXC database to the device

1. Switch the device to **USB mode**. The drive is mounted automatically.
2. Open **KeePassXC sync**, choose your KeePassXC file (once) and click compare.
3. The app shows what differs in both directions. Merge, then upload.
4. **Eject** the drive, leave USB mode and choose *Reload Database* on the device.

The app checks the file against the firmware limits before uploading. It writes a device-safe
KDBX 4.0 copy, so your KeePassXC file is never changed by the upload.

### Take over entries you created on the device

Entries created on the device are stored in plaintext in `temp.csv` until they are imported.
Open **Entries → Take over from device** (or run `miixkey import-temp`). `temp.csv` is emptied after the import.

### Set the clock

The time is sent automatically when the device is plugged in in normal mode. The device receives
UTC; the time zone you set on the device decides what it shows. After a daylight saving change
the app reminds you to adjust the time zone on the device (+0100 ↔ +0200 in Central Europe).

### Back up

- **Database backups** are made automatically whenever the drive is mounted and the database has changed
  (page *Backups*, default: 50 versions per device).
- The **full backup** (page *Backup & migration*) encrypts the database, scripts, wallpaper,
  settings and card inventory with a passphrase into one file. The app reminds you every 30 days
  (configurable).

## 6. The pages in detail

### Device

**Overview** – Name and state of the connected device, setup progress and a health board with
traffic lights (time zone, database, full backup, keyboard, firmware). *Fix →* jumps to the page
that solves the issue. *Technical details* shows the USB, network and drive information.

![Overview](screenshots/overview.png)

**Setup** – The checklist described in [First setup](#4-first-setup).

**Self-test** – Checks all functions of the device and the computer: USB modes, drive, network,
FIDO, smart card reader, GnuPG, udev rule, services. It never sends a PIN. Run it once in normal mode
and once in USB mode for complete results. The diagnostic report is free of secrets (serial
numbers are masked) and can be attached to a bug report.

### Passwords

**Entries** – Open the database from the device or a KeePassXC file and view, edit, add or
delete entries. Counters show the firmware limits live (red = too long). The generator avoids characters that
the device may type wrongly with your keyboard layout, as well as easily confused ones (0/O, 1/l/I).
You can import from Bitwarden, Chrome, Firefox and generic CSV, and add TOTP secrets from a QR code image.

![Entries](screenshots/entries.png)

**Check database** – Checks any `.kdbx` file for device compatibility. It can also shorten titles
that are too long, upload the file and create a new, empty database directly on the device.

**KeePassXC sync** – Compares your KeePassXC file with the database on the device and merges them
with a preview of both directions.

**TOTP codes** – Current one-time codes from the device or KeePassXC database. A double-click copies
the code; the clipboard is cleared after 30 seconds.

**Emergency & duress** – Explains and manages the two special databases of the firmware:

- `emg.kdbx` – **emergency mode**: a trusted person enters the emergency PIN. The device waits a
  configurable time (default 48 hours) and then opens only this database.
- `drs.kdbx` – **duress mode**: entering the duress PIN **immediately and irreversibly deletes**
  all other databases and the smart card data and shows only this decoy database.
  *Create decoy database…* fills one with believable everyday accounts.

**Password check** – Finds weak, duplicate, old and too-long passwords. The optional breach check
uses Have I Been Pwned with k-anonymity: only the first 5 characters of the SHA-1 hash leave your computer.

**2FA recommendations** – Lists accounts in your database that support passkeys, security keys or
TOTP but do not use them yet (data from 2fa.directory).

### Security key

**Passkeys (FIDO2)** – Device info, remaining PIN attempts, list of passkeys (resident credentials),
delete a single passkey, change the PIN, set a PIN if none is set.

![Passkeys](screenshots/passkeys.png)

- The MiixKey has **five cards**. Each card has its own passkeys and PIN. Only the card selected on the
  device (*Smart Card → Select Card*) is shown.
- Classic security key registrations (U2F, non-discoverable) are not stored on the device and
  therefore never appear in any list.
- The PIN is sent once, only after you enter it, and never stored. With 3 or fewer remaining attempts
  the app sends no PIN at all, so the key cannot lock itself by accident.

**Card inventory** – Records what is on each of the five cards (passkeys, OpenPGP, PIV). It warns
about passkeys that exist on only one device.

**OpenPGP & PIV** – Shows keys, certificates and PIN counters of the smart card. Changing PINs,
editing the card and exporting public keys is done through GnuPG and yubico-piv-tool in a terminal,
so PINs never pass through the app.

**SSH** – Create a FIDO2 SSH key (`ed25519-sk`), adopt an existing one and install the public key
on servers. Alternatively use the OpenPGP authentication key through gpg-agent for selected hosts.

**Wallet (Jade)** – How to use the built-in Jade Bitcoin wallet with Blockstream Green or Electrum
(installed via Flatpak).

**Chameleon (NFC/RFID)** – Reads the eight slots of the built-in ChameleonUltra (read-only) and
installs or starts ChameleonUltraGUI. The NRF chip is reachable only after *NRF Mode → Chameleon* and
*Switch USB to NRF* on the device.

### Content

**Scripts** – Editor for the Ducky scripts in the device's `Ducky/` folder, with syntax highlighting,
a check, templates for Windows/macOS/Linux, import and export. The device always types scripts with
**US** key codes, whatever layout is set for passwords.

**Wallpaper** – Crop, rotate and zoom an image. The preview shows it in the device's 16-bit
colours (RGB565). The image is written as `wallpaper.bin` (480 × 640). The *Found-it template*
creates a wallpaper with your contact details and an optional QR code.

![Wallpaper](screenshots/wallpaper.png)

### System

**Linux integration**

- *Lock the screen when the MiixKey is unplugged* – with a delay. Switching modes does not lock.
- *Sign Git commits* – with the OpenPGP key on the card.
- *sudo and login with the MiixKey (pam_u2f)* – 1. register, 2. enable for sudo (optionally also
  require the FIDO PIN), 3. test in a terminal. Login and screen lock can be enabled as well. Your
  password **keeps working** as an alternative.

  > [!NOTE]
  > Unlocking by touch only works if the MiixKey is **already plugged in and unlocked when the
  > screen locks**. The check starts at that moment and does not notice a key plugged in later.
  > Then press **Enter once with an empty field** – a new check starts – and touch the MiixKey
  > (or simply use your password). After a login with the MiixKey alone, KDE Wallet / GNOME Keyring stays
  > locked, because no password was entered.

**Keyboard test** – The device types a test string into a field. The app compares the result and
remembers characters that arrive wrongly, so the password generator avoids them in future.

### Maintenance

**Backups** – Versioned copies of the device database, made only when the database has changed.
Restore with one click.

**Backup & migration** – Encrypted full backup and restore, a checklist for moving to a new
device and the printable **emergency sheet** (PDF).

**Firmware** – Looks for new main firmware (and NRF firmware) on MiixPro's GitHub at most once a
day, downloads it, verifies the SHA-256 checksum and copies it to the device. The update itself is
started on the device.

**Settings** – Auto-mount, automatic database backup, time sync, firmware check, autostart,
language, full backup reminder and **password memory**:

| Setting | Behaviour |
|---|---|
| never | ask for the master password every time |
| session *(default)* | keep it in memory only; forgotten after 15 minutes without use, on lock and on exit |
| system keyring | store it in KDE Wallet / GNOME Keyring, protected by your login |

FIDO PINs are never stored, whatever this setting says.

<a id="command-line-reference"></a>
## 7. Command line reference

`miixkey --help` and `miixkey <command> --help` show all options.

| Command | Purpose |
|---|---|
| `miixkey status` | connected devices, network, drive, database |
| `miixkey trust` | confirm the connected MiixKey as your own device |
| `miixkey timesync` | set the device clock now (UTC) |
| `miixkey header FILE` | show the format of a KDBX file without the password |
| `miixkey check [FILE]` | check device compatibility (default: the database on the device) |
| `miixkey repair-titles [FILE] [-y]` | shorten titles that are too long (with backup) |
| `miixkey repair-db [FILE]` | bring entries into device-safe form (e.g. after a crash on the device) |
| `miixkey import-temp [FILE]` | take over entries created on the device (`temp.csv`) |
| `miixkey convert FILE [-o NEW]` | convert any KDBX into the firmware profile |
| `miixkey create --on-device` | create a new database directly on the device |
| `miixkey deploy FILE [--replace] [--mode emergency\|duress]` | check, back up, upload and store the import password |
| `miixkey set-password [--reset-config]` | write only the import password into `MiixKeyConfig.txt` |
| `miixkey decoy FILE [--count N]` | create a decoy database for duress mode |
| `miixkey backup [--list]` | back up the device database / list backups |
| `miixkey firmware [check\|download\|copy] [--nrf]` | firmware updates from MiixPro's GitHub |
| `miixkey fido [info\|list\|change-pin]` | FIDO2 – never resets, never sends a PIN automatically |
| `miixkey card [--release-gpg]` | OpenPGP / PIV overview (read-only) |
| `miixkey totp [FILE]` | current TOTP codes |
| `miixkey script [list\|show\|check\|export] [NAME]` | Ducky scripts |
| `miixkey chameleon [--port /dev/ttyACM0]` | Chameleon slots (read-only) |
| `miixkey gui [--tray]` | start the interface (or only the tray icon) |

Commands that need a password read it interactively. For scripts use `--password-stdin` or the
environment variable `MIIXKEY_PASSWORD`.

## 8. Files and folders

| Path | Content |
|---|---|
| `~/.config/miixkey/settings.json` | settings (mode 0600) |
| `~/.config/miixkey/inventory.json` | card inventory |
| `~/.local/share/miixkey/backups/<serial>/` | versioned database backups |
| `~/.local/share/miixkey/full-backups/` | encrypted full backups |

On the device drive (USB mode):

| File | Meaning |
|---|---|
| `*.kdbx` | the main database (only one is allowed) |
| `emg.kdbx` / `drs.kdbx` | emergency / duress database |
| `MiixKeyConfig.txt` | device configuration; the first line temporarily holds the import password |
| `temp.csv` | entries created on the device (plaintext) |
| `Ducky/` | keyboard scripts |
| `wallpaper.bin` | display wallpaper |

The app never writes backups or temporary files to the device drive.

<a id="firmware-facts"></a>
## 9. Firmware facts

These facts were verified on real hardware (firmware 1.5.x).

**Database format (profile v2)**

- KDBX **4.0**, ChaCha20, **no compression**, inner stream ChaCha20, AES-KDF with 10 000 – 100 000 rounds.
  The older profile v1 (AES-256 / GZip / Salsa20) is recognised.
- At most 3000 entries, 1024 entries and 128 subgroups per group, 32 values per entry.
- File size at most 4 MiB, no attachments, only **one** database on the drive.
- Title and user name at most 95, URL and password at most 127 **UTF-8 bytes**.
- Master password 1 – 127 bytes, no leading or trailing spaces, no key file.
- KeePassXC often saves KDBX 4.1. The app uploads an in-memory 4.0 copy and leaves your file unchanged.
- The firmware parses the XML line by line: it must be indented, and every entry needs KeePassXC's
  full structure (icon, colours, times, all five standard fields, AutoType, history). Incomplete
  entries crash the device in the password list. The app normalises every database before saving;
  `miixkey repair-db` fixes affected files.

**Import password** – To import a new database the device needs its master password. The app
writes it to the first line of `MiixKeyConfig.txt` (after the prefix
`Kdbx文件密码(Kdbx file password):`). The firmware clears it after reading.

**Communication**

| Function | Channel |
|---|---|
| database, configuration, wallpaper, scripts | FAT drive in USB mode |
| clock | UDP `timestamp=<unix>` to `172.16.8.1:22` over USB NCM |
| passkeys | CTAP2 over HID (libfido2 / python-fido2) |
| OpenPGP / PIV | PC/SC smart card (pcsc-lite, OpenSC, GnuPG) |

USB IDs: `303a:837e` / `303a:0031`, vendor `MiixPro`, product `MiixKey`. In Chameleon mode the NRF52840
appears as ChameleonUltra `6868:8686` with a serial port.

**Other observations**

- The clock receives UTC; the device shows it in its own time zone (factory default +0800).
- Ducky scripts are always typed with US key codes. `STRINGLN` is broken in the firmware, so the
  app writes `STRING` + `ENTER` instead.
- Wallpaper: LVGL v9 binary, portrait 480 × 640, RGB565 little-endian with a 12-byte header.
- GnuPG's scdaemon holds the card reader exclusively; `miixkey card --release-gpg` releases it.

## 10. Troubleshooting

| Problem | Solution |
|---|---|
| The device shows “wrong password” after an upload | The first line of `MiixKeyConfig.txt` was damaged. Run `miixkey set-password --reset-config` (a backup is made). |
| The device shows “xml extract error” or crashes in the password list | The database is not in device-safe form. Run `miixkey repair-db` on it and upload again. |
| Changes on the drive are missing | The drive was not ejected before leaving USB mode. Always use *Eject* in the app. |
| The drive is not mounted | Check *Settings → auto-mount*. If you ejected it, unplug and replug the device. |
| Smart card / OpenPGP not found | Run the *Self-test*. Make sure `pcscd` is running; `miixkey card --release-gpg` frees the reader from GnuPG. |
| Wrong characters when the device types | Run the *Keyboard test* and set the matching layout on the device. Avoid the reported characters in passwords. |
| The clock is off by hours | Set the time zone on the device and enter the same value on *Overview*. |
| Passkeys missing from the list | Select the right card on the device (*Smart Card → Select Card*). U2F registrations are never listed. |
| Unlocking by touch does not work | The MiixKey must be plugged in and unlocked (normal mode, registered card) **before** the screen locks. If it was plugged in later, press Enter once with an empty field, then touch the MiixKey – or use your password. |
| No tray icon (GNOME) | Enable the *AppIndicator and KStatusNotifierItem Support* extension in the **Extensions** app, then restart MiixKey. |
| A terminal action does nothing | MiixKey looks for Konsole, Ptyxis, GNOME Terminal, GNOME Console, `xdg-terminal-exec` and xterm. Install one of them. |
| Time sync log | `journalctl -u miixkey-timesync` |

Still stuck? Open an [issue](https://github.com/norphois/miixkey-linux/issues) and attach the
diagnostic report from the *Self-test* page. It contains no secrets.
