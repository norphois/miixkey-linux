import datetime as dt
import hashlib
import io
import shutil
import time

import pytest

from miixkey import importers, merge, pwcheck, vault

PW = "pw"


def _pair(tmp_path):
    a = tmp_path / "a.kdbx"
    kp = vault.create(a, PW)
    g = kp.add_group(kp.root_group, "Web")
    kp.add_entry(g, "GitHub", "p", "old-pw")
    kp.add_entry(kp.root_group, "Bank", "p", "bank")
    kp.save()
    b = tmp_path / "b.kdbx"
    shutil.copy(a, b)            # same UUIDs = same database, two copies
    return a, b


def _bump(entry):
    """Ensure a strictly later modification time (KDBX stores seconds)."""
    t = entry.mtime + dt.timedelta(seconds=5)
    entry.mtime = t


def test_merge_both_sides_changed(tmp_path):
    a, b = _pair(tmp_path)
    ka, kb = vault.open_vault(a, PW), vault.open_vault(b, PW)
    # A: change GitHub password; B: add entry, add group, change Bank
    e = ka.find_entries(title="GitHub", first=True)
    e.password = "new-pw-from-A"
    _bump(e)
    nb = kb.add_group(kb.root_group, "Arbeit")
    kb.add_entry(nb, "Jira", "pk", "jira")
    bank = kb.find_entries(title="Bank", first=True)
    bank.password = "bank-from-B"
    _bump(bank)
    ka.save()
    kb.save()

    ka, kb = vault.open_vault(a, PW), vault.open_vault(b, PW)
    res = merge.merge_into(ka, kb)
    assert res.added == ["Jira"] and res.updated == ["Bank"] and res.groups_added == ["Arbeit"]
    ka.save()
    m = vault.open_vault(a, PW)
    assert m.find_entries(title="GitHub", first=True).password == "new-pw-from-A"   # A's newer change kept
    bank = m.find_entries(title="Bank", first=True)
    assert bank.password == "bank-from-B"
    assert [h.password for h in bank.history][-1] == "bank"                          # old version in history
    assert m.find_entries(title="Jira", first=True).group.name == "Arbeit"
    # merging again changes nothing
    assert not merge.merge_into(vault.open_vault(a, PW), vault.open_vault(b, PW)).added


def test_merge_propagates_deletion(tmp_path):
    a, b = _pair(tmp_path)
    kb = vault.open_vault(b, PW)
    kb.delete_entry(kb.find_entries(title="Bank", first=True))
    # pykeepass does not record DeletedObjects itself; KeePassXC does – emulate it
    from lxml import etree
    root = kb.tree.find("Root")
    do = root.find("DeletedObjects") if root.find("DeletedObjects") is not None else etree.SubElement(root, "DeletedObjects")
    ka0 = vault.open_vault(a, PW)
    uuid_b64 = merge._uuid_text(ka0.find_entries(title="Bank", first=True).uuid)
    obj = etree.SubElement(do, "DeletedObject")
    etree.SubElement(obj, "UUID").text = uuid_b64
    etree.SubElement(obj, "DeletionTime").text = kb._encode_time(dt.datetime.now(dt.timezone.utc)
                                                                + dt.timedelta(seconds=10))
    kb.save()
    ka = vault.open_vault(a, PW)
    res = merge.merge_into(ka, vault.open_vault(b, PW))
    assert res.deleted == ["Bank"]
    ka.save()
    assert vault.open_vault(a, PW).find_entries(title="Bank", first=True) is None


def test_merge_result_still_device_compatible(tmp_path):
    a, b = _pair(tmp_path)
    kb = vault.open_vault(b, PW)
    kb.add_entry(kb.root_group, "Neu", "x", "y")
    kb.save()
    ka = vault.open_vault(a, PW)
    merge.merge_into(ka, vault.open_vault(b, PW))
    ka.save()
    assert vault.report(vault.open_vault(a, PW)).compatible


# --------------------------------------------------------------------------- import
BITWARDEN = """folder,favorite,type,name,notes,fields,reprompt,login_uri,login_username,login_password,login_totp
Social,,login,Mastodon,,,,https://chaos.social,alice,pw1,JBSWY3DPEHPK3PXP
,,note,Secret note,text,,,,,,
,,login,{long},,,,https://x.example,u,pw2,
"""
CHROME = "name,url,username,password,note\nexample.com,https://example.com/login,me,pw3,\n"
FIREFOX = ('"url","username","password","httpRealm","formActionOrigin","guid","timeCreated","timeLastUsed",'
           '"timePasswordChanged"\n"https://www.mozilla.org","fx","pw4","","","{1}","1","1","1"\n')


def test_detect_and_parse_formats():
    fmt, recs = importers.parse_csv(BITWARDEN.format(long="T" * 120))
    assert fmt == "Bitwarden-CSV" and len(recs) == 2           # secure note skipped
    assert recs[0].group == "Social" and recs[0].otp == "JBSWY3DPEHPK3PXP"
    assert importers.parse_csv(CHROME)[0] == "Chrome/Edge-CSV"
    fmt, recs = importers.parse_csv(FIREFOX)
    assert fmt == "Firefox-CSV" and recs[0].title == "mozilla.org"


def test_import_into_db_respects_limits_and_dupes(tmp_path):
    kp = vault.create(tmp_path / "i.kdbx", PW)
    fmt, recs = importers.parse_csv(BITWARDEN.format(long="T" * 120))
    res = importers.import_records(kp, recs, fmt)
    assert res.imported == 2 and len(res.shortened) == 1
    again = importers.import_records(kp, recs, fmt, base_group="Again")
    assert again.duplicates == 2 and again.imported == 0          # both already present (incl. shortened title)
    kp.save()
    kp = vault.open_vault(tmp_path / "i.kdbx", PW)
    masto = kp.find_entries(title="Mastodon", first=True)
    assert masto.group.name == "Social" and masto.otp.startswith("otpauth://totp/")
    assert vault.report(kp).compatible


def test_bitwarden_json():
    data = ('{"encrypted":false,"folders":[{"id":"f","name":"Mail"}],"items":[{"type":1,"name":"Proton",'
            '"folderId":"f","login":{"username":"me","password":"p","uris":[{"uri":"https://proton.me"}]}}]}')
    recs = importers.parse_bitwarden_json(data)
    assert recs[0].title == "Proton" and recs[0].group == "Mail" and recs[0].url == "https://proton.me"


# --------------------------------------------------------------------------- password check
def test_pwcheck_findings(tmp_path):
    kp = vault.create(tmp_path / "c.kdbx", PW)
    kp.add_entry(kp.root_group, "A", "u", "password1")
    kp.add_entry(kp.root_group, "B", "u", "Xk7#pQ2!vL9@mZ4$wR8")
    kp.add_entry(kp.root_group, "C", "u", "Xk7#pQ2!vL9@mZ4$wR8")
    kp.add_entry(kp.root_group, "D", "u", "")
    rep = pwcheck.analyze(kp)
    kinds = {(f.title, f.kind) for f in rep.findings}
    assert ("A", "schwach") in kinds and ("D", "leer") in kinds
    assert ("B", "doppelt") in kinds and ("C", "doppelt") in kinds
    assert ("B", "schwach") not in kinds
    assert pwcheck.entropy_bits("qwertz123") < 40
    assert 30 < pwcheck.entropy_bits("Pw!12345678901") < 60          # run counted once, not per sub-length
    assert pwcheck.entropy_bits("Sommer2024!") < 50                    # word + year pattern
    assert pwcheck.entropy_bits(pwcheck.generate(20)) > 100


def test_hibp_uses_only_prefix():
    sent = {}
    sha = hashlib.sha1(b"hunter2").hexdigest().upper()

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

    def opener(req, timeout=0):
        sent["url"] = req.full_url
        return Resp(f"{sha[5:]}:42\r\n0000000000000000000000000000000000A:0".encode())

    assert pwcheck.hibp_count("hunter2", opener) == 42
    assert sent["url"].endswith("/" + sha[:5]) and sha[5:] not in sent["url"]


def test_generator_avoids_dead_keys():
    for _ in range(50):
        pw = pwcheck.generate(30)
        assert not set(pw) & set("´`^¨~") and len(pw) == 30


def test_device_temp_csv_roundtrip(tmp_path, monkeypatch):
    from miixkey import cli, config, limits
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("MIIXKEY_PASSWORD", PW)
    drive = tmp_path / "drive"
    (drive / "Ducky").mkdir(parents=True)
    (drive / limits.CONFIG_FILE_NAME).write_bytes(config.template())
    vault.create(drive / "Vault.kdbx", PW)
    (drive / "temp.csv").write_text("id,title,username,password,url,notes\n"
                                    '1,Neu am Gerät,me,S3cret!,https://x.org,"Notiz, mit Komma"\n')
    assert len(importers.read_temp_csv(drive / "temp.csv")) == 1
    assert cli.main(["import-temp", "--storage", str(drive)]) == 0
    kp = vault.open_vault(drive / "Vault.kdbx", PW)
    e = kp.find_entries(title="Neu am Gerät", first=True)
    assert (e.username, e.password, e.notes) == ("me", "S3cret!", "Notiz, mit Komma")
    assert (drive / "temp.csv").read_text() == "id,title,username,password,url,notes\n"   # plaintext gone
    assert vault.report(kp).compatible


def test_merge_reports_changed_fields(tmp_path):
    a, b = _pair(tmp_path)
    kb = vault.open_vault(b, PW)
    e = kb.find_entries(title="Bank", first=True)
    e.password = "neu"
    e.url = "https://bank.example"
    _bump(e)
    kb.save()
    res = merge.merge_into(vault.open_vault(a, PW), vault.open_vault(b, PW))
    assert res.changed_fields["Bank"] == ["Passwort", "URL"]


def test_merge_keeps_history_of_both_sides(tmp_path):
    a, b = _pair(tmp_path)
    ka = vault.open_vault(a, PW)
    e = ka.find_entries(title="Bank", first=True)
    e.save_history()
    e.password = "p2"
    _bump(e)
    ka.save()                                   # local: history [bank], current p2
    kb = vault.open_vault(b, PW)
    e = kb.find_entries(title="Bank", first=True)
    e.password = "p3"
    e.mtime = e.mtime + dt.timedelta(seconds=60)
    kb.save()                                   # device: newer p3
    ka = vault.open_vault(a, PW)
    merge.merge_into(ka, vault.open_vault(b, PW))
    ka.save()
    bank = vault.open_vault(a, PW).find_entries(title="Bank", first=True)
    assert bank.password == "p3"
    assert {"bank", "p2"} <= {h.password for h in bank.history}           # nothing lost


def test_wallpaper_gallery_and_user_dir(tmp_path, monkeypatch):
    from miixkey import wallpaper as wp
    names = {p.name for p in wp.builtin_dir().glob("*.png")}
    assert {"polarlicht.png", "platine.png", "kristall.png"} <= names
    (tmp_path / "eigen.jpg").write_bytes(b"x")
    (tmp_path / "notiz.txt").write_text("x")
    items = wp.gallery(tmp_path)
    titles = [i.title for i in items if i.builtin]
    assert {"Kristall", "Platine", "Polarlicht"} <= set(titles) and len(titles) >= 3
    assert [i.path.name for i in items if not i.builtin] == ["eigen.jpg"]
    monkeypatch.setattr("subprocess.run", lambda *a, **k: type("R", (), {"stdout": str(tmp_path / "Pics")})())
    d = wp.user_dir()
    assert d == tmp_path / "Pics" / wp.USER_DIR_NAME and (d / wp.README_NAME).is_file()
    assert "480 × 640" in (d / wp.README_NAME).read_text()
