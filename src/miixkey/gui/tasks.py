"""Run blocking work (KDF, network, file copies) off the UI thread."""

from __future__ import annotations

import os
import traceback
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from ..i18n import _


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(int, int)


class _Job(QRunnable):
    def __init__(self, fn: Callable[..., Any], signals: _Signals, with_progress: bool):
        super().__init__()
        self.fn, self.signals, self.with_progress = fn, signals, with_progress

    def run(self) -> None:
        try:
            if self.with_progress:
                result = self.fn(lambda a, b: self.signals.progress.emit(int(a), int(b)))
            else:
                result = self.fn()
        except Exception as exc:  # reported to the UI
            name = type(exc).__name__
            if name == "CredentialsError":
                msg = _("Wrong password")
            else:
                msg = str(exc) or name
                if os.environ.get("MIIXKEY_DEBUG"):
                    traceback.print_exc()
            self._emit(self.signals.failed, msg)
        else:
            self._emit(self.signals.done, result)

    @staticmethod
    def _emit(signal, value) -> None:
        try:
            signal.emit(value)
        except RuntimeError:
            pass  # receiver already gone (e.g. application is quitting)


_alive: set[_Signals] = set()


def run(fn: Callable[..., Any], on_done: Callable[[Any], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        on_progress: Callable[[int, int], None] | None = None) -> None:
    """Run fn in the global thread pool; callbacks run on the UI thread."""
    sig = _Signals()
    _alive.add(sig)

    def finish(cb, value):
        _alive.discard(sig)
        if cb:
            cb(value)

    sig.done.connect(lambda r: finish(on_done, r))
    sig.failed.connect(lambda m: finish(on_error, m))
    if on_progress:
        sig.progress.connect(on_progress)
    QThreadPool.globalInstance().start(_Job(fn, sig, on_progress is not None))
