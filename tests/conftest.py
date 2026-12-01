import os

# Tests compare German texts: run with the German catalogue (also checks that it is complete).
os.environ["MIIXKEY_LANG"] = "de"

import pytest


@pytest.fixture(autouse=True)
def _allow_password_in_tmp(monkeypatch, request):
    """Tests write MiixKeyConfig.txt into temporary folders; the real device guard is tested separately."""
    from miixkey import config
    if "real_guard" not in request.keywords:
        monkeypatch.setattr(config, "REQUIRE_DEVICE", False)
