"""Keyboard layout test: does the MiixKey type every character correctly on this computer?

The device types passwords as a USB keyboard using its own "Keyboard Layout"
setting. If that does not match the computer's layout, some characters arrive
wrong and logins fail "for no reason". A Ducky script types all printable ASCII
characters into a field of the app; the result is compared character by character.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from .i18n import _

SYMBOLS = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
SEP = "  "    # two spaces: a dead key consumes at most one of them instead of swallowing the next symbol
TEST_TEXT = SEP.join(["abcdefghijklmnopqrstuvwxyz", "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "0123456789", *SYMBOLS])
# Password-entry variant (≤ 127 bytes): y/z, digits and all symbols – letters a–x are identical on QWERTY/QWERTZ
PASSWORD_TEXT = SEP.join(["yz", "YZ", "0123456789", *SYMBOLS])
TEST_ENTRY_TITLE = "MiixKey-Keyboard-Test"
LEGACY_TEST_ENTRY_TITLES = ("MiixKey-Tastaturtest",)   # created by versions < 0.23
SCRIPT_NAME = "miixkey-keyboard-test.txt"
MARK_START, MARK_END = "<<", ">>"


def script_text() -> str:
    # Enter at the end tells the app the test is complete (STRINGLN is broken in the firmware)
    return (_("REM MiixKey keyboard test (miixkey-linux): types all ASCII characters into the test field of the app\nDELAY 1500\nSTRING {test_text}\nENTER\n").format(test_text=TEST_TEXT))


@dataclass
class Result:
    typed: str
    wrong: list[tuple[str, str]] = field(default_factory=list)   # (expected, typed) – typed may be ""
    missing_markers: bool = False
    kind: str = "script"            # "script" or "password" – the device may use different layouts for both

    @property
    def ok(self) -> bool:
        return not self.wrong and not self.missing_markers

    @property
    def bad_chars(self) -> str:
        return "".join(sorted({e for e, _x in self.wrong if e.strip()}))


def _align(expected: str, typed: str) -> list[tuple[str, str]]:
    """Global alignment of expected vs typed (Needleman-Wunsch); trailing extra typed chars are free.

    Returns (expected, typed) pairs for every mismatch; typed is "" if the character went missing
    (e.g. swallowed by a dead key on the target layout).
    """
    n, m = len(expected), len(typed)
    INF = 10 ** 9
    cost = [[INF] * (m + 1) for _x in range(n + 1)]
    back = [[None] * (m + 1) for _x in range(n + 1)]
    for j in range(m + 1):
        cost[0][j], back[0][j] = j, "L" if j else None
    for i in range(1, n + 1):
        cost[i][0], back[i][0] = i, "U"
        for j in range(1, m + 1):
            sub = cost[i - 1][j - 1] + (0 if expected[i - 1] == typed[j - 1] else 1)
            options = ((sub, "D"), (cost[i - 1][j] + 1, "U"), (cost[i][j - 1] + 1, "L"))
            cost[i][j], back[i][j] = min(options, key=lambda o: o[0])
    j = min(range(m + 1), key=lambda k: (cost[n][k], -k))   # free trailing characters in typed
    i, out = n, []
    while i > 0:
        move = back[i][j]
        if move == "D":
            if expected[i - 1] != typed[j - 1]:
                out.append((expected[i - 1], typed[j - 1]))
            i, j = i - 1, j - 1
        elif move == "U":
            out.append((expected[i - 1], ""))
            i -= 1
        else:
            j -= 1
    return list(reversed(out))


def compare(typed: str, expected: str = TEST_TEXT) -> Result:
    """Compare token by token (tokens separated by blanks); fall back to alignment if tokens got lost."""
    import re
    res = Result(typed)
    if expected == TEST_TEXT and "abcdefghij" not in typed and ("yz" in typed or "zy" in typed):
        expected = PASSWORD_TEXT                       # the user sent the test password, not the script
    if expected == PASSWORD_TEXT:
        res.kind = "password"
    start = typed.find(expected[:20]) if len(expected) > 20 else -1
    res.missing_markers = False
    body = typed[max(start, 0):].rstrip("\r\n")
    exp_tokens = re.split(r"\s+", expected.strip())
    got_tokens = re.split(r"\s+", body.strip()) if body.strip() else []
    if len(got_tokens) > len(exp_tokens):              # stray characters before the test (e.g. "N ")
        got_tokens = got_tokens[len(got_tokens) - len(exp_tokens):]
    if len(got_tokens) == len(exp_tokens):
        for e, g in zip(exp_tokens, got_tokens):
            if e == g:
                continue
            if len(e) == len(g):
                res.wrong += [(a, b) for a, b in zip(e, g) if a != b]
            else:                                      # single symbol typed as several chars or nothing
                res.wrong.append((e, g))
        return res
    res.wrong = _align("".join(exp_tokens), "".join(got_tokens))
    return res


# typical outputs of a few probe characters for (device layout, computer layout)
# Language-neutral layout codes (stored in the settings); layout_name() gives the display text.
LAYOUT_US, LAYOUT_DE, LAYOUT_MATCH, LAYOUT_UNKNOWN = "us", "de", "match", "unknown"

_PROBES = {
    (LAYOUT_US, "ch"): {"y": "z", '"': "à", "/": "-", "(": ")"},
    (LAYOUT_US, "de"): {"y": "z", '"': "Ä", "/": "-", "(": ")"},
    (LAYOUT_DE, "us"): {"y": "z", '"': "@", "/": "&", "(": "*"},
    (LAYOUT_DE, "ch"): {},       # letters/digits/" / ( match; other symbols may differ
    (LAYOUT_DE, "de"): {},
    (LAYOUT_US, "us"): {},
}

# values written by versions before 0.22 (German display texts)
LEGACY_LAYOUTS = {"Englisch (US)": LAYOUT_US, "Deutsch": LAYOUT_DE, "passt zum Rechner": LAYOUT_MATCH,
                  "unbekannt": LAYOUT_UNKNOWN}


def layout_code(value: str) -> str:
    return LEGACY_LAYOUTS.get(value, value or "")


def layout_name(code: str) -> str:
    from .i18n import _
    code = layout_code(code)
    return {LAYOUT_US: _("English (US)"), LAYOUT_DE: _("German"), LAYOUT_MATCH: _("matches this computer"),
            LAYOUT_UNKNOWN: _("unknown"), "": _("not tested yet")}.get(code, code)


def infer_device_layout(res: Result, host_layout: str) -> str:
    """Best guess of the MiixKey's keyboard layout setting from a test result (the device cannot be queried)."""
    host = (host_layout or "").split()[0].split(",")[0].lower()
    got = dict(res.wrong)
    probes = ("y", '"', "/", "(")
    for (device, h), expect in _PROBES.items():
        if h != host:
            continue
        if all(got.get(p, p) == expect.get(p, p) for p in probes):
            if not expect and res.ok:
                return LAYOUT_MATCH
            return device
    return LAYOUT_UNKNOWN


def diagnose(res: Result, host_layout: str = "") -> list[str]:
    """Human-readable hints derived from typical layout mismatches."""
    if res.ok:
        return [_("All characters arrive correctly – device and computer use matching keyboard layouts.")]
    hints = []
    swiss_hint = False
    pairs = dict(res.wrong)
    swiss = pairs.get('"') == "à" or pairs.get("'") == "ä" or pairs.get("$") == "ç"
    if pairs.get("y") == "z" and swiss:
        swiss_hint = True
        hints.append(_("The device types with an <b>English (US) layout</b>, this computer uses the <b>Swiss layout</b>. On the MiixKey choose <i>Settings → Keyboard Layout → German</i> – then letters (y/z) and digits match. The device offers no Swiss layout, so some special characters still arrive wrongly afterwards: please repeat the test, the app remembers the remaining problem characters."))
    elif pairs.get("y") == "z" and pairs.get("z") == "y":
        hints.append(_("y and z are swapped: the device types like a US/English keyboard, the computer uses QWERTZ (German/Swiss). On the device set Settings → Keyboard Layout to “German”."))
    if pairs.get("a") == "q" or pairs.get("q") == "a":
        hints.append(_("a/q swapped: computer or device uses AZERTY (French)."))
    if (host_layout.startswith("ch") or "swiss" in host_layout.lower()) and not swiss_hint:
        hints.append(_("This computer uses the Swiss layout. The device (firmware 1.5.x) offers no Swiss layout – with “German” letters and digits match, some special characters differ."))
    if res.wrong and infer_device_layout(res, host_layout) == LAYOUT_US:
        hints.append(_("The device types like a <b>US keyboard</b>. If another layout is already set on the MiixKey: restart the device (the setting may only apply afterwards) and repeat the test. A script test may use US key codes even if passwords are already typed correctly – then use the test via the password entry."))
    from html import escape
    hints.append(_("These characters arrive wrongly: <code>{escape_res_bad_chars_or_}</code> – the password generator will avoid them and the password check marks them.").format(escape_res_bad_chars_or_=escape(res.bad_chars) or _("(see list)")))
    return hints


def host_layout() -> str:
    """Current keyboard layout of this computer (best effort)."""
    try:
        r = subprocess.run(["localectl", "status"], capture_output=True, text=True, timeout=5)
        for line in r.stdout.splitlines():
            if "X11 Layout" in line:
                lay = line.split(":", 1)[1].strip()
                var = next((x.split(":", 1)[1].strip() for x in r.stdout.splitlines() if "X11 Variant" in x), "")
                return f"{lay} {var}".strip()
            if "VC Keymap" in line and "n/a" not in line:
                return line.split(":", 1)[1].strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return ""
