"""Find, download and verify MiixKey main firmware (ESP32-P4) from GitHub.

Only the official Miixpro repositories are queried. Files are verified against
the SHA-256 digest GitHub publishes for each release asset (and the checksum in
the release notes, if present). Flashing itself is done by the device.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import __version__
from .settings import cache_dir
from .i18n import _

REPOS = ("Miixpro/miixkey-firmware", "Miixpro/MiixKey-ESP32P4-Firmware")
ASSET_RE = re.compile(r"^MiixKey[_-][Vv](\d+(?:\.\d+)+)\.bin$")
# NRF52840 subsystem (Bluetooth, NFC, Chameleon). Flashed via DFU in ChameleonUltraGUI;
# the ZIP must keep its original name and must not be extracted.
NRF_REPOS = ("Miixpro/MiixKey-NRF52840-Firmware",)
NRF_ASSET_RE = re.compile(r"^MiixKey_NRF_[Vv](\d+(?:\.\d+)+)\.zip$")
API = "https://api.github.com/repos/{repo}/releases?per_page=30"
ALLOWED_DOWNLOAD_PREFIX = "https://github.com/Miixpro/"
MAX_FIRMWARE_BYTES = 32 * 1024 * 1024


class FirmwareError(Exception):
    pass


@dataclass
class Release:
    version: tuple[int, ...]
    tag: str
    repo: str
    published: str
    notes: str
    asset_name: str
    url: str
    size: int
    sha256: str | None

    @property
    def version_str(self) -> str:
        return ".".join(map(str, self.version))


def parse_version(text: str) -> tuple[int, ...]:
    m = re.search(r"(\d+(?:\.\d+)+)", text or "")
    if not m:
        raise ValueError(_("no version number in {text!r}").format(text=text))
    return tuple(int(x) for x in m.group(1).split("."))


def _notes_sha(body: str) -> str | None:
    m = re.search(r"SHA-?256[^0-9A-Fa-f]{0,20}([0-9A-Fa-f]{64})", body or "")
    return m.group(1).lower() if m else None


def releases_from_api(repo: str, data: list[dict], asset_re: re.Pattern = ASSET_RE) -> list[Release]:
    out = []
    for r in data:
        if r.get("draft") or r.get("prerelease"):
            continue
        for a in r.get("assets", []):
            m = asset_re.match(a.get("name", ""))
            if not m:
                continue
            digest = a.get("digest") or ""
            sha = digest.split(":", 1)[1].lower() if digest.startswith("sha256:") else None
            notes_sha = _notes_sha(r.get("body", ""))
            if sha and notes_sha and sha != notes_sha:
                continue  # inconsistent release metadata: never offer it
            out.append(Release(
                version=parse_version(m.group(1)), tag=r.get("tag_name", ""), repo=repo,
                published=(r.get("published_at") or "")[:10], notes=r.get("body") or "",
                asset_name=a["name"], url=a.get("browser_download_url", ""),
                size=int(a.get("size") or 0), sha256=sha or notes_sha,
            ))
    return out


def _get_json(url: str):
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": f"miixkey-linux/{__version__}",
    })
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.load(resp)


def fetch_releases(kind: str = "main") -> list[Release]:
    """All releases of the main (ESP32-P4) or "nrf" firmware, newest first, de-duplicated by version."""
    repos, asset_re = (NRF_REPOS, NRF_ASSET_RE) if kind == "nrf" else (REPOS, ASSET_RE)
    by_version: dict[tuple[int, ...], Release] = {}
    errors = []
    for repo in repos:
        try:
            for rel in releases_from_api(repo, _get_json(API.format(repo=repo)), asset_re):
                # first repo in REPOS wins for identical versions
                by_version.setdefault(rel.version, rel)
        except Exception as exc:  # network/API errors per repo
            errors.append(f"{repo}: {exc}")
    if not by_version:
        raise FirmwareError(_("No firmware releases found. ") + "; ".join(errors))
    return sorted(by_version.values(), key=lambda r: r.version, reverse=True)


def is_newer(release: Release, installed: str) -> bool:
    if not installed:
        return True
    try:
        return release.version > parse_version(installed)
    except ValueError:
        return True


def download(release: Release, dest_dir: Path | None = None, progress=None) -> Path:
    if not release.url.startswith(ALLOWED_DOWNLOAD_PREFIX):
        raise FirmwareError(_("Unexpected download address: {release_url}").format(release_url=release.url))
    if not release.sha256:
        raise FirmwareError(_("No SHA-256 checksum is published for this release"))
    if release.size > MAX_FIRMWARE_BYTES:
        raise FirmwareError(_("Firmware file is unexpectedly large"))
    dest_dir = dest_dir or cache_dir() / "firmware"
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / release.asset_name
    if target.exists() and verify(target, release):
        return target
    part = target.with_suffix(".part")
    h = hashlib.sha256()
    done = 0
    req = urllib.request.Request(release.url, headers={"User-Agent": f"miixkey-linux/{__version__}"})
    with urllib.request.urlopen(req, timeout=60) as resp, open(part, "wb") as out:
        while chunk := resp.read(1 << 16):
            done += len(chunk)
            if done > MAX_FIRMWARE_BYTES:
                raise FirmwareError(_("Download larger than expected, aborted"))
            h.update(chunk)
            out.write(chunk)
            if progress:
                progress(done, release.size)
    if h.hexdigest() != release.sha256 or (release.size and done != release.size):
        part.unlink(missing_ok=True)
        raise FirmwareError(_("Checksum mismatch – download discarded"))
    part.replace(target)
    return target


def verify(path: Path, release: Release) -> bool:
    if not release.sha256 or not path.is_file():
        return False
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest() == release.sha256


def copy_to_storage(path: Path, release: Release, root: Path) -> Path:
    """Copy a verified firmware file to the device drive and verify the copy."""
    name = release.asset_name
    if not name or "/" in name or "\\" in name or name.startswith("."):
        raise FirmwareError(_("Invalid file name: {name!r}").format(name=name))
    if path.stat().st_size > MAX_FIRMWARE_BYTES:
        raise FirmwareError(_("Firmware file is unexpectedly large"))
    data = path.read_bytes()                 # verify exactly the bytes that are written (no TOCTOU)
    if not release.sha256 or hashlib.sha256(data).hexdigest() != release.sha256:
        raise FirmwareError(_("Local firmware file is not valid (any more)"))
    target = root / name
    from .config import atomic_write
    atomic_write(target, data)
    if not verify(target, release):
        target.unlink(missing_ok=True)
        raise FirmwareError(_("The copy on the device is faulty and was removed"))
    return target


# ------------------------------------------------------------------ cache
def _cache_file(kind: str = "main") -> Path:
    return cache_dir() / ("firmware-releases.json" if kind == "main" else f"firmware-releases-{kind}.json")


def save_cache(releases: list[Release], kind: str = "main") -> None:
    from dataclasses import asdict
    p = _cache_file(kind)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps([asdict(r) for r in releases]), encoding="utf-8")


def load_cache(kind: str = "main") -> list[Release]:
    try:
        raw = json.loads(_cache_file(kind).read_text(encoding="utf-8"))
        return [Release(**{**r, "version": tuple(r["version"])}) for r in raw]
    except (OSError, ValueError, TypeError, KeyError):
        return []



def whats_new(releases: list[Release], installed: str) -> str:
    """Markdown with the notes of every release newer than `installed` (or just the latest)."""
    if not releases:
        return ""
    newer = [r for r in releases if is_newer(r, installed)] if installed else []
    if not newer:
        r = releases[0]
        return _("## {r_version_str} ({r_published}) – installed\n\n{r_notes}").format(r_version_str=r.version_str, r_published=r.published, r_notes=r.notes)
    parts = [_("# What is new since {installed}\n").format(installed=installed)]
    for r in newer:
        parts.append(f"## {r.version_str} ({r.published})\n\n{r.notes.strip()}\n")
    return "\n".join(parts)
