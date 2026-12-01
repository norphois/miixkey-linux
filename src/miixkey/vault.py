"""KDBX handling for the MiixKey firmware.

The firmware accepts two hardware-validated storage profiles:

* v1 (legacy): KDBX 4.0, AES-256, GZip, Salsa20 inner stream, AES-KDF,
  header order 2,3,4,11,7,0
* v2 (current): KDBX 4.0, ChaCha20, no compression, ChaCha20 inner stream,
  AES-KDF, header order 2,3,4,7,11,0

New databases are always created in the v2 profile.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

import copy

from construct import Container
from lxml import etree
from pykeepass import PyKeePass, create_database
from pykeepass.kdbx_parsing import common as _kdbx_common
from pykeepass.kdbx_parsing.kdbx4 import kdf_uuids

from . import limits
from .i18n import _

XML_DECLARATION = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'


def firmware_xml(tree) -> bytes:
    """Serialise the inner XML the way the firmware's line-oriented reader needs it.

    pykeepass writes the whole document on one line, which overflows the
    firmware's line buffer ("xml extract error"). KeePassXC's layout is used:
    declaration, newline, one element per line, tab indentation.
    """
    tree = copy.deepcopy(tree)
    root = tree.getroot() if hasattr(tree, "getroot") else tree
    etree.indent(root, space="\t")
    return XML_DECLARATION + etree.tostring(root, encoding="UTF-8", xml_declaration=False) + b"\n"


def _encode_firmware_xml(self, tree, con, path):
    return firmware_xml(tree)


# Every database this tool writes is meant for the device, so all saves use
# the firmware-compatible XML layout.
_kdbx_common.XML._encode = _encode_firmware_xml


# ---------------------------------------------------------------- element shape
# The firmware crashes on entries that lack elements KeePassXC always writes
# (hardware-tested 2026-11-26: a pykeepass-created entry without IconID/URL/Notes
# and with History before a String made the device crash in the password list).
# Before every save all entries and groups are brought into KeePassXC's shape.
ENTRY_ORDER = ["UUID", "IconID", "CustomIconUUID", "ForegroundColor", "BackgroundColor", "OverrideURL", "Tags",
               "QualityCheck", "PreviousParentGroup", "Times", "CustomData", "String", "Binary", "AutoType",
               "History"]
GROUP_ORDER = ["UUID", "Name", "Notes", "IconID", "CustomIconUUID", "Tags", "PreviousParentGroup", "Times",
               "IsExpanded", "DefaultAutoTypeSequence", "EnableAutoType", "EnableSearching",
               "LastTopVisibleEntry", "CustomData", "Entry", "Group"]
TIMES_ORDER = ["LastModificationTime", "CreationTime", "LastAccessTime", "ExpiryTime", "Expires", "UsageCount",
               "LocationChanged"]
STANDARD_STRINGS = ("Notes", "Password", "Title", "URL", "UserName")


def _reorder(el, order: list[str]) -> None:
    rank = {tag: i for i, tag in enumerate(order)}
    children = list(el)
    keyed = sorted(enumerate(children), key=lambda ic: (rank.get(ic[1].tag, rank.get("Times", 0) - 0.5), ic[0]))
    for _x, c in keyed:
        el.remove(c)
    for _x, c in keyed:
        el.append(c)


def _sub(el, tag: str, text: str | None = None):
    child = etree.SubElement(el, tag)
    child.text = text
    return child


def normalize_entry(entry) -> None:
    for tag, default in (("IconID", "0"), ("ForegroundColor", None), ("BackgroundColor", None),
                         ("OverrideURL", None), ("Tags", None)):
        if entry.find(tag) is None:
            _sub(entry, tag, default)
    times = entry.find("Times")
    if times is not None:
        _reorder(times, TIMES_ORDER)
    have = {s.findtext("Key") for s in entry.findall("String")}
    for key in STANDARD_STRINGS:
        if key not in have:
            s = _sub(entry, "String")
            _sub(s, "Key", key)
            v = _sub(s, "Value")
            if key == "Password":
                v.set("Protected", "True")
    # KeePassXC writes the strings sorted by key
    strings = sorted(entry.findall("String"), key=lambda s: s.findtext("Key") or "")
    for s in strings:
        entry.remove(s)
    for s in strings:
        entry.append(s)
    auto = entry.find("AutoType")
    if auto is None:
        auto = _sub(entry, "AutoType")
        _sub(auto, "Enabled", "True")
        _sub(auto, "DataTransferObfuscation", "0")
        _sub(auto, "DefaultSequence")
    for assoc in auto.findall("Association"):
        if not (assoc.findtext("Window") or "").strip():
            auto.remove(assoc)
    _reorder(entry, ENTRY_ORDER)
    hist = entry.find("History")
    if hist is not None:
        for h in hist.findall("Entry"):
            normalize_entry(h)


def normalize_group(group) -> None:
    for tag, default in (("Notes", None), ("IconID", "48"), ("IsExpanded", "True"),
                         ("DefaultAutoTypeSequence", None), ("EnableAutoType", "null"),
                         ("EnableSearching", "null"), ("LastTopVisibleEntry", "AAAAAAAAAAAAAAAAAAAAAA==")):
        if group.find(tag) is None:
            _sub(group, tag, default)
    times = group.find("Times")
    if times is not None:
        _reorder(times, TIMES_ORDER)
    _reorder(group, GROUP_ORDER)


def normalize_tree(tree) -> None:
    root = tree.getroot() if hasattr(tree, "getroot") else tree
    for g in root.iter("Group"):
        normalize_group(g)
    for e in root.iter("Entry"):
        if e.getparent() is not None and e.getparent().tag != "History":
            normalize_entry(e)


_original_save = PyKeePass.save


def fsync_path(path: Path | str) -> None:
    """Force a written file and its directory entry onto the medium.

    The MiixKey drive can disappear the moment USB mode is left; data still in
    the page cache is then lost and the database on the device is corrupt.
    """
    path = Path(path)
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    try:
        dfd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass


# XML elements introduced with KDBX 4.1 (KeePassXC 2.7+). A 4.0 file must not contain them.
KDBX41_ONLY = {"Group": ("Tags", "PreviousParentGroup"), "Entry": ("QualityCheck", "PreviousParentGroup"),
               "Icon": ("Name", "LastModificationTime"), "Item": ("LastModificationTime",)}


def strip_kdbx41(tree) -> int:
    """Remove KDBX 4.1-only elements (group tags, previous parent, quality flag, icon names …)."""
    root = tree.getroot() if hasattr(tree, "getroot") else tree
    removed = 0
    for parent_tag, children in KDBX41_ONLY.items():
        for el in root.iter(parent_tag):
            if parent_tag == "Icon" and (el.getparent() is None or el.getparent().tag != "CustomIcons"):
                continue
            if parent_tag == "Item" and (el.getparent() is None or el.getparent().tag != "CustomData"):
                continue
            for name in children:
                for child in el.findall(name):
                    el.remove(child)
                    removed += 1
    return removed


def _save_normalized(self, filename=None, transformed_key=None):
    if self.version == (4, 0):
        strip_kdbx41(self.tree)
    normalize_tree(self.tree)
    result = _original_save(self, filename, transformed_key)
    target = filename or self.filename
    if target and not hasattr(target, "write"):
        fsync_path(target)
    return result


PyKeePass.save = _save_normalized

V1_ORDER = ["cipher_id", "compression_flags", "master_seed", "kdf_parameters", "encryption_iv", "end"]
V2_ORDER = ["cipher_id", "compression_flags", "master_seed", "encryption_iv", "kdf_parameters", "end"]


class Profile(str, Enum):
    V1 = "v1 (AES-256, GZip, Salsa20)"
    V2 = _("v2 (ChaCha20, no compression)")
    UNKNOWN = _("unknown")


@dataclass
class Report:
    profile: Profile
    version: tuple[int, int]
    cipher: str
    kdf: str
    kdf_rounds: int | None
    compression: bool
    inner_stream: str
    file_bytes: int
    entries: int
    groups: int
    blockers: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    profile_blocker: str = ""        # the blocker about the KDBX profile (fixed by saving in this app)

    @property
    def compatible(self) -> bool:
        return not self.blockers


@dataclass
class OverlongTitle:
    uuid: str
    title: str
    utf8_bytes: int
    path: str


def utf8_len(text: str | None) -> int:
    return len((text or "").encode("utf-8"))


def truncate_utf8(text: str, max_bytes: int, ellipsis: str = "…") -> str:
    """Shorten text to at most max_bytes UTF-8 bytes without splitting a code point."""
    if utf8_len(text) <= max_bytes:
        return text
    budget = max_bytes - utf8_len(ellipsis)
    raw = text.encode("utf-8")[:max(budget, 0)]
    cut = raw.decode("utf-8", errors="ignore").rstrip()
    return cut + ellipsis if budget > 0 else cut


def open_vault(path: Path | str, password: str | None = None, keyfile: str | None = None) -> PyKeePass:
    return PyKeePass(str(path), password=password, keyfile=keyfile)


def _header(kp: PyKeePass):
    return kp.kdbx.header.value.dynamic_header


def _inner_stream(kp: PyKeePass) -> str:
    try:
        return str(kp.kdbx.body.payload.inner_header.protected_stream_id.data)
    except AttributeError:
        return "?"


def _kdf_rounds(kp: PyKeePass) -> int | None:
    try:
        params = _header(kp).kdf_parameters.data.dict
        if params["$UUID"].value == kdf_uuids["aeskdf"]:
            return int(params["R"].value)
    except (AttributeError, KeyError):
        pass
    return None


# ---------------------------------------------------------------- header analysis (no password needed)
_CIPHERS = {"31c1f2e6bf714350be5805216afc5aff": "aes256", "d6038a2b8b6f4cb5a524339a31dbb59a": "chacha20",
            "ad68f29f576f4bb9a36ad47af965346c": "twofish"}
_KDFS = {"c9d9f39a628a4460bf740d08c18a4fea": "aeskdf", "7c02bb8279a74ac0927d114a00648238": "aeskdf-kdbx4",
         "ef636ddf8c29444b91f7a9a403e30a0c": "argon2d", "9e298b1956db4773b23dfc3ec6f0a1e6": "argon2id"}
_FIELD = {0: "end", 2: "cipher_id", 3: "compression_flags", 4: "master_seed", 7: "encryption_iv",
          11: "kdf_parameters", 12: "public_custom_data"}


@dataclass
class HeaderInfo:
    version: tuple[int, int]
    cipher: str
    compressed: bool
    kdf: str
    rounds: int | None
    order: list[str]


def read_header(path: Path | str) -> HeaderInfo:
    """Parse the unencrypted outer KDBX header (format facts only – no password, no entries)."""
    import struct
    data = Path(path).read_bytes()[:64 * 1024]
    if data[:8] != bytes.fromhex("03d9a29a67fb4bb5"):
        raise ValueError(_("Not a KeePass database (KDBX)"))
    minor, major = struct.unpack_from("<HH", data, 8)
    pos, order = 12, []
    cipher, compressed, kdf, rounds = "?", False, "?", None
    while pos < len(data):
        if major >= 4:
            fid, size = data[pos], struct.unpack_from("<I", data, pos + 1)[0]
            pos += 5
        else:
            fid, size = data[pos], struct.unpack_from("<H", data, pos + 1)[0]
            pos += 3
        value = data[pos:pos + size]
        pos += size
        order.append(_FIELD.get(fid, f"field{fid}"))
        if fid == 2:
            cipher = _CIPHERS.get(value.hex(), value.hex())
        elif fid == 3:
            compressed = struct.unpack("<I", value[:4])[0] != 0
        elif fid == 11:
            kdf, rounds = _parse_kdf(value)
        elif fid == 0:
            break
    return HeaderInfo((major, minor), cipher, compressed, kdf, rounds, order)


def _parse_kdf(blob: bytes) -> tuple[str, int | None]:
    """KDBX 4 variant dictionary: $UUID and R (AES rounds)."""
    import struct
    pos, kdf, rounds = 2, "?", None
    while pos < len(blob):
        vtype = blob[pos]
        if vtype == 0:
            break
        klen = struct.unpack_from("<I", blob, pos + 1)[0]
        key = blob[pos + 5:pos + 5 + klen].decode("utf-8", "replace")
        pos += 5 + klen
        vlen = struct.unpack_from("<I", blob, pos)[0]
        val = blob[pos + 4:pos + 4 + vlen]
        pos += 4 + vlen
        if key == "$UUID":
            kdf = _KDFS.get(val.hex(), val.hex())
        elif key == "R" and vlen == 8:
            rounds = struct.unpack("<Q", val)[0]
    return kdf, rounds


def header_checks(h: HeaderInfo) -> list[tuple[bool, str]]:
    """Each firmware requirement with ✓/✗ and a fix hint (KeePassXC: Database → Database settings → Security)."""
    order = [k for k in h.order if k != "public_custom_data"]
    rounds_ok = h.rounds is not None and limits.MIN_AES_KDF_ROUNDS <= h.rounds <= limits.MAX_AES_KDF_ROUNDS
    return [
        (h.version == (4, 0), _("Format KDBX 4.0 (file: {v})").format(v=f"{h.version[0]}.{h.version[1]}")),
        (h.cipher in ("chacha20", "aes256"), _("Encryption ChaCha20 or AES-256 (file: {c})").format(c=h.cipher)),
        (h.kdf == "aeskdf", _("Key derivation “AES-KDF (KDBX 3.1)” (file: {k})").format(k=h.kdf)),
        (rounds_ok, _("AES rounds between {lo} and {hi} (file: {r})").format(
            lo=limits.MIN_AES_KDF_ROUNDS, hi=limits.MAX_AES_KDF_ROUNDS, r=h.rounds if h.rounds is not None else "–")),
        ((h.cipher == "chacha20" and not h.compressed) or (h.cipher == "aes256" and h.compressed),
         _("Compression off with ChaCha20 / GZip with AES (file: {z})").format(z=_("on") if h.compressed else _("off"))),
        (order in (V1_ORDER, V2_ORDER), _("Header layout as written by KeePassXC/firmware")),
    ]


def detect_profile(kp: PyKeePass) -> Profile:
    if kp.version != (4, 0) or kp.kdf_algorithm != "aeskdf":
        return Profile.UNKNOWN
    hdr = _header(kp)
    # KeePassXC adds public_custom_data (id 12) right before the end field.
    # Hardware-tested 2026-11-25: the firmware loads such files unchanged.
    order = [k for k in hdr.keys() if k != "public_custom_data"]
    compression = bool(hdr.compression_flags.data.compression)
    cipher = kp.encryption_algorithm
    inner = _inner_stream(kp)
    if cipher == "aes256" and compression and inner == "salsa20" and order == V1_ORDER:
        return Profile.V1
    if cipher == "chacha20" and not compression and inner == "chacha20" and order == V2_ORDER:
        return Profile.V2
    return Profile.UNKNOWN


def overlong_titles(kp: PyKeePass) -> list[OverlongTitle]:
    out = []
    for e in kp.entries:
        n = utf8_len(e.title)
        if n > limits.MAX_TITLE_BYTES:
            out.append(OverlongTitle(str(e.uuid), e.title or "", n, "/".join(e.path[:-1] or [])))
    return out


def report(kp: PyKeePass, file_bytes: int | None = None) -> Report:
    hdr = _header(kp)
    if file_bytes is None:
        file_bytes = os.path.getsize(kp.filename) if kp.filename else 0
    rep = Report(
        profile=detect_profile(kp),
        version=kp.version,
        cipher=kp.encryption_algorithm,
        kdf=kp.kdf_algorithm,
        kdf_rounds=_kdf_rounds(kp),
        compression=bool(hdr.compression_flags.data.compression),
        inner_stream=_inner_stream(kp),
        file_bytes=file_bytes,
        entries=len(kp.entries),
        groups=len(kp.groups),
    )
    b, w = rep.blockers, rep.warnings

    if rep.profile is Profile.UNKNOWN:
        rep.profile_blocker = (_("Database matches no firmware profile (KDBX 4.0 + AES-KDF, v1 or v2). ")
                 + (_("First switch to KDBX 4 in KeePassXC, then ") if rep.version[0] < 4 else "")
                 + _("convert it into the v2 profile with 'convert'."))
        try:                                    # say exactly which requirement fails (header only, no secrets)
            failed = [txt for ok, txt in header_checks(read_header(kp.filename)) if not ok] if kp.filename else []
        except (OSError, ValueError):
            failed = []
        if failed:
            rep.profile_blocker += "\n" + "\n".join("    ✗ " + f for f in failed)
        if rep.version[0] >= 4:
            rep.profile_blocker += "\n" + _("→ “Database to device” transfers a compatible copy (KDBX 4.0) "
                                             "automatically – your file stays unchanged.")
        b.append(rep.profile_blocker)
    if rep.kdf_rounds is not None and rep.kdf_rounds > limits.MAX_AES_KDF_ROUNDS:
        w.append(_("AES-KDF rounds {rep_kdf_rounds} > recommended {limits_max_aes_kdf_round} (unlocking on the device becomes slow)").format(rep_kdf_rounds=rep.kdf_rounds, limits_max_aes_kdf_round=limits.MAX_AES_KDF_ROUNDS))
    if rep.entries > limits.MAX_TOTAL_ENTRIES:
        b.append(_("{rep_entries} entries; the firmware limit is {limits_max_total_entries}").format(rep_entries=rep.entries, limits_max_total_entries=limits.MAX_TOTAL_ENTRIES))
    if file_bytes > limits.MAX_FILE_BYTES:
        b.append(_("File is {file_bytes} bytes; the firmware limit is 4 MiB").format(file_bytes=file_bytes))

    for g in kp.groups:
        name = "/".join(g.path) or "(Wurzel)"
        if len(g.subgroups) > limits.MAX_CHILD_GROUPS_PER_GROUP:
            b.append(_("Folder '{name}' has {len_g_subgroups} subfolders; the limit is {limits_max_child_groups_}").format(name=name, len_g_subgroups=len(g.subgroups), limits_max_child_groups_=limits.MAX_CHILD_GROUPS_PER_GROUP))
        if len(g.entries) > limits.MAX_ENTRIES_PER_GROUP:
            b.append(_("Folder '{name}' has {len_g_entries} entries; the limit is {limits_max_entries_per_g}").format(name=name, len_g_entries=len(g.entries), limits_max_entries_per_g=limits.MAX_ENTRIES_PER_GROUP))

    bad_shape = shape_issues(kp)
    if bad_shape:
        b.append(_("{len_bad_shape} entries with an incomplete structure (can crash the device): ").format(len_bad_shape=len(bad_shape))
                 + ", ".join(bad_shape[:5]) + _(" – fix with 'miixkey repair-db' or by saving in this app"))

    attachments = len(kp.attachments)
    if attachments:
        b.append(_("Database contains {attachments} attachments; the firmware does not support attachments").format(attachments=attachments))

    checks = (
        (_("Title"), "title", limits.MAX_TITLE_BYTES),
        (_("User name"), "username", limits.MAX_USERNAME_BYTES),
        ("URL", "url", limits.MAX_URL_BYTES),
        (_("Password"), "password", limits.MAX_PASSWORD_BYTES),
    )
    for e in kp.entries:
        label = e.title or e.username or _("(untitled)")
        values = len(e._xpath("String", first=False) or [])
        if values > limits.MAX_VALUES_PER_ENTRY:
            b.append(_("Entry '{label}' has {values} values; the limit is {limits_max_values_per_en}").format(label=label, values=values, limits_max_values_per_en=limits.MAX_VALUES_PER_ENTRY))
        for human, attr, maximum in checks:
            n = utf8_len(getattr(e, attr))
            if n > maximum:
                b.append(_("Entry '{label}': {human} is {n} bytes; the limit is {maximum}").format(label=label, human=human, n=n, maximum=maximum))
    return rep


def shape_issues(kp: PyKeePass) -> list[str]:
    """Entries whose XML shape differs from KeePassXC's (these can crash the firmware)."""
    out = []
    for e in kp.entries:
        el = e._element
        if el.getparent() is not None and el.getparent().tag == "History":
            continue
        tags = [c.tag for c in el]
        keys = {s.findtext("Key") for s in el.findall("String")}
        missing = [t for t in ("IconID", "Times", "AutoType") if t not in tags] + \
                  [k for k in STANDARD_STRINGS if k not in keys]
        order_ok = tags.index("History") > max(i for i, t in enumerate(tags) if t == "String") \
            if "History" in tags and "String" in tags else True
        if missing or not order_ok:
            out.append(e.title or e.username or _("(untitled)"))
    return out


def repair_titles(kp: PyKeePass, replacements: dict[str, str] | None = None) -> int:
    """Shorten overlong titles. Without explicit replacements they are truncated."""
    replacements = replacements or {}
    by_uuid = {str(e.uuid): e for e in kp.entries}
    changed = 0
    for issue in overlong_titles(kp):
        new = replacements.get(issue.uuid) or truncate_utf8(issue.title, limits.MAX_TITLE_BYTES)
        if not new.strip():
            raise ValueError(_("A title must not be empty"))
        if utf8_len(new) > limits.MAX_TITLE_BYTES:
            raise ValueError(_("New title '{new}' is longer than {limits_max_title_bytes} bytes").format(new=new, limits_max_title_bytes=limits.MAX_TITLE_BYTES))
        by_uuid[issue.uuid].title = new
        changed += 1
    return changed


def apply_v2_profile(kp: PyKeePass, rounds: int = limits.DEFAULT_AES_KDF_ROUNDS) -> None:
    """Switch the in-memory database to the firmware v2 profile.

    Seeds/IVs are re-randomised by pykeepass on save; only the structure
    (cipher, compression, KDF, inner stream, header order) is set here.
    """
    if kp.version[0] < 4:
        raise ValueError(_("KDBX 3 cannot be converted directly. Please open it in KeePassXC: Database → Database settings → Security → database format “KDBX 4”, save – then “miixkey convert” or “Database to device”."))
    if not limits.MIN_AES_KDF_ROUNDS <= rounds <= limits.MAX_AES_KDF_ROUNDS:
        raise ValueError(_("AES-KDF rounds must be between {limits_min_aes_kdf_round} and {limits_max_aes_kdf_round}").format(limits_min_aes_kdf_round=limits.MIN_AES_KDF_ROUNDS, limits_max_aes_kdf_round=limits.MAX_AES_KDF_ROUNDS))
    header = kp.kdbx.header.value
    header.major_version, header.minor_version = 4, 0
    hdr = header.dynamic_header
    hdr.cipher_id.data = "chacha20"
    hdr.encryption_iv.data = os.urandom(12)
    hdr.compression_flags.data.compression = False
    hdr.kdf_parameters.data.dict = Container({
        "$UUID": Container(type=66, key="$UUID", value=kdf_uuids["aeskdf"], next_byte=5),
        "R": Container(type=5, key="R", value=rounds, next_byte=66),
        "S": Container(type=66, key="S", value=os.urandom(32), next_byte=0),
    })
    # Exactly the hardware-validated field set and order. Extra fields such as
    # KeePassXC's public_custom_data (id 12) are dropped: they only hold
    # client preferences and are not part of the firmware profile.
    reordered = Container()
    for key in V2_ORDER:
        reordered[key] = hdr[key]
    header.dynamic_header = reordered
    inner = kp.kdbx.body.payload.inner_header
    if str(inner.protected_stream_id.data) != "chacha20":
        inner.protected_stream_id.data = "chacha20"
        inner.protected_stream_key.data = os.urandom(64)


def device_bytes(kp: PyKeePass) -> bytes:
    """Return the database as a firmware-compatible KDBX 4.0 file (v2 profile) – in memory only.

    For KeePassXC files that are saved as KDBX 4.1 or with other settings. `kp` is modified in memory;
    open the source again if you need the original afterwards.
    """
    import io
    rounds = _kdf_rounds(kp)
    try:
        if rounds is None and kp.filename:
            rounds = read_header(kp.filename).rounds
    except (OSError, ValueError):
        pass
    if rounds is None or not limits.MIN_AES_KDF_ROUNDS <= rounds <= limits.MAX_AES_KDF_ROUNDS:
        rounds = limits.DEFAULT_AES_KDF_ROUNDS
    strip_kdbx41(kp.tree)
    apply_v2_profile(kp, rounds)
    buf = io.BytesIO()
    kp.save(buf)
    return buf.getvalue()


def validate_master_password(password: str) -> None:
    if not password:
        raise ValueError(_("The master password must not be empty"))
    if utf8_len(password) > limits.MAX_MASTER_PASSWORD_BYTES:
        raise ValueError(_("The master password may be at most {limits_max_master_passwo} UTF-8 bytes long (input limit of the firmware)").format(limits_max_master_passwo=limits.MAX_MASTER_PASSWORD_BYTES))
    if password.strip(" \t\r\n") != password:
        raise ValueError(_("The firmware removes spaces at the beginning or end – please leave them out"))
    if any(c in password for c in "\r\n\0"):
        raise ValueError(_("The master password must not contain a line break"))


def create(path: Path | str, password: str, rounds: int = limits.DEFAULT_AES_KDF_ROUNDS) -> PyKeePass:
    validate_master_password(password)
    kp = create_database(str(path), password=password)
    apply_v2_profile(kp, rounds)
    kp.save()
    return open_vault(path, password)
