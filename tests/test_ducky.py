import pytest

from miixkey import ducky

GOOD = """REM Notepad öffnen
GUI r
DELAY 1000
STRING notepad
ENTER
DEFAULT_DELAY 10
CTRL ALT DELETE
STRINGLN Hello World!
RANDOM_CHAR
"""


def test_lint_accepts_documented_example():
    assert [i for i in ducky.lint(GOOD) if i.level == ducky.ERROR] == []


def test_lint_finds_problems():
    issues = ducky.lint("GUI X R\nDELAY abc\nSTRING Grüsse\nFOO BAR\nSTRING a^b\nDEFAULT_DELAY 999999")
    msgs = {(i.line, i.level) for i in issues}
    assert (2, ducky.ERROR) in msgs          # DELAY without number
    assert (3, ducky.WARNING) in msgs         # umlaut skipped by firmware
    assert (4, ducky.ERROR) in msgs          # unknown command
    assert (5, ducky.WARNING) in msgs         # dead key
    assert (6, ducky.ERROR) in msgs          # > 1 h
    assert not any(i.line == 1 for i in issues)  # GUI X R are all keys


@pytest.mark.parametrize("bad", ["", "a/b.txt", "x:y.txt", "CON.txt", "name."])
def test_invalid_names(bad):
    with pytest.raises(ducky.ScriptError):
        ducky.validate_name(bad)


def test_name_gets_extension():
    assert ducky.validate_name("login") == "login.txt"
    assert ducky.validate_name("a.dd") == "a.dd"


def test_write_list_read_export_delete(tmp_path):
    d = tmp_path / "Ducky"
    p = ducky.write_script(d, "hello", "STRING hi\r\nENTER\r\n")
    assert p.read_bytes() == b"STRING hi\nENTER\n"
    with pytest.raises(ducky.ScriptError):
        ducky.write_script(d, "hello", "x")
    ducky.write_script(d, "hello", "STRING neu", overwrite=True)
    (d / "notes.md").write_text("ignored")
    assert [s.name for s in ducky.list_scripts(d)] == ["hello.txt"]
    assert ducky.read_script(p) == "STRING neu"
    out = ducky.export_scripts([p], tmp_path / "export")
    assert out[0].read_text() == "STRING neu"
    ducky.delete_script(p)
    assert ducky.list_scripts(d) == []


def test_too_large(tmp_path):
    with pytest.raises(ducky.ScriptError):
        ducky.write_script(tmp_path, "big", "x" * (ducky.MAX_SCRIPT_BYTES + 1))


def test_credential_hint():
    assert ducky.credential_hint("STRING mypassword123")
    assert not ducky.credential_hint("STRING hello")


def test_templates_are_valid_ascii_scripts(tmp_path):
    from miixkey import ducky_templates as dt
    tpls = dt.TEMPLATES + [dt.ssh_key_template("sk-ssh-ed25519@openssh.com AAAATEST me", "me"),
                           dt.ssh_authorize_template("sk-ssh-ed25519@openssh.com AAAATEST me", "me")]
    names = set()
    for t in tpls:
        assert t.body.isascii(), t.key                       # firmware skips non-ASCII
        errors = [i for i in ducky.lint(t.body) if i.level == ducky.ERROR]
        assert errors == [], (t.key, errors)
        assert ducky.validate_name(t.filename) == t.filename and t.filename not in names
        names.add(t.filename)
        ducky.write_script(tmp_path, t.filename, t.body)
    assert {t.system for t in dt.TEMPLATES} == {dt.WIN, dt.MAC, dt.LINUX, dt.ALL}


def test_write_script_verifies(tmp_path):
    p = ducky.write_script(tmp_path, "x.txt", "STRING hi\n")
    assert p.read_bytes() == b"STRING hi\n"


def test_stringln_replaced_on_write(tmp_path):
    p = ducky.write_script(tmp_path, "x", "REM | STRINGLN orig\nSTRINGLN hallo welt\n  STRINGLN\nSTRING a\n")
    assert p.read_text() == "REM | STRINGLN orig\nSTRING hallo welt\nENTER\n  ENTER\nSTRING a\n"
    assert any(i.level == ducky.INFO for i in ducky.lint("STRINGLN x"))


def test_templates_and_conversion_avoid_stringln():
    from miixkey import ducky_templates as dt, layoutconv as lc
    assert not any("STRINGLN" in t.body for t in dt.TEMPLATES)
    body = lc.convert("STRINGLN yz @\n", "us", "ch").body
    assert "STRINGLN" not in body and body.rstrip().endswith("ENTER")
