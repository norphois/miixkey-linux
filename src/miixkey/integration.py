"""Linux integration: lock screen on unplug, Git commit signing, sudo/login via pam_u2f."""

from __future__ import annotations

import getpass
import os
import re
import shutil
import socket
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from .i18n import _

HELPER = "/usr/libexec/miixkey/pam-helper"


class IntegrationError(Exception):
    pass


def _run(cmd: list[str], timeout: float = 30, **kw) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kw)
    except FileNotFoundError as exc:
        raise IntegrationError(_("{cmd_0} is not installed").format(cmd_0=cmd[0])) from exc
    except subprocess.TimeoutExpired as exc:
        raise IntegrationError(_("{cmd_0}: timeout (confirmed on the device?)").format(cmd_0=cmd[0])) from exc


# ------------------------------------------------------------------ lock screen
def lock_screen() -> bool:
    r = subprocess.run(["loginctl", "lock-session"], capture_output=True)
    return r.returncode == 0


# ------------------------------------------------------------------ git signing
@dataclass
class GitSigning:
    format: str          # "", "ssh", "openpgp", "x509"
    key: str
    commit_sign: bool
    tag_sign: bool
    allowed_signers: str


def git_available() -> bool:
    return shutil.which("git") is not None


def git_get(key: str) -> str:
    if not git_available():
        return ""
    r = subprocess.run(["git", "config", "--global", "--get", key], capture_output=True, text=True)
    return r.stdout.strip()


def git_status() -> GitSigning:
    return GitSigning(git_get("gpg.format"), git_get("user.signingkey"), git_get("commit.gpgsign") == "true",
                      git_get("tag.gpgsign") == "true", git_get("gpg.ssh.allowedSignersFile"))


def _git_set(key: str, value: str) -> None:
    r = _run(["git", "config", "--global", key, value])
    if r.returncode:
        raise IntegrationError(r.stderr.strip())


def _git_unset(key: str) -> None:
    if git_available():
        subprocess.run(["git", "config", "--global", "--unset", key], capture_output=True)


def enable_git_ssh(pubkey_path: Path) -> Path:
    """Sign commits/tags with a FIDO SSH key; also set up an allowed_signers file for verification."""
    if not pubkey_path.is_file():
        raise IntegrationError(_("{pubkey_path} is missing").format(pubkey_path=pubkey_path))
    email = git_get("user.email")
    if not email:
        raise IntegrationError(_("git user.email is not set (git config --global user.email …)"))
    pub = pubkey_path.read_text(encoding="utf-8").split()
    signers = Path.home() / ".config" / "git" / "allowed_signers"
    signers.parent.mkdir(parents=True, exist_ok=True)
    entry = f'{email} namespaces="git" {pub[0]} {pub[1]}\n'
    existing = signers.read_text(encoding="utf-8") if signers.exists() else ""
    if f"{pub[0]} {pub[1]}" not in existing:
        with open(signers, "a", encoding="utf-8") as fh:
            fh.write(entry)
    _git_set("gpg.format", "ssh")
    _git_set("user.signingkey", str(pubkey_path))
    _git_set("gpg.ssh.allowedSignersFile", str(signers))
    _git_set("commit.gpgsign", "true")
    _git_set("tag.gpgsign", "true")
    return signers


def card_signing_fingerprint() -> str | None:
    try:
        r = subprocess.run(["gpg", "--card-status", "--with-colons"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    for ln in r.stdout.splitlines():
        if ln.startswith("fpr:"):
            parts = ln.split(":")
            return parts[1] or None
    return None


def enable_git_openpgp(fpr: str) -> None:
    if not re.fullmatch(r"[0-9A-Fa-f]{40}", fpr or ""):
        raise IntegrationError(_("Invalid fingerprint"))
    r = subprocess.run(["gpg", "--list-keys", fpr], capture_output=True)
    if r.returncode != 0:
        raise IntegrationError(_("The public key of the card is not in the GnuPG keyring. Get it with “fetch” in “gpg --card-edit” or import the .asc file."))
    _git_set("gpg.format", "openpgp")
    _git_set("user.signingkey", fpr)
    _git_set("commit.gpgsign", "true")
    _git_set("tag.gpgsign", "true")


def disable_git_signing() -> None:
    for k in ("commit.gpgsign", "tag.gpgsign"):
        _git_unset(k)


def test_git_signing(timeout: int = 90) -> str:
    """Make a signed commit in a throw-away repo and verify it. Requires a touch on the device."""
    with tempfile.TemporaryDirectory(prefix="miixkey-git-") as d:
        env = dict(os.environ)
        from .ssh import askpass_env
        env.update({k: v for k, v in askpass_env().items() if k.startswith("SSH_ASKPASS")})
        for cmd in (["git", "init", "-q"], ["git", "commit", "-q", "--allow-empty", "-S", "-m", "miixkey test"]):
            r = _run(cmd, timeout=timeout, cwd=d, env=env, stdin=subprocess.DEVNULL)
            if r.returncode:
                raise IntegrationError((r.stderr or r.stdout).strip().splitlines()[-1] if (r.stderr or r.stdout)
                                       else _("Signing failed"))
        r = _run(["git", "log", "--show-signature", "-1"], cwd=d, env=env)
        out = r.stdout + r.stderr
        if "Good" in out or "Guter" in out or "gute" in out.lower():
            return _("Signature valid ✅")
        return _("Commit signed, check: ") + (out.strip().splitlines()[0] if out.strip() else _("unknown"))


# ------------------------------------------------------------------ pam_u2f
U2F_KEYS = Path.home() / ".config" / "Yubico" / "u2f_keys"


def pam_origin() -> str:
    return f"pam://{socket.gethostname()}"


def u2f_registered(path: Path = U2F_KEYS) -> int:
    """Number of registered keys for the current user in the pam_u2f mapping file."""
    user = getpass.getuser()
    try:
        for ln in path.read_text(encoding="utf-8").splitlines():
            if ln.startswith(user + ":"):
                return len([x for x in ln[len(user) + 1:].split(":") if x.strip()])
    except OSError:
        pass
    return 0


def merge_mapping(existing: str, user: str, new_line: str) -> str:
    """Add the credential(s) from a pamu2fcfg output line to the user's line (multiple keys allowed)."""
    if not new_line.startswith(user + ":"):
        raise IntegrationError(_("Unexpected output from pamu2fcfg"))
    creds = [c for c in new_line.strip()[len(user) + 1:].split(":") if c]
    lines = existing.splitlines()
    for i, ln in enumerate(lines):
        if ln.startswith(user + ":"):
            have = ln[len(user) + 1:].split(":")
            add = [c for c in creds if c.split(",")[0] not in {h.split(",")[0] for h in have}]
            lines[i] = ln + "".join(":" + c for c in add)
            return "\n".join(lines) + "\n"
    return "\n".join(lines + [f"{user}:" + ":".join(creds)]) + "\n"


def own_mapping(path: Path = U2F_KEYS) -> str:
    """The current user's pam_u2f mapping line (for the root-owned sudo authfile)."""
    user = getpass.getuser()
    try:
        for ln in path.read_text(encoding="utf-8").splitlines():
            if ln.startswith(user + ":"):
                return ln.strip()
    except OSError:
        pass
    raise IntegrationError(_("No MiixKey registered yet – first “1. Register”"))


def register_u2f(timeout: int = 90) -> int:
    """Run pamu2fcfg for the current user (touch on the device) and store the mapping."""
    if not shutil.which("pamu2fcfg"):
        raise IntegrationError(_("pamu2fcfg is not installed (sudo dnf install pamu2fcfg pam-u2f)"))
    user = getpass.getuser()
    r = _run(["pamu2fcfg", "-u", user, "-o", pam_origin(), "-i", pam_origin()], timeout=timeout,
             stdin=subprocess.DEVNULL)
    if r.returncode or not r.stdout.strip():
        msg = (r.stderr or r.stdout).strip()
        if "pin" in msg.lower():
            raise IntegrationError(_("The device asks for a PIN – please run in a terminal: pamu2fcfg -u {user} -o {pam_origin} -i {pam_origin} >> {u2f_keys}").format(user=user, pam_origin=pam_origin(), u2f_keys=U2F_KEYS))
        raise IntegrationError(msg.splitlines()[-1] if msg else _("Registration failed"))
    U2F_KEYS.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    old = U2F_KEYS.read_text(encoding="utf-8") if U2F_KEYS.exists() else ""
    tmp = U2F_KEYS.with_name(".u2f_keys.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)      # never world-readable
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(merge_mapping(old, user, r.stdout.strip()))
    os.replace(tmp, U2F_KEYS)
    return u2f_registered()


def pam_status() -> dict[str, str]:
    """Read-only status without root: parse /etc/pam.d/sudo and authselect."""
    out = {"sudo": "off", "system": "off"}
    try:
        for ln in Path("/etc/pam.d/sudo").read_text().splitlines():
            if "miixkey" in ln and "pam_u2f" in ln:
                out["sudo"] = "pin" if "pinverification=1" in ln else "on"
    except OSError:
        pass
    try:
        r = subprocess.run(["authselect", "current", "--raw"], capture_output=True, text=True, timeout=10)
        if "with-pam-u2f" in r.stdout.split():
            out["system"] = "on"
    except (OSError, subprocess.TimeoutExpired):
        out["system"] = _("unknown")
    return out


def pam_helper(*args: str) -> str:
    if not Path(HELPER).exists():
        raise IntegrationError(_("Helper program missing – please install the MiixKey package (./install.sh)"))
    if not shutil.which("pkexec"):
        raise IntegrationError(_("pkexec (polkit) is missing"))
    r = _run(["pkexec", HELPER, *args], timeout=180)
    if r.returncode == 126:
        raise IntegrationError(_("Cancelled (administrator password not confirmed)"))
    if r.returncode:
        raise IntegrationError((r.stderr or r.stdout).strip() or _("Error {r_returncode}").format(r_returncode=r.returncode))
    return r.stdout.strip()
