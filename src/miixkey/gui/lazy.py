"""Import heavy modules (pykeepass, lxml, cryptography …) only when they are first used.

The tray app mostly waits for the device; KeePass and crypto libraries are needed
only once a database is opened. This keeps the idle footprint small.
"""

from __future__ import annotations

import ctypes
import importlib


class LazyModule:
    def __init__(self, name: str):
        self._name = name
        self._mod = None

    def _load(self):
        if self._mod is None:
            self._mod = importlib.import_module(self._name)
        return self._mod

    def __getattr__(self, attr):
        return getattr(self._load(), attr)


def lazy(name: str) -> LazyModule:
    return LazyModule(name)


def release_memory() -> None:
    """Return freed heap memory to the system (glibc keeps it otherwise)."""
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass
