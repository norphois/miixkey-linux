# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/). The detailed history of earlier versions is in the
`%changelog` section of [packaging/miixkey.spec](packaging/miixkey.spec) (German).

## [0.24.2] – 2026-11-27

First public release on GitHub.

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

[0.24.2]: https://github.com/norphois/miixkey-linux/releases/tag/v0.24.2
[0.24.1]: https://github.com/norphois/miixkey-linux/blob/main/packaging/miixkey.spec
[0.24.0]: https://github.com/norphois/miixkey-linux/blob/main/packaging/miixkey.spec
