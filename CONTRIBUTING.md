# Contributing

Thanks for helping! Bug reports, translations, tests on other distributions and pull requests are
all welcome.

## Ground rules

The MiixKey holds data that cannot be recreated. Every change must respect these rules:

- **Never** implement or call a FIDO reset, `factory_reset` or `wipe_security` – not even in the
  Chameleon/rescue protocols.
- Never send a PIN automatically or retry it. Always show the remaining attempts and refuse to send a
  PIN with 3 or fewer left (`fido.MIN_RETRIES_FOR_USE`).
- Anything that writes to the device needs an explicit user action.
- Never write backups or temporary files to the device drive.
- Tests must never touch a real device or the user's real settings. GUI tests use the
  `_no_hardware_no_dialogs` fixture and temporary `XDG_*` directories.

## Development setup

```sh
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -e '.[gui,fido,smartcard,dev]'
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q
```

The tests run with `MIIXKEY_LANG=de` (see `tests/conftest.py`). German texts in assertions are
intended: they also check the translation catalogue.

Build and install the RPM with `./install.sh`. `packaging/build-rpm.sh` builds from `HEAD` and refuses
a dirty working tree, so commit first.

## Code layout

| Path | Content |
|---|---|
| `src/miixkey/` | core modules: `vault`, `deploy`, `config`, `storage`, `device`, `fido`, `card`, `sync`/`merge`, `ducky`, `wallpaper`, `cli`, … |
| `src/miixkey/gui/` | PySide6 interface, one module per page group |
| `src/miixkey/locale/` | translations (`.po`, parsed at runtime) |
| `packaging/` | RPM spec, udev rule, systemd unit, root helpers, build and i18n tools |
| `tests/` | pytest suite |
| `docs/` | manual and screenshots |

## Translations

- The source language is **English**. Every user-visible text goes through `from .i18n import _`.
- Add new texts to **all** files in `src/miixkey/locale/` (`de`, `fr`, `it`). `tests/test_i18n.py`
  checks completeness and placeholders.
- `packaging/i18n_pot.py` regenerates `miixkey.pot`; `packaging/i18n_leftovers.py` and
  `packaging/i18n_uicalls.py` find untranslated literals.
- Values stored in settings or compared in code must be language-neutral codes, never display text.
- The French and Italian translations would benefit from a review by native speakers.

## Style

- Python 3.11+. Keep f-strings valid on 3.11 (no nested quotes of the same type).
- Keep modules small and focused; put UI code in `gui/`, logic outside of it.
- Add a test for every bug fix.

## Pull requests

1. Fork and create a branch.
2. Make your change, add tests, run the full test suite.
3. For a release, bump the version in `pyproject.toml`, `src/miixkey/__init__.py` and
   `packaging/miixkey.spec` (`Version:` and a `%changelog` entry), and update `CHANGELOG.md`.
4. Open the pull request and describe what you tested – especially if you tested on real hardware.

## Screenshots

`packaging/make-screenshots.py` regenerates the images in `docs/screenshots/` without a device and
without your real settings:

```sh
QT_QPA_PLATFORM=offscreen .venv/bin/python packaging/make-screenshots.py
```

## License

By contributing you agree that your contribution is licensed under the [MIT License](LICENSE).
