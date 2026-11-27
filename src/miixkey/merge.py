"""Two-way merge of KeePass databases (device ↔ KeePassXC) without losing data.

Rules (similar to KeePassXC's synchronise mode):
* entries/groups are matched by UUID
* missing groups/entries are copied over (into the same group, created if needed)
* an entry changed on both sides: the newer version wins, the older one is kept
  in the entry's history
* deletions are propagated via <DeletedObjects> unless the entry was modified
  after the deletion
* attachments are not copied (the MiixKey firmware does not support them)
"""

from __future__ import annotations

import base64
import copy
import datetime as dt
import uuid as uuidlib
from dataclasses import dataclass, field

from lxml import etree
from .i18n import _


@dataclass
class MergeResult:
    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    groups_added: list[str] = field(default_factory=list)
    attachments_skipped: list[str] = field(default_factory=list)
    changed_fields: dict = field(default_factory=dict)   # title -> ["Passwort", "URL", …]

    @property
    def changed(self) -> bool:
        return bool(self.added or self.updated or self.deleted or self.groups_added)

    def summary(self) -> str:
        parts = [_("{n} new").format(n=len(self.added)), _("{n} updated").format(n=len(self.updated)), _("{len_self_deleted} deleted").format(len_self_deleted=len(self.deleted))]
        if self.groups_added:
            parts.append(_("{len_self_groups_added} new folders").format(len_self_groups_added=len(self.groups_added)))
        if self.attachments_skipped:
            parts.append(_("{len_self_attachments_ski} attachments skipped").format(len_self_attachments_ski=len(self.attachments_skipped)))
        return ", ".join(parts)


def _uuid_text(u: uuidlib.UUID) -> str:
    return base64.b64encode(u.bytes).decode()


def _mtime(kp, element) -> dt.datetime:
    t = element.find("Times/LastModificationTime")
    try:
        return kp._decode_time(t.text) if t is not None and t.text else dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    except Exception:
        return dt.datetime.min.replace(tzinfo=dt.timezone.utc)


def _deleted(kp) -> dict[str, dt.datetime]:
    out = {}
    for d in kp.tree.findall("Root/DeletedObjects/DeletedObject"):
        u, t = d.findtext("UUID"), d.findtext("DeletionTime")
        if u:
            try:
                out[u] = kp._decode_time(t) if t else dt.datetime.max.replace(tzinfo=dt.timezone.utc)
            except Exception:
                out[u] = dt.datetime.max.replace(tzinfo=dt.timezone.utc)
    return out


def _add_deleted(kp, uuid_b64: str, when_text: str) -> None:
    root = kp.tree.find("Root")
    container = root.find("DeletedObjects")
    if container is None:
        container = etree.SubElement(root, "DeletedObjects")
    if any(d.findtext("UUID") == uuid_b64 for d in container):
        return
    obj = etree.SubElement(container, "DeletedObject")
    etree.SubElement(obj, "UUID").text = uuid_b64
    etree.SubElement(obj, "DeletionTime").text = when_text


def _strip_entry(el, result: MergeResult, title: str):
    el = copy.deepcopy(el)
    for b in el.findall("Binary"):
        el.remove(b)
        if title not in result.attachments_skipped:
            result.attachments_skipped.append(title)
    for h in el.findall("History/Entry"):
        for b in h.findall("Binary"):
            h.remove(b)
    return el


def _ensure_icons(target, source, el) -> None:
    icon = el.findtext("CustomIconUUID")
    if not icon:
        return
    t_icons = target.tree.find("Meta/CustomIcons")
    if t_icons is not None and any(i.findtext("UUID") == icon for i in t_icons):
        return
    s_icon = next((i for i in source.tree.findall("Meta/CustomIcons/Icon") if i.findtext("UUID") == icon), None)
    if s_icon is None:
        return
    meta = target.tree.find("Meta")
    if t_icons is None:
        t_icons = etree.SubElement(meta, "CustomIcons")
    t_icons.append(copy.deepcopy(s_icon))


def _group_by_uuid(kp, u: uuidlib.UUID):
    return next((g for g in kp.groups if g.uuid == u), None)


def _ensure_group(target, source, src_group, result: MergeResult):
    """Return the target group matching src_group, creating the path if needed."""
    found = _group_by_uuid(target, src_group.uuid)
    if found is not None:
        return found
    if src_group.parentgroup is None:          # different roots: use the target root
        return target.root_group
    parent = _ensure_group(target, source, src_group.parentgroup, result)
    el = copy.deepcopy(src_group._element)
    for child in el.findall("Group") + el.findall("Entry"):
        el.remove(child)
    parent._element.append(el)
    result.groups_added.append("/".join(src_group.path))
    return _group_by_uuid(target, src_group.uuid)


def _as_history_item(el):
    h = copy.deepcopy(el)
    for x in h.findall("History"):
        h.remove(x)
    return h


FIELD_NAMES = {"Title": _("Title"), "UserName": _("User name"), "Password": _("Password"), "URL": "URL",
               "Notes": _("Notes"), "otp": "TOTP"}


def _strings(el) -> dict[str, str]:
    return {s.findtext("Key"): s.findtext("Value") or "" for s in el.findall("String")}


def _changed_fields(old_el, new_el) -> list[str]:
    a, b = _strings(old_el), _strings(new_el)
    out = [FIELD_NAMES.get(k, k) for k in sorted(set(a) | set(b)) if a.get(k, "") != b.get(k, "")]
    if old_el.getparent() is not None and new_el.getparent() is not None and \
            old_el.getparent().findtext("UUID") != new_el.getparent().findtext("UUID"):
        out.append(_("Folder"))
    return out or [_("only timestamps/metadata")]


def merge_into(target, source) -> MergeResult:
    """Merge `source` into `target` (both PyKeePass, opened). Modifies target only."""
    result = MergeResult()
    t_entries = {e.uuid: e for e in target.entries if not e.is_a_history_entry}
    s_entries = {e.uuid: e for e in source.entries if not e.is_a_history_entry}
    t_deleted, s_deleted = _deleted(target), _deleted(source)

    # groups first, so every source entry has a home
    for g in source.groups:
        if g.parentgroup is not None:
            _ensure_group(target, source, g, result)

    for u, se in s_entries.items():
        key = _uuid_text(u)
        title = se.title or se.username or _("(untitled)")
        s_m = _mtime(source, se._element)
        te = t_entries.get(u)
        if te is None:
            if key in t_deleted and t_deleted[key] >= s_m:
                continue                                    # deleted in target after last change
            group = _ensure_group(target, source, se.group, result)
            _ensure_icons(target, source, se._element)
            group._element.append(_strip_entry(se._element, result, title))
            result.added.append(title)
            continue
        t_m = _mtime(target, te._element)
        if s_m > t_m:
            fields = _changed_fields(te._element, se._element)
            new = _strip_entry(se._element, result, title)
            hist = new.find("History")
            if hist is None:
                hist = etree.SubElement(new, "History")
            # history = union of both sides' history plus the replaced target version (no data loss)
            items = list(hist.findall("Entry"))
            t_hist = te._element.find("History")
            items += [copy.deepcopy(h) for h in (t_hist.findall("Entry") if t_hist is not None else [])]
            items.append(_as_history_item(te._element))
            for h in list(hist):
                hist.remove(h)
            seen = set()
            for h in sorted(items, key=lambda h: h.findtext("Times/LastModificationTime") or ""):
                key = (h.findtext("Times/LastModificationTime"), tuple(sorted(_strings(h).items())))
                if key not in seen:
                    seen.add(key)
                    hist.append(h)
            # attachments of the target entry stay with it (the source copy was stripped of them)
            for b in te._element.findall("Binary"):
                new.insert(list(new).index(hist), copy.deepcopy(b))
            _ensure_icons(target, source, new)
            dest = _ensure_group(target, source, se.group, result)
            old_parent = te._element.getparent()
            old_parent.remove(te._element)
            dest._element.append(new)
            result.updated.append(title)
            result.changed_fields[title] = fields

    for u, te in t_entries.items():
        if u in s_entries:
            continue
        key = _uuid_text(u)
        if key in s_deleted and s_deleted[key] >= _mtime(target, te._element):
            te._element.getparent().remove(te._element)
            result.deleted.append(te.title or te.username or _("(untitled)"))

    for d in source.tree.findall("Root/DeletedObjects/DeletedObject"):
        _add_deleted(target, d.findtext("UUID"), d.findtext("DeletionTime") or "")
    return result
