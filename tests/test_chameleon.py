import os
import struct
import threading

import pytest

from miixkey import chameleon as ch


def test_frame_layout_matches_reference():
    # GET_APP_VERSION (1000 = 0x03E8), no data – reference implementation produces this frame
    f = ch.make_frame(ch.CMD_GET_APP_VERSION)
    assert f[0] == 0x11 and f[1] == 0xEF
    assert f[2:8] == bytes([0x03, 0xE8, 0, 0, 0, 0])
    assert f[8] == ch.lrc(f[:8]) and f[-1] == ch.lrc(f[:-1])


def test_parse_with_garbage_and_partial():
    frame = ch.make_frame(1000, b"\x02\x01", status=ch.STATUS_SUCCESS)
    assert ch.parse_frame(frame[:5]) is None
    (cmd, status, data), used = ch.parse_frame(b"\x00\x99" + frame + b"\x11")
    assert (cmd, status, data, used) == (1000, ch.STATUS_SUCCESS, b"\x02\x01", 2 + len(frame))
    bad = bytearray(frame)
    bad[-1] ^= 1
    with pytest.raises(ch.ChameleonError):
        ch.parse_frame(bytes(bad))


def test_only_read_commands_allowed():
    p = ch.Port.__new__(ch.Port)
    with pytest.raises(ch.ChameleonError, match="lesende"):
        p.call(1003)  # SET_ACTIVE_SLOT


def test_read_status_against_fake_device(tmp_path):
    """Run the client against a pseudo-terminal that answers like a ChameleonUltra."""
    master, slave = os.openpty()
    answers = {
        ch.CMD_GET_APP_VERSION: b"\x02\x00",
        ch.CMD_GET_GIT_VERSION: b"v2.0.0-miixkey",
        ch.CMD_GET_DEVICE_MODE: b"\x00",
        ch.CMD_GET_ACTIVE_SLOT: b"\x01",
        ch.CMD_GET_SLOT_INFO: struct.pack("!HH", 1001, 100) + struct.pack("!HH", 0, 0) * 7,
        ch.CMD_GET_ENABLED_SLOTS: b"\x01\x01" + b"\x00\x00" * 7,
    }

    def device():
        buf = b""
        while True:
            try:
                buf += os.read(master, 4096)
            except OSError:
                return
            while (p := ch.parse_frame(buf)):
                (cmd, _, data), used = p
                buf = buf[used:]
                if cmd == ch.CMD_GET_SLOT_TAG_NICK:
                    payload = b"Buero" if data == b"\x00\x02" else b""
                    status = ch.STATUS_SUCCESS if payload else 0x60
                else:
                    payload, status = answers[cmd], ch.STATUS_SUCCESS
                os.write(master, ch.make_frame(cmd, payload, status))

    threading.Thread(target=device, daemon=True).start()
    st = ch.read_status(os.ttyname(slave))
    assert st.version == "2.0" and st.git == "v2.0.0-miixkey"
    assert st.reader_mode is False and st.active_slot == 1
    assert st.slots[0].hf_name == "MIFARE Classic 1K" and st.slots[0].lf_name == "EM410x"
    assert st.slots[0].hf_enabled and st.slots[0].hf_nick == "Buero"
    assert st.slots[1].hf_name == "–"
    os.close(master)


def test_nrf_version_from_git_string():
    assert ch.miixkey_nrf_version("v2.1.0-3-gb2bc252-dirty-MiixKey_v1.4.2") == "1.4.2"
    assert ch.miixkey_nrf_version("v2.1.0") is None
