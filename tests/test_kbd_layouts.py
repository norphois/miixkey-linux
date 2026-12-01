"""Keyboard test against a simulated US-layout device on a Swiss-German computer (real observed case)."""
from miixkey import kbdtest

# what a Swiss (de_CH) host makes of the keys a US-layout device presses
US_ON_CH = {"y": "z", "z": "y", "Y": "Z", "Z": "Y", "!": "+", '"': "à", "#": "*", "$": "ç", "&": "/", "'": "ä",
            "(": ")", ")": "=", "*": "(", ",": ",", "-": "'", "/": "-", ":": "é", ";": "ö", "<": ";", ">": ":",
            "?": "_", "@": '"', "[": "ü", "\\": "$", "^": "&", "_": "?", "`": "§", "{": "è", "|": "£",
            "}": "!", "~": "°"}
DEAD = {"+": "`", "=": "^", "]": "¨"}     # dead keys on de_CH: wait for the next key


def simulate(text: str) -> str:
    out, pending = [], None
    for ch in text:
        if pending is not None:
            out.append(pending if ch == " " else ch)     # dead + space → accent; dead + char → (simplified) char
            pending = None
            continue
        if ch in DEAD:
            pending = DEAD[ch]
            continue
        out.append(US_ON_CH.get(ch, ch))
    return "".join(out)


def test_us_device_on_swiss_host_is_fully_mapped():
    typed = "N " + simulate(kbdtest.TEST_TEXT)            # stray char before the test, like in the real run
    res = kbdtest.compare(typed)
    got = dict(res.wrong)
    assert got["y"] == "z" and got['"'] == "à" and got["$"] == "ç"
    assert got["+"] == "`" and got["="] == "^" and got["]"] == "¨"      # dead keys identified, not lost
    assert "%" not in got and "a" not in got
    assert set(res.bad_chars) == set(US_ON_CH) - {","} | set(DEAD)
    hint = kbdtest.diagnose(res, "ch")[0]
    assert "Schweizer" in hint and "German" in hint


def test_perfect_match():
    assert kbdtest.compare(kbdtest.TEST_TEXT + "\n").ok


def test_result_kind_password_vs_script():
    from miixkey import kbdtest
    assert kbdtest.compare(kbdtest.PASSWORD_TEXT).kind == "password"
    assert kbdtest.compare(kbdtest.TEST_TEXT).kind == "script"


def test_health_shows_both_layouts():
    from miixkey import health
    from miixkey.settings import Settings
    st = Settings()
    st.keyboard_tested = True
    st.keyboard_password_layout = "de"
    st.keyboard_script_layout = "us"
    st.keyboard_test_layout = health.host_layout() or ""
    from miixkey.gui import monitor as m
    lights = health.lights(m.Snapshot(), st)
    kb = [l for l in lights if l.key == "keyboard"][0]
    assert "Passwörter: Deutsch" in kb.text and "Skripte: Englisch (US)" in kb.text
