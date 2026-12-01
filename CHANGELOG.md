# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/). The detailed history of earlier versions is in the
`%changelog` section of [packaging/miixkey.spec](packaging/miixkey.spec) (German).

## [0.25.0] – 2026-11-28

First public release on GitHub.

### Added
- GNOME support: without a tray the window opens at start, closing it quits the app and messages
  are shown as desktop notifications. The RPM recommends the AppIndicator extension on GNOME.
- Terminal actions also work with Ptyxis, GNOME Console and `xdg-terminal-exec`; the terminal
  stays open after the command so its output can be read.
- The RPM recommends the matching SSH password prompt for the desktop
  (`ksshaskpass` on KDE, `openssh-askpass` on GNOME).

### Security
- A device you declined as “not my MiixKey” could later be trusted silently, because the automatic
  backup created a folder for its serial and the old migration rule trusted every known serial.
  The migration now runs only once for settings from versions without a trust list, and automatic
  backups are made only for confirmed devices.
- The encrypted full backup file is created with owner-only permissions from the start.

### Changed
- Linux integration: note that unlocking by touch needs the MiixKey plugged in before the screen locks,
  and that the wallet/keyring stays locked after a login with the MiixKey alone.
- Desktop-neutral wording: “system keyring” instead of “KDE wallet”, “login screen” instead of “SDDM”.

## [0.24.2] – 2026-11-27

### Fixed
- Setup: the app crashed when a step was ticked by hand (the checkbox was deleted inside its own
  signal). The tick was saved but the app closed.

### Added
- English README, user manual, contributing guide, security policy, GitHub issue templates and CI.

## [0.24.1] – 2026-11-27

### Added
- Passkeys: “Set PIN…” when no FIDO PIN is set (e.g. after a reset).

## [0.24.0] – 2026-11-27

### Added
- Duress mode: generate a believable decoy database with one click (GUI and `miixkey decoy`).

## [0.1.0 – 0.23.3] – 2026-11-25 to 2026-11-27

Initial development. Summary of what these versions brought:

- Device and drive detection, auto-mount, automatic time sync on plug-in.
- KDBX check, title repair, conversion to firmware profile v2, new database on the device, upload
  with backup; KDBX 4.1 → 4.0 device copy; entry normalisation against device crashes.
- Qt/KDE interface with tray icon, setup checklist, self-test, health board.
- KeePassXC two-way sync and merge; entry editor, importers (Bitwarden, Chrome, Firefox, CSV),
  password check with optional HIBP, 2FA recommendations, TOTP.
- FIDO2 passkeys (list, delete one, change PIN – no reset), OpenPGP/PIV overview, SSH keys.
- Ducky script editor, wallpaper editor, keyboard layout test.
- Linux integration: lock on unplug, Git signing, sudo/login with pam_u2f.
- Versioned backups, encrypted full backup and migration, emergency sheet, firmware updates.
- Translations: English, German, French, Italian.

[0.25.0]: https://github.com/norphois/miixkey-linux/releases/tag/v0.25.0
[0.24.2]: https://github.com/norphois/miixkey-linux/blob/main/packaging/miixkey.spec
[0.24.1]: https://github.com/norphois/miixkey-linux/blob/main/packaging/miixkey.spec
[0.24.0]: https://github.com/norphois/miixkey-linux/blob/main/packaging/miixkey.spec
