"""Inventory of the 5 cards of each MiixKey (FIDO, OpenPGP, PIV) – no secrets stored.

The active card cannot be queried directly; it is recognised by its OpenPGP
serial once the user has assigned it a card number. Passkey lists (website +
user name) are only included if the user unlocked the list with the FIDO PIN.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .settings import config_dir

CARDS = 5


@dataclass
class CardRecord:
    device_serial: str
    number: int                       # 1..5 as chosen on the device
    label: str = ""
    openpgp_serial: str = ""
    openpgp_keys: list[str] = field(default_factory=list)   # e.g. "Signieren: EdDSA Ed25519 (ABCD…)"
    piv_certs: list[str] = field(default_factory=list)
    fido_pin_set: bool | None = None
    fido_pin_retries: int | None = None
    passkeys: list[str] | None = None  # "rp_id (user)"; None = not read (needs PIN)
    passkey_count: int | None = None
    updated: float = 0.0

    @property
    def key(self) -> str:
        return f"{self.device_serial}:{self.number}"


def path() -> Path:
    return config_dir() / "inventory.json"


def load() -> dict[str, CardRecord]:
    try:
        raw = json.loads(path().read_text(encoding="utf-8"))
        return {k: CardRecord(**v) for k, v in raw.items()}
    except (OSError, ValueError, TypeError):
        return {}


def save(records: dict[str, CardRecord]) -> None:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({k: asdict(v) for k, v in records.items()}, indent=2, ensure_ascii=False),
                   encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)


def identify(records: dict[str, CardRecord], device_serial: str, openpgp_serial: str) -> CardRecord | None:
    """Find the card record of the currently active card by its OpenPGP serial."""
    for r in records.values():
        if r.device_serial == device_serial and r.openpgp_serial and r.openpgp_serial == openpgp_serial:
            return r
    return None


def capture(device_serial: str, number: int, label: str = "", fido_pin: str | None = None,
            records: dict[str, CardRecord] | None = None) -> CardRecord:
    """Read the active card and store it as card `number` of `device_serial`."""
    from . import card, fido
    records = load() if records is None else records
    rec = records.get(f"{device_serial}:{number}") or CardRecord(device_serial, number)
    if label:
        rec.label = label
    try:
        ov = card.read_overview(release_gpg=True)
        if ov.openpgp:
            rec.openpgp_serial = ov.openpgp.serial
            rec.openpgp_keys = [f"{k.role}: {k.algorithm} ({k.fingerprint[-16:]})"
                                for k in ov.openpgp.keys if k.fingerprint]
        if ov.piv:
            rec.piv_certs = [f"{c.slot} {c.purpose}: {c.subject}" for c in ov.piv.certs if c.present]
    except Exception:
        pass
    # the same OpenPGP serial must not stay assigned to another card number
    for other in records.values():
        if other is not rec and other.device_serial == device_serial and other.openpgp_serial == rec.openpgp_serial:
            other.openpgp_serial = ""
    info = fido.info()
    rec.fido_pin_set, rec.fido_pin_retries = info.pin_set, info.pin_retries
    if fido_pin:
        inv = fido.list_passkeys(fido_pin)
        rec.passkey_count = inv.existing
        rec.passkeys = sorted(f"{p.rp_id} ({p.user_name or p.user_display_name or '–'})" for p in inv.passkeys)
    rec.updated = time.time()
    records[rec.key] = rec
    save(records)
    return rec


def single_device_passkeys(records: dict[str, CardRecord]) -> list[tuple[str, str]]:
    """Passkey accounts that exist on exactly one device (→ register a second key there).

    Returns (account, device_serial) pairs. Only cards whose passkey list was read count.
    """
    where: dict[str, set[str]] = {}
    for r in records.values():
        for pk in r.passkeys or []:
            where.setdefault(pk, set()).add(r.device_serial)
    return sorted((pk, next(iter(devs))) for pk, devs in where.items() if len(devs) == 1)
