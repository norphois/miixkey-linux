"""Rewrite Ducky scripts so they arrive correctly on the computer's keyboard layout.

The MiixKey types scripts as *key positions* of its own script layout (in practice
always US). The computer turns those keys into characters with *its* layout, so on
e.g. Swiss German "y" arrives as "z" and ";" as "ö". This module computes, from the
system's XKB data (libxkbcommon, works for every layout), which key the device has
to press for each wanted character:

1. a character the device can type directly in STRING           (cost 0)
2. a dead key followed by a space, e.g. "^" on ch/de             (cost 1)
3. an AltGr combination on its own line, e.g. "RALT 2" for "@"   (cost 2/3)

The original script is kept as REM lines at the top, so the editor can show it
again; the firmware ignores REM lines.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import functools
from dataclasses import dataclass, field
from .i18n import _

MARK = "REM miixkey-layout:"
ORIG = "REM | "          # first word must be exactly REM, or the firmware sees an unknown command
END = "REM miixkey-layout-end"

# label from the keyboard test -> XKB layout of the device's script typing
DEVICE_LAYOUTS = {"us", "de", "fr", "gb"}       # keyboard-test codes that are XKB layout names

# printable result of "dead key + space" (XKB compose rules) – only ASCII results are useful
DEAD_SPACE = {"dead_circumflex": "^", "dead_grave": "`", "dead_tilde": "~"}

# US key -> Ducky key name (for AltGr combinations on their own line)
DUCKY_KEY = {"-": "MINUS", "=": "EQUAL", "[": "BRACKET_LEFT", "]": "BRACKET_RIGHT", "\\": "BACKSLASH",
             ";": "SEMICOLON", "'": "APOSTROPHE", "`": "GRAVE", ",": "COMMA", ".": "PERIOD", "/": "SLASH",
             " ": "SPACE"}
EV_ISO_102ND = 86          # extra key left of Y/Z on European keyboards – a US device never sends it
LEVELS = (("", ()), ("S", ("Shift",)), ("A", ("Mod5",)), ("AS", ("Mod5", "Shift")))


class LayoutError(Exception):
    pass


class _Names(ctypes.Structure):
    _fields_ = [("rules", ctypes.c_char_p), ("model", ctypes.c_char_p), ("layout", ctypes.c_char_p),
                ("variant", ctypes.c_char_p), ("options", ctypes.c_char_p)]


@functools.lru_cache(maxsize=1)
def _lib():
    name = ctypes.util.find_library("xkbcommon") or "libxkbcommon.so.0"
    try:
        lib = ctypes.CDLL(name)
    except OSError as exc:
        raise LayoutError(_("libxkbcommon not found")) from exc
    vp, u32 = ctypes.c_void_p, ctypes.c_uint32
    lib.xkb_context_new.restype, lib.xkb_context_new.argtypes = vp, [ctypes.c_int]
    lib.xkb_context_unref.argtypes = [vp]
    lib.xkb_keymap_new_from_names.restype = vp
    lib.xkb_keymap_new_from_names.argtypes = [vp, ctypes.POINTER(_Names), ctypes.c_int]
    lib.xkb_keymap_unref.argtypes = [vp]
    lib.xkb_keymap_mod_get_index.restype, lib.xkb_keymap_mod_get_index.argtypes = u32, [vp, ctypes.c_char_p]
    lib.xkb_state_new.restype, lib.xkb_state_new.argtypes = vp, [vp]
    lib.xkb_state_unref.argtypes = [vp]
    lib.xkb_state_update_mask.argtypes = [vp] + [u32] * 6
    lib.xkb_state_key_get_one_sym.restype, lib.xkb_state_key_get_one_sym.argtypes = u32, [vp, u32]
    lib.xkb_keysym_to_utf32.restype, lib.xkb_keysym_to_utf32.argtypes = u32, [u32]
    lib.xkb_keysym_get_name.argtypes = [u32, ctypes.c_char_p, ctypes.c_size_t]
    return lib


@functools.lru_cache(maxsize=16)
def keymap(layout: str, variant: str = "") -> dict[tuple[int, str], tuple[str, str]]:
    """(evdev keycode, level "", "S", "A", "AS") -> (character or "", keysym name)."""
    lib = _lib()
    ctx = lib.xkb_context_new(0)
    if not ctx:
        raise LayoutError(_("xkbcommon: no context"))
    names = _Names(b"evdev", b"pc105", layout.encode(), variant.encode(), None)
    km = lib.xkb_keymap_new_from_names(ctx, ctypes.byref(names), 0)
    if not km:
        lib.xkb_context_unref(ctx)
        raise LayoutError(_("Keyboard layout “{layout} {variant}” unknown").format(layout=layout, variant=variant))
    st = lib.xkb_state_new(km)
    out: dict[tuple[int, str], tuple[str, str]] = {}
    try:
        idx = {m: lib.xkb_keymap_mod_get_index(km, m.encode()) for m in ("Shift", "Mod5")}
        buf = ctypes.create_string_buffer(64)
        for ev in range(1, 128):
            for level, mods in LEVELS:
                mask = 0
                for m in mods:
                    if idx[m] < 32:
                        mask |= 1 << idx[m]
                lib.xkb_state_update_mask(st, mask, 0, 0, 0, 0, 0)
                sym = lib.xkb_state_key_get_one_sym(st, ev + 8)
                if not sym:
                    continue
                lib.xkb_keysym_get_name(sym, buf, 64)
                u = lib.xkb_keysym_to_utf32(sym)
                out[(ev, level)] = (chr(u) if u >= 32 and u != 127 else "", buf.value.decode())
    finally:
        lib.xkb_state_unref(st)
        lib.xkb_keymap_unref(km)
        lib.xkb_context_unref(ctx)
    return out


def split_layout(host: str) -> tuple[str, str]:
    """'ch' / 'de nodeadkeys' / 'ch,us' -> (layout, variant) of the first (active by default) layout."""
    parts = (host or "").split()
    lay = parts[0].split(",")[0] if parts else ""
    var = parts[1].split(",")[0] if len(parts) > 1 else ""
    return lay, var


@dataclass
class Action:
    text: str = ""            # characters for STRING (may include a trailing space after a dead key)
    combo: str = ""           # or a key line such as "RALT 2"
    after: str = ""           # optional extra key line (SPACE after a dead AltGr key)
    cost: int = 0
    rank: tuple = ()          # tie-break among equally cheap AltGr keys (lower wins)


@dataclass
class Plan:
    source: str
    host: str
    actions: dict[str, Action] = field(default_factory=dict)
    keys: dict[str, str] = field(default_factory=dict)       # wanted key char -> device key token (combos)

    def reachable(self, ch: str) -> bool:
        return ch in self.actions


def _ducky_name(us_char: str) -> str:
    if us_char.isalnum() and us_char.isascii():
        return us_char.lower()
    return DUCKY_KEY.get(us_char, "")


@functools.lru_cache(maxsize=16)
def plan(source: str, host: str) -> Plan:
    """Mapping for a device that types like `source` on a computer using `host` (both 'layout [variant]')."""
    s_lay, s_var = split_layout(source)
    h_lay, h_var = split_layout(host)
    if not s_lay or not h_lay:
        raise LayoutError(_("Keyboard layout unknown"))
    src, dst = keymap(s_lay, s_var), keymap(h_lay, h_var)
    p = Plan(source, host)

    def offer(ch: str, act: Action) -> None:
        # xkb often offers duplicates (ch: "|" on 1 and 7, "@" on 2 and q); Windows/macOS only know the
        # "physical" one (AltGr+7, AltGr+2, AltGr+ü …): prefer non-letter keys, then the later key
        cur = p.actions.get(ch)
        if ch and (cur is None or (act.cost, act.rank) < (cur.cost, cur.rank)):
            p.actions[ch] = act

    for (ev, level), (h_char, h_name) in dst.items():
        if s_lay == "us" and ev == EV_ISO_102ND:
            continue
        # what the device would put in STRING to press this key at this level (plain/shift only)
        s_char = src.get((ev, level), ("", ""))[0] if level in ("", "S") else ""
        s_ok = bool(s_char) and s_char.isascii() and s_char.isprintable()
        base = src.get((ev, ""), ("", ""))[0]
        key = _ducky_name(base) if base else ""
        rank = (base.isalpha(), -ev)
        combo = ("RALT SHIFT " if level == "AS" else "RALT " if level == "A" else
                 "SHIFT " if level == "S" else "") + key if key else ""
        if h_name in DEAD_SPACE:
            want = DEAD_SPACE[h_name]
            if s_ok:
                offer(want, Action(text=s_char + " ", cost=1))
            elif combo:
                offer(want, Action(combo=combo, after="SPACE", cost=3, rank=rank))
            continue
        if not h_char:
            continue
        if s_ok:
            offer(h_char, Action(text=s_char, cost=0))
        elif combo and level in ("A", "AS"):
            offer(h_char, Action(combo=combo, cost=2, rank=rank))
        if level == "" and h_char.isalnum() and key:
            p.keys.setdefault(h_char.lower(), key)
    return p


@dataclass
class Conversion:
    text: str                                  # script to write (with original as REM lines)
    body: str                                  # converted script only
    changed: int = 0                           # characters/keys that had to be rewritten
    unreachable: list[str] = field(default_factory=list)


def is_converted(script: str) -> bool:
    return script.lstrip().startswith(MARK)


def original(script: str) -> str:
    """The editable original of a converted script (or the script itself)."""
    if not is_converted(script):
        return script
    out = []
    for line in script.splitlines():
        if line.startswith(END):
            break
        if line.startswith(ORIG):
            out.append(line[len(ORIG):])
        elif line == ORIG.rstrip():
            out.append("")
    return "\n".join(out) + ("\n" if out else "")


def _convert_string(arg: str, p: Plan, conv: Conversion) -> list[tuple[str, str]]:
    """-> list of ("text", chars) / ("key", key line) segments."""
    segs: list[tuple[str, str]] = []

    def add_text(t: str) -> None:
        if segs and segs[-1][0] == "text":
            segs[-1] = ("text", segs[-1][1] + t)
        else:
            segs.append(("text", t))

    for ch in arg:
        act = p.actions.get(ch)
        if act is None:
            if ch not in conv.unreachable:
                conv.unreachable.append(ch)
            add_text(ch)                     # left as is – lint/dialog warn about it
            continue
        if act.text:
            if act.text != ch:
                conv.changed += 1
            add_text(act.text)
        else:
            conv.changed += 1
            segs.append(("key", act.combo))
            if act.after:
                segs.append(("key", act.after))
    return segs


def _spaces_as_keys(segs: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Spaces at the edges of a split STRING may get lost – send them as SPACE key lines."""
    out: list[tuple[str, str]] = []
    for i, (kind, val) in enumerate(segs):
        if kind != "text":
            out.append((kind, val))
            continue
        lead = len(val) - len(val.lstrip(" ")) if i > 0 else 0
        trail = len(val) - len(val.rstrip(" "))        # trailing blanks are often stripped by the firmware
        if not val.strip():
            out += [("key", "SPACE")] * len(val)
            continue
        out += [("key", "SPACE")] * lead
        out.append(("text", val[lead:len(val) - trail]))
        out += [("key", "SPACE")] * trail
    return out


def convert(script: str, source: str, host: str) -> Conversion:
    """Rewrite `script` (the original as written by the user) for the given layouts."""
    script = original(script)
    p = plan(source, host)
    conv = Conversion("", "")
    body: list[str] = []
    for raw in script.splitlines():
        line = raw.strip()
        cmd, _x, arg = line.partition(" ")
        word = cmd.upper()
        if not line or word == "REM":
            body.append(raw)
            continue
        if word in ("STRING", "STRINGLN"):
            segs = _convert_string(arg, p, conv)
            segs = _spaces_as_keys(segs)          # first: may turn a trailing text into a SPACE key
            if word == "STRINGLN" and (not segs or segs[-1][0] != "text"):
                segs.append(("key", "ENTER"))
            last_text = max((i for i, s in enumerate(segs) if s[0] == "text"), default=-1)
            for i, (kind, val) in enumerate(segs):
                if kind == "key":
                    body.append(val)
                else:
                    body.append(("STRINGLN " if word == "STRINGLN" and i == last_text == len(segs) - 1
                                 else "STRING ") + val)
            continue
        if word in ("DELAY", "DEFAULT_DELAY", "DEFAULTDELAY") or word.startswith("RANDOM_") or \
                word in ("ENTER", "RESET"):
            body.append(raw)
            continue
        # key combination: translate single-character keys (e.g. "CTRL z" -> "CTRL y" on QWERTZ)
        toks = line.split()
        new = []
        for t in toks:
            if len(t) == 1 and t.isalnum():
                k = p.keys.get(t.lower())
                if k is None:
                    if t not in conv.unreachable:
                        conv.unreachable.append(t)
                    new.append(t)
                    continue
                if k != t.lower():
                    conv.changed += 1
                new.append(k)
            else:
                new.append(t)
        body.append(" ".join(new))
    from .ducky import fix_stringln
    conv.body = fix_stringln("\n".join(body)) + "\n"     # STRINGLN is broken in the firmware
    head = [_("{mark} {split_layout_source_0}>{join_split_layout_host_s} (rewritten by the MiixKey app; original follows)").format(mark=MARK, split_layout_source_0=split_layout(source)[0], join_split_layout_host_s=' '.join(split_layout(host)).strip())]
    head += [ORIG + l if l else ORIG.rstrip() for l in script.splitlines()]
    head.append(END)
    conv.text = "\n".join(head) + "\n" + conv.body
    return conv


def device_script_layout(label: str) -> str:
    """XKB name for the device's script typing, from the keyboard-test label (default: US)."""
    from .kbdtest import layout_code
    code = layout_code(label)
    return code if code in DEVICE_LAYOUTS else "us"
