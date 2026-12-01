import pytest

from miixkey import ducky, ducky_templates, layoutconv as lc

try:
    lc.keymap("us")
except lc.LayoutError:          # pragma: no cover – libxkbcommon missing
    pytest.skip("libxkbcommon fehlt", allow_module_level=True)


def typed(body: str, source: str, host: str) -> str:
    """Simulate the device typing `body` (US key positions) on a computer with layout `host`."""
    src, dst = lc.keymap(source), lc.keymap(host)
    by_char = {}
    for (ev, lvl), (ch, _n) in src.items():
        if lvl in ("", "S") and ch and not (source == "us" and ev == lc.EV_ISO_102ND):
            by_char.setdefault(ch, (ev, lvl))
    names = {v: k for k, v in lc.DUCKY_KEY.items()}
    out, dead = [], None

    def press(ev, lvl):
        nonlocal dead
        ch, name = dst.get((ev, lvl), ("", ""))
        if name in lc.DEAD_SPACE:
            dead = lc.DEAD_SPACE[name]
            return
        if dead:
            out.append(dead if ch == " " else dead + ch)
            dead = None
            return
        out.append(ch)

    for line in body.splitlines():
        cmd, _, arg = line.strip().partition(" ")
        if cmd in ("STRING", "STRINGLN"):
            for c in arg:
                press(*by_char[c])
            if cmd == "STRINGLN":
                out.append("\n")
        elif cmd == "SPACE":
            press(57, "")
        elif cmd == "ENTER":
            out.append("\n")
        elif cmd == "RALT":
            toks = arg.split()
            lvl = "AS" if toks[0] == "SHIFT" else "A"
            key = toks[-1]
            us = names.get(key, key.lower())
            ev = by_char[us][0]
            press(ev, lvl)
    return "".join(out)


TEXT = 'Hallo yz Zürich @home 1^2 a~b | [x] {y} ö "$HOME" #ok'


@pytest.mark.parametrize("host", ["ch", "de", "fr", "gb", "us"])
def test_converted_script_arrives_correctly(host):
    first = lc.convert(f"STRINGLN {TEXT}\n", "us", host)
    text = "".join(c for c in TEXT if c not in first.unreachable)
    conv = lc.convert(f"STRINGLN {text}\n", "us", host)
    assert conv.unreachable == []
    assert typed(conv.body, "us", host) == text + "\n", host
    for line in conv.body.splitlines():
        assert line.isascii()
    errors = [i for i in ducky.lint(conv.text) if i.level == ducky.ERROR]
    assert not errors, errors


def test_ch_specifics():
    p = lc.plan("us", "ch")
    assert p.actions["y"].text == "z" and p.actions["ö"].text == ";"
    assert p.actions["@"].combo == "RALT 2" and p.actions["|"].combo == "RALT 7"
    assert p.actions["^"].text == "= "
    assert lc.convert("CTRL z\n", "us", "ch").body == "CTRL y\n"


def test_roundtrip_and_native_unchanged():
    s = "REM x\nSTRING yz@\nSTRINGLN ok\n"
    c = lc.convert(s, "us", "ch")
    assert lc.is_converted(c.text) and lc.original(c.text) == s
    assert lc.convert(s, "us", "us").changed == 0


def test_templates_convert_without_errors():
    for t in ducky_templates.TEMPLATES:
        c = lc.convert(t.body, "us", "ch")
        assert not [i for i in ducky.lint(c.text) if i.level == ducky.ERROR], t.key


@pytest.mark.parametrize("host", ["ch", "de", "fr"])
def test_multiline_with_dead_key_at_line_end(host):
    """Regression: a line ending in a dead key (e.g. ` on ch) lost its line break."""
    lines = ["yz YZ 0123456789", "@ # | [ ] { } ~ ^ `", "a ^", "x `"]
    script = "REM t\n" + "".join(f"STRINGLN {l}\n" for l in lines)
    first = lc.convert(script, "us", host)
    clean = ["".join(c for c in l if c not in first.unreachable) for l in lines]
    conv = lc.convert("REM t\n" + "".join(f"STRINGLN {l}\n" for l in clean), "us", host)
    assert typed(conv.body, "us", host) == "".join(l + "\n" for l in clean)


def test_users_layout_test_script_ch():
    src = ("REM Layout-Test\nSTRINGLN yz YZ 0123456789\nSTRINGLN @ # | [ ] { } ~ ^ `\n"
           "STRINGLN ä ö ü é è à $ \" ' ( ) / = ? ! + * % & ; : - _ < >\n")
    conv = lc.convert(src, "us", "ch")
    assert conv.unreachable == []
    want = "".join(l.partition(" ")[2] + "\n" for l in src.splitlines()[1:])
    assert typed(conv.body, "us", "ch") == want
