# Security policy

miixkey-linux handles password databases, master passwords and FIDO/smart card PINs. Security
reports are taken seriously.

## Supported versions

Only the latest release receives fixes.

## Reporting a vulnerability

**Please do not open a public issue for security problems.**

Report them privately through GitHub:
[Security → Report a vulnerability](https://github.com/norphois/miixkey-linux/security/advisories/new).

Please include:

- the affected version (`miixkey --version`) and distribution;
- what an attacker can do and under which conditions;
- steps to reproduce, ideally with a test database – **never send real passwords, PINs or databases**.

You will get an answer within 14 days. Once a fix is released, the advisory is published and you are
credited unless you prefer otherwise.

## Scope

In scope:

- leaking master passwords, PINs or database contents (files, logs, clipboard, diagnostic report);
- sending a PIN without the user's input, or more often than intended;
- writing the import password to an unconfirmed or wrong device;
- anything that can destroy data on the device without an explicit user action;
- the root helpers in `packaging/` (`miixkey-pam-helper`, `miixkey-ccid-register`) and the udev rule.

Out of scope: weaknesses of the MiixKey firmware or hardware itself. Please report those to the manufacturer.

## Design principles

- No FIDO reset, factory reset or wipe is implemented.
- PINs are never stored, never retried and never sent with 3 or fewer remaining attempts.
- Master passwords are kept only if the user chooses so (memory or the desktop's Secret Service).
- The diagnostic report masks serial numbers and contains no secrets.
- Tests never access a real device or the user's real settings.
