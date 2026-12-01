"""SSH with the MiixKey: FIDO2 (ed25519-sk) and OpenPGP authentication key via gpg-agent.

Principles:
* Never overwrite existing keys; never replace the user's ssh-agent globally.
* PINs are asked by OpenSSH/GnuPG themselves (ksshaskpass / pinentry), never by this tool.
* ~/.ssh/config is only changed on request, inside a marked block, with a backup.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from .i18n import _

BLOCK_BEGIN = "# >>> miixkey (verwaltet von miixkey-linux, bitte nicht von Hand ändern)"
BLOCK_END = "# <<< miixkey"
SK_TYPES = ("sk-ssh-ed25519@openssh.com", "sk-ecdsa-sha2-nistp256@openssh.com")
ASKPASS_CANDIDATES = ("/usr/bin/ksshaskpass", "/usr/libexec/openssh/ssh-askpass", "/usr/bin/ssh-askpass")


class SshError(Exception):
    pass


def ssh_dir() -> Path:
    return Path.home() / ".ssh"


@dataclass
class PublicKey:
    path: Path | None
    type: str
    blob: str
    comment: str

    @property
    def line(self) -> str:
        return f"{self.type} {self.blob} {self.comment}".strip()

    @property
    def is_fido(self) -> bool:
        return self.type in SK_TYPES


def parse_pubkey(line: str, path: Path | None = None) -> PublicKey | None:
    parts = line.strip().split(None, 2)
    if len(parts) < 2 or not parts[0].startswith(("ssh-", "sk-", "ecdsa-")):
        return None
    return PublicKey(path, parts[0], parts[1], parts[2] if len(parts) > 2 else "")


def fido_keys(directory: Path | None = None) -> list[PublicKey]:
    out = []
    for p in sorted((directory or ssh_dir()).glob("*.pub")):
        try:
            pk = parse_pubkey(p.read_text(encoding="utf-8", errors="replace").splitlines()[0], p)
        except (OSError, IndexError):
            continue
        if pk and pk.is_fido:
            out.append(pk)
    return out


def askpass_env() -> dict[str, str]:
    env = dict(os.environ)
    for cand in ASKPASS_CANDIDATES:
        if Path(cand).exists():
            env["SSH_ASKPASS"] = cand
            env["SSH_ASKPASS_REQUIRE"] = "force"
            break
    env.setdefault("DISPLAY", os.environ.get("DISPLAY", ":0"))
    return env


def default_fido_path() -> Path:
    """id_ed25519_sk is tried by OpenSSH automatically – use it if still free."""
    p = ssh_dir() / "id_ed25519_sk"
    if not p.exists() and not p.with_suffix(".pub").exists():
        return p
    n = 2
    while (ssh_dir() / f"id_ed25519_sk_miixkey{n}").exists():
        n += 1
    return ssh_dir() / f"id_ed25519_sk_miixkey{n}"


def generate_fido_key(path: Path, comment: str, application: str = "ssh:miixkey",
                      verify_required: bool = False, timeout: int = 120) -> PublicKey:
    """Create a resident ed25519-sk key on the active MiixKey card (PIN via askpass, touch on device)."""
    if path.exists() or path.with_suffix(path.suffix + ".pub").exists():
        raise SshError(_("{path} already exists – nothing is overwritten").format(path=path))
    if not re.fullmatch(r"ssh:[A-Za-z0-9._-]{0,64}", application):
        raise SshError(_("Application name must start with 'ssh:' and may only contain letters, digits, . _ -"))
    preflight(for_import=False)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    cmd = ["ssh-keygen", "-t", "ed25519-sk", "-O", "resident", "-O", f"application={application}",
           "-N", "", "-C", comment, "-f", str(path)]
    if verify_required:
        cmd[3:3] = ["-O", "verify-required"]
    r = subprocess.run(cmd, env=askpass_env(), capture_output=True, text=True, timeout=timeout,
                       stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise SshError(_explain(r.stderr or r.stdout))
    pub = Path(str(path) + ".pub")
    pk = parse_pubkey(pub.read_text(encoding="utf-8"), pub)
    if not pk:
        raise SshError(_("Public key could not be read"))
    return pk


WRONG_CARD = (_("No FIDO PIN is set on the card selected on the device – there can be no SSH key on it. On the MiixKey select the card on which the key was created (Smart Card → Select Card)."))


def preflight(for_import: bool) -> None:
    """Check the active card before calling ssh-keygen (whose errors are misleading on an empty card)."""
    try:
        from . import fido
        info = fido.info()
    except Exception as exc:
        raise SshError(_("MiixKey not reachable (normal mode active?): {exc}").format(exc=exc)) from exc
    if not info.pin_set:
        if for_import:
            raise SshError(WRONG_CARD)
        raise SshError(_("No FIDO PIN is set on the selected card yet. Please set a PIN first (page “Passkeys” → PIN, or with the first passkey in the browser) – or select the card you use every day."))
    if info.pin_retries is not None and info.pin_retries <= 3:
        raise SshError(_("Only {info_pin_retries} FIDO PIN attempts left – please unlock on the device with the correct PIN first.").format(info_pin_retries=info.pin_retries))


def import_resident_keys(target: Path | None = None, timeout: int = 120) -> list[Path]:
    """`ssh-keygen -K`: fetch the key handles of resident keys from the device into a fresh folder."""
    preflight(for_import=True)
    target = target or ssh_dir() / f"miixkey-import-{time.strftime('%Y%m%d-%H%M%S')}"
    target.mkdir(mode=0o700, parents=True, exist_ok=False)
    r = subprocess.run(["ssh-keygen", "-K", "-N", ""], cwd=target, env=askpass_env(), capture_output=True,
                       text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    files = sorted(target.iterdir())
    if r.returncode != 0 and not files:
        target.rmdir()
        raise SshError(_explain(r.stderr or r.stdout))
    return files


def _explain(msg: str) -> str:
    m = msg.strip()
    low = m.lower()
    if "invalid format" in low or "no keys to download" in low or "no resident keys" in low:
        return (_("No SSH keys found on the selected card – probably the wrong card is selected on the device (Smart Card → Select Card). (OpenSSH: ") + m.splitlines()[-1] + ")")
    if "pin" in low and ("incorrect" in low or "invalid" in low):
        return _("Wrong FIDO PIN. Please do not guess repeatedly – after several failed attempts FIDO gets blocked.")
    if "device not found" in low or "no fido" in low or "unable to" in low and "authenticator" in low:
        return _("No FIDO device found – MiixKey in normal mode and unlocked?")
    if "timeout" in low or "user presence" in low:
        return _("No confirmation on the device (timeout).")
    return m.splitlines()[-1] if m else _("unknown error")


# ------------------------------------------------------------------ OpenPGP / gpg-agent
def card_auth_fingerprint() -> str | None:
    """Fingerprint of the OpenPGP authentication key on the card, via gpg (None if empty)."""
    try:
        r = subprocess.run(["gpg", "--card-status", "--with-colons"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in r.stdout.splitlines():
        if line.startswith("fpr:"):
            parts = line.split(":")
            return parts[3] if len(parts) > 3 and parts[3] else None
    return None


def gpg_agent_socket() -> str:
    r = subprocess.run(["gpgconf", "--list-dirs", "agent-ssh-socket"], capture_output=True, text=True, timeout=10)
    return r.stdout.strip()


def gnupg_home() -> Path:
    return Path(os.environ.get("GNUPGHOME") or Path.home() / ".gnupg")


def gpg_ssh_enabled() -> bool:
    conf = gnupg_home() / "gpg-agent.conf"
    try:
        return any(line.strip() == "enable-ssh-support" for line in conf.read_text().splitlines())
    except OSError:
        return False


def enable_gpg_ssh() -> None:
    home = gnupg_home()
    home.mkdir(mode=0o700, exist_ok=True)
    conf = home / "gpg-agent.conf"
    if not gpg_ssh_enabled():
        with open(conf, "a", encoding="utf-8") as fh:
            fh.write("\n# added by miixkey-linux: SSH with the OpenPGP authentication key\nenable-ssh-support\n")
    subprocess.run(["gpgconf", "--reload", "gpg-agent"], capture_output=True, timeout=10)
    subprocess.run(["gpg-connect-agent", "updatestartuptty", "/bye"], capture_output=True, timeout=10)


def gpg_ssh_keys() -> list[PublicKey]:
    """Keys gpg-agent offers over its SSH socket (card keys appear as 'cardno:…')."""
    env = dict(os.environ, SSH_AUTH_SOCK=gpg_agent_socket())
    r = subprocess.run(["ssh-add", "-L"], env=env, capture_output=True, text=True, timeout=20)
    return [pk for pk in (parse_pubkey(line) for line in r.stdout.splitlines()) if pk]


# ------------------------------------------------------------------ ~/.ssh/config block
def read_block(config_text: str) -> list[str]:
    """Host patterns currently routed to gpg-agent by our block."""
    m = re.search(re.escape(BLOCK_BEGIN) + r"\n(.*?)" + re.escape(BLOCK_END), config_text, re.S)
    if not m:
        return []
    hosts = re.search(r"(?m)^Host\s+(.+)$", m.group(1))
    return hosts.group(1).split() if hosts else []


def render_block(hosts: list[str]) -> str:
    if not hosts:
        return ""
    return (_("{block_begin}\n# OpenPGP authentication key of the MiixKey via gpg-agent\nHost {join_hosts}\n    IdentityAgent ${{XDG_RUNTIME_DIR}}/gnupg/S.gpg-agent.ssh\n# back to the global scope so that following settings apply to all hosts again\nMatch all\n{block_end}\n").format(block_begin=BLOCK_BEGIN, join_hosts=' '.join(hosts), block_end=BLOCK_END))


def apply_block(config_text: str, hosts: list[str]) -> str:
    """Insert/replace/remove our block. It goes first so it wins over later 'Host *' sections."""
    pattern = re.compile(re.escape(BLOCK_BEGIN) + r".*?" + re.escape(BLOCK_END) + r"\n?", re.S)
    rest = pattern.sub("", config_text).lstrip("\n")
    block = render_block(hosts)
    return (block + ("\n" if block and rest else "") + rest) if block else rest


def validate_hosts(text: str) -> list[str]:
    if any(c in text for c in "\r\n\t\0"):
        raise SshError(_("Host patterns must not contain line breaks"))
    hosts = text.replace(",", " ").split()
    for h in hosts:
        if not re.fullmatch(r"[A-Za-z0-9.*?!_\-\[\]:@]+", h):
            raise SshError(_("Invalid host pattern: {h}").format(h=h))
    return hosts


def write_config_hosts(hosts: list[str], config: Path | None = None) -> Path | None:
    """Write the block; returns the backup path (if the file existed)."""
    config = (config or ssh_dir() / "config")
    if config.is_symlink():
        config = config.resolve()            # update the real file, keep the symlink
    config.parent.mkdir(mode=0o700, exist_ok=True)
    old = config.read_text(encoding="utf-8") if config.exists() else ""
    new = apply_block(old, hosts)
    if new == old:
        return None
    backup = None
    if config.exists():
        backup = config.with_name(f"config.miixkey-{time.strftime('%Y%m%d-%H%M%S')}.bak")
        shutil.copy2(config, backup)
    tmp = config.with_name(".config.miixkey.tmp")
    tmp.write_text(new, encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, config)
    return backup
