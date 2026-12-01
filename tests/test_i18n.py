"""Translations: catalogue complete and consistent, language detection, English mode works."""
import ast
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from miixkey import i18n, limits

SRC = Path(__file__).resolve().parent.parent / "src" / "miixkey"
PH = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)?(?:![rsa])?(?::[^{}]*)?\}")


def msgids() -> dict[str, str]:
    """English source texts used with _("…") in the code -> first location."""
    out = {}
    for p in sorted(SRC.rglob("*.py")):
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "_" and n.args \
                    and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
                out.setdefault(n.args[0].value, f"{p.relative_to(SRC)}:{n.lineno}")
    return out


def placeholders(s: str) -> set:
    return set(PH.findall(s.replace("{{", "").replace("}}", "")))


@pytest.mark.parametrize("lang", [lang for lang in i18n.SUPPORTED if lang != "en"
                                  and (i18n.LOCALE_DIR / f"{lang}.po").exists()])
def test_catalogue_complete_and_consistent(lang):
    cat = i18n.load(lang)
    ids = msgids()
    ids.update({v: "limits.MODE_DATABASES" for v in limits.MODE_DATABASES.values()})
    missing = [f"{loc}: {mid!r}" for mid, loc in ids.items() if mid not in cat]
    assert not missing, f"{len(missing)} texts without {lang} translation:\n" + "\n".join(missing[:20])
    wrong = [f"{mid!r}: {placeholders(mid)} vs {placeholders(tr)}" for mid, tr in cat.items()
             if placeholders(mid) != placeholders(tr)]
    assert not wrong, "placeholders differ:\n" + "\n".join(wrong[:20])


def test_po_has_no_conflicting_duplicates():
    text = (i18n.LOCALE_DIR / "de.po").read_text(encoding="utf-8")
    seen = {}
    for mid, mstr in re.findall(r'^msgid (".*")\nmsgstr (".*")$', text, re.M):
        assert seen.setdefault(mid, mstr) == mstr, f"{mid} translated twice differently"


def test_parse_po_handles_escapes_and_fuzzy():
    cat = i18n.parse_po('msgid ""\nmsgstr "header"\n\nmsgid "a \\"b\\"\\n"\nmsgstr "x\\ty"\n\n'
                        '#, fuzzy\nmsgid "f"\nmsgstr "nope"\n\nmsgid "multi"\nmsgstr ""\n"line1 "\n"line2"\n')
    assert cat == {'a "b"\n': "x\ty", "multi": "line1 line2"}


@pytest.mark.parametrize("env,expected", [
    ({"LANGUAGE": "fr_CH:de", "LANG": "de_CH.UTF-8"}, "fr"),
    ({"LANG": "de_CH.UTF-8"}, "de"),
    ({"LC_ALL": "it_IT.UTF-8", "LANG": "de_DE.UTF-8"}, "it"),
    ({"LANG": "C.UTF-8"}, "en"),
    ({"LANG": "es_ES.UTF-8"}, "en"),
    ({"LANG": "de_DE.UTF-8", "MIIXKEY_LANG": "en"}, "en"),
])
def test_detect(monkeypatch, tmp_path, env, expected):
    for var in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG", "MIIXKEY_LANG"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert i18n.detect() == expected


def test_setting_overrides_system(monkeypatch, tmp_path):
    (tmp_path / "miixkey").mkdir()
    (tmp_path / "miixkey" / "settings.json").write_text('{"language": "it"}')
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("MIIXKEY_LANG", raising=False)
    monkeypatch.setenv("LANG", "de_CH.UTF-8")
    assert i18n.detect() == "it"


def run_cli(lang: str, *args: str) -> str:
    env = dict(os.environ, MIIXKEY_LANG=lang, PYTHONPATH=str(SRC.parent))
    r = subprocess.run([sys.executable, "-m", "miixkey.cli", *args], capture_output=True, text=True, env=env,
                       timeout=60)
    return r.stdout + r.stderr


def test_cli_speaks_english_and_german():
    en, de = run_cli("en", "--help"), run_cli("de", "--help")
    assert "Show connected devices and drive" in en and "Angeschlossene Geräte" not in en
    assert "Angeschlossene Geräte und Laufwerk anzeigen" in de


def test_modules_import_in_every_language():
    """Module-level texts are translated at import – every catalogue must import cleanly."""
    code = ("import miixkey.cli, miixkey.health, miixkey.ducky_templates, miixkey.sync, miixkey.diagnostics, "
            "miixkey.emergency; from miixkey import ducky_templates as d; "
            "assert all(t.body.isascii() for t in d.TEMPLATES)")
    for lang in i18n.SUPPORTED:
        env = dict(os.environ, MIIXKEY_LANG=lang, PYTHONPATH=str(SRC.parent))
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=60)
        assert r.returncode == 0, (lang, r.stderr[-500:])
