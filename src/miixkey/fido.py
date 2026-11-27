"""FIDO2 management for the MiixKey: info, PIN retries, passkeys, PIN change.

Safety rules (the passkeys on a MiixKey cannot be recovered):
* There is deliberately NO authenticatorReset in this module.
* A PIN is only ever sent once per explicit user request; nothing retries.
* Before any PIN use the remaining retries are read; at <= MIN_RETRIES_FOR_USE
  the operation is refused so a mistyped PIN cannot lock the authenticator.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import limits
from .i18n import _

MIN_RETRIES_FOR_USE = 3


class FidoError(Exception):
    pass


@dataclass
class Info:
    path: str
    product: str
    versions: list[str]
    aaguid: str
    firmware_version: int | None
    options: dict
    min_pin_length: int
    pin_set: bool
    pin_retries: int | None
    transports: list[str] = field(default_factory=list)
    algorithms: list[int] = field(default_factory=list)


@dataclass
class Passkey:
    rp_id: str
    rp_name: str
    user_name: str
    user_display_name: str
    user_id: bytes
    credential_id: dict      # PublicKeyCredentialDescriptor as returned by the device
    cred_protect: int | None


@dataclass
class Inventory:
    existing: int
    remaining: int | None
    passkeys: list[Passkey]


def _imports():
    try:
        from fido2.ctap import CtapError
        from fido2.ctap2 import ClientPin, Ctap2, CredentialManagement
        from fido2.hid import CtapHidDevice
    except ImportError as exc:  # pragma: no cover
        raise FidoError(_("python3-fido2 is not installed")) from exc
    return CtapHidDevice, Ctap2, ClientPin, CredentialManagement, CtapError


def find_device():
    CtapHidDevice = _imports()[0]
    for dev in CtapHidDevice.list_devices():
        d = dev.descriptor
        if d.vid == limits.VENDOR_ID and d.pid in limits.PRODUCT_IDS:
            return dev
    raise FidoError(_("No MiixKey with FIDO interface found (normal mode active?)"))


def _translate(exc) -> FidoError:
    CtapError = _imports()[4]
    if isinstance(exc, CtapError):
        code = exc.code
        msgs = {
            CtapError.ERR.PIN_INVALID: _("Wrong PIN."),
            CtapError.ERR.PIN_AUTH_BLOCKED: _("Too many failed attempts in a row – unplug and replug the MiixKey before entering the PIN again."),
            CtapError.ERR.PIN_BLOCKED: _("PIN blocked. Unblocking is only possible with a reset that deletes all passkeys – this tool deliberately does not do that."),
            CtapError.ERR.PIN_NOT_SET: _("No FIDO PIN is set on the device."),
            CtapError.ERR.PIN_POLICY_VIOLATION: _("The new PIN does not meet the device's requirements."),
        }
        return FidoError(msgs.get(code, _("Device reports error {code_name_if_hasattr_cod}").format(code_name_if_hasattr_cod=code.name if hasattr(code, 'name') else code)))
    return FidoError(str(exc))


def info(dev=None) -> Info:
    _x, Ctap2, ClientPin, _x, _x = _imports()
    dev = dev or find_device()
    ctap = Ctap2(dev)
    i = ctap.info
    pin_set = bool(i.options.get("clientPin"))
    retries = None
    if pin_set:
        try:
            retries = ClientPin(ctap).get_pin_retries()[0]
        except Exception:
            retries = None
    return Info(
        path=str(dev.descriptor.path), product=dev.descriptor.product_name or "",
        versions=list(i.versions), aaguid=str(i.aaguid), firmware_version=i.firmware_version,
        options=dict(i.options), min_pin_length=i.min_pin_length or 4, pin_set=pin_set,
        pin_retries=retries, transports=list(i.transports or []),
        algorithms=[a.get("alg") for a in (i.algorithms or [])],
    )


def _guard(client_pin) -> int:
    retries = client_pin.get_pin_retries()[0]
    if retries <= MIN_RETRIES_FOR_USE:
        raise FidoError(_("Only {retries} PIN attempts left. For safety this tool sends no more PINs – please unlock directly on the device with the correct PIN.").format(retries=retries))
    return retries


def _cred_mgmt(pin: str, dev=None):
    _x, Ctap2, ClientPin, CredentialManagement, _x = _imports()
    dev = dev or find_device()
    ctap = Ctap2(dev)
    if not CredentialManagement.is_supported(ctap.info):
        raise FidoError(_("The device does not support passkey management"))
    cp = ClientPin(ctap)
    _guard(cp)
    try:
        token = cp.get_pin_token(pin, ClientPin.PERMISSION.CREDENTIAL_MGMT)
    except Exception as exc:
        raise _translate(exc) from exc
    return CredentialManagement(ctap, cp.protocol, token)


def list_passkeys(pin: str, dev=None) -> Inventory:
    cm = _cred_mgmt(pin, dev)
    R = type(cm).RESULT
    try:
        meta = cm.get_metadata()
        existing = meta.get(R.EXISTING_CRED_COUNT, 0)
        out: list[Passkey] = []
        if existing:
            for rp in cm.enumerate_rps():
                rp_ent = rp.get(R.RP, {})
                for c in cm.enumerate_creds(rp[R.RP_ID_HASH]):
                    user = c.get(R.USER, {})
                    out.append(Passkey(
                        rp_id=rp_ent.get("id", "?"), rp_name=rp_ent.get("name", ""),
                        user_name=user.get("name", ""), user_display_name=user.get("displayName", ""),
                        user_id=user.get("id", b""), credential_id=c[R.CREDENTIAL_ID],
                        cred_protect=c.get(R.CRED_PROTECT),
                    ))
        return Inventory(existing, meta.get(R.MAX_REMAINING_COUNT), out)
    except FidoError:
        raise
    except Exception as exc:
        raise _translate(exc) from exc


def inspect_ssh_credentials(pin: str, dev=None) -> list[dict]:
    """Structural description of resident SSH credentials (rp 'ssh:…') – no key material.

    Used to diagnose 'invalid format' errors of `ssh-keygen -K`.
    """
    cm = _cred_mgmt(pin, dev)
    R = type(cm).RESULT
    out = []
    try:
        for rp in cm.enumerate_rps():
            rp_id = rp.get(R.RP, {}).get("id", "?")
            for c in cm.enumerate_creds(rp[R.RP_ID_HASH]):
                pk = c.get(R.PUBLIC_KEY) or {}
                user = c.get(R.USER, {})
                cid = c.get(R.CREDENTIAL_ID, {})
                out.append({
                    "rp": rp_id if rp_id.startswith("ssh:") else _("(other website)"),
                    "ssh": rp_id.startswith("ssh:"),
                    "cose_keys": sorted(str(k) for k in pk),
                    "kty": pk.get(1), "alg": pk.get(3), "crv": pk.get(-1),
                    "x_len": len(pk.get(-2) or b""), "y_len": len(pk.get(-3) or b""),
                    "cred_id_len": len(cid.get("id", b"")), "user_id_len": len(user.get("id", b"") or b""),
                    "user_name": bool(user.get("name")), "cred_protect": c.get(R.CRED_PROTECT),
                    "large_blob_key": R.LARGE_BLOB_KEY in c,
                })
    except FidoError:
        raise
    except Exception as exc:
        raise _translate(exc) from exc
    return out


def delete_passkey(pin: str, passkey: Passkey, dev=None) -> None:
    """Delete exactly one passkey. Irreversible – callers must confirm first."""
    cm = _cred_mgmt(pin, dev)
    try:
        cm.delete_cred(passkey.credential_id)
    except Exception as exc:
        raise _translate(exc) from exc


def change_pin(old_pin: str, new_pin: str, dev=None) -> None:
    _x, Ctap2, ClientPin, _x, _x = _imports()
    dev = dev or find_device()
    ctap = Ctap2(dev)
    _check_new_pin(new_pin, ctap.info.min_pin_length or 4)
    cp = ClientPin(ctap)
    _guard(cp)
    try:
        cp.change_pin(old_pin, new_pin)
    except Exception as exc:
        raise _translate(exc) from exc


def set_pin(new_pin: str, dev=None) -> None:
    _x, Ctap2, ClientPin, _x, _x = _imports()
    dev = dev or find_device()
    ctap = Ctap2(dev)
    if ctap.info.options.get("clientPin"):
        raise FidoError(_("A PIN is already set – please use “Change PIN”"))
    _check_new_pin(new_pin, ctap.info.min_pin_length or 4)
    try:
        ClientPin(ctap).set_pin(new_pin)
    except Exception as exc:
        raise _translate(exc) from exc


def _check_new_pin(pin: str, min_len: int) -> None:
    if len(pin) < min_len:
        raise FidoError(_("The PIN must be at least {min_len} characters long").format(min_len=min_len))
    if len(pin.encode("utf-8")) > 63:
        raise FidoError(_("The PIN must not be longer than 63 bytes"))
