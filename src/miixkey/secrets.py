"""Remember KDBX master passwords, if the user wants that.

Modes:
* ``never``   – always ask
* ``session`` – keep in process memory only; forgotten after ``idle`` seconds
                without use, on lock and on exit
* ``wallet``  – store in the desktop's Secret Service (KWallet / GNOME Keyring),
                protected by the user's login; falls back to ``session`` if the
                service or python3-secretstorage is unavailable

Keys are database file *names* so the device copy and the KeePassXC copy of the
same database share one entry.
"""

from __future__ import annotations

import time
from pathlib import Path

APP = "miixkey-linux"
MODES = ("never", "session", "wallet")


def key_for(path: Path | str) -> str:
    return Path(path).name


class PasswordStore:
    def __init__(self, mode: str = "session", idle: int = 900):
        self.mode = mode if mode in MODES else "session"
        self.idle = idle
        self._mem: dict[str, tuple[str, float]] = {}

    # ------------------------------------------------------------- memory
    def _mem_get(self, key: str) -> str | None:
        item = self._mem.get(key)
        if not item:
            return None
        pw, last = item
        if time.monotonic() - last > self.idle:
            self._mem.pop(key, None)
            return None
        self._mem[key] = (pw, time.monotonic())
        return pw

    # ------------------------------------------------------------- wallet
    @staticmethod
    def _collection():
        import secretstorage
        conn = secretstorage.dbus_init()
        col = secretstorage.get_default_collection(conn)
        if col.is_locked():
            col.unlock()
        return col

    @staticmethod
    def wallet_available() -> bool:
        try:
            import secretstorage
            secretstorage.check_service_availability(secretstorage.dbus_init())
            return True
        except Exception:
            return False

    def _wallet_get(self, key: str) -> str | None:
        try:
            items = list(self._collection().search_items({"application": APP, "database": key}))
            return items[0].get_secret().decode("utf-8") if items else None
        except Exception:
            return None

    def _wallet_put(self, key: str, pw: str) -> bool:
        try:
            self._collection().create_item(f"MiixKey: {key}", {"application": APP, "database": key},
                                           pw.encode("utf-8"), replace=True)
            return True
        except Exception:
            return False

    def _wallet_delete(self, key: str | None = None) -> None:
        try:
            attrs = {"application": APP} if key is None else {"application": APP, "database": key}
            for item in self._collection().search_items(attrs):
                item.delete()
        except Exception:
            pass

    # ------------------------------------------------------------- public
    def get(self, path: Path | str) -> str | None:
        if self.mode == "never":
            return None
        key = key_for(path)
        pw = self._mem_get(key)
        if pw is None and self.mode == "wallet":
            pw = self._wallet_get(key)
            if pw is not None:
                self._mem[key] = (pw, time.monotonic())
        return pw

    def put(self, path: Path | str, pw: str) -> None:
        if self.mode == "never" or not pw:
            return
        key = key_for(path)
        self._mem[key] = (pw, time.monotonic())
        if self.mode == "wallet":
            self._wallet_put(key, pw)

    def purge_expired(self) -> int:
        """Drop every in-memory password idle for longer than `idle` (called periodically by the GUI)."""
        now = time.monotonic()
        stale = [k for k, (_pw, last) in self._mem.items() if now - last > self.idle]
        for k in stale:
            self._mem.pop(k, None)
        return len(stale)

    def forget(self, path: Path | str) -> None:
        """Drop a password that turned out to be wrong (memory and wallet)."""
        key = key_for(path)
        self._mem.pop(key, None)
        if self.mode == "wallet":
            self._wallet_delete(key)

    def lock(self) -> None:
        """Forget everything held in memory (wallet entries stay)."""
        self._mem.clear()

    def purge_wallet(self) -> None:
        self._wallet_delete(None)

    def set_mode(self, mode: str) -> None:
        if mode != "wallet" and self.mode == "wallet":
            self.purge_wallet()
        if mode == "never":
            self._mem.clear()
        self.mode = mode
