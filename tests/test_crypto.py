"""crypto.py against frames captured from a real H3001.

The vectors come from homebridge-govee's lib/utils/ble-crypto.test.js. Run with
`python3 tests/test_crypto.py` (needs `cryptography`) or pytest.
"""

import importlib.util
import pathlib

_path = pathlib.Path(__file__).parent.parent / "custom_components/govee_light_ble/crypto.py"
_spec = importlib.util.spec_from_file_location("crypto", _path)
crypto = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(crypto)

HS_REQUEST = bytes.fromhex("e711010e02e79909b331d0601c9d370cfa8a05bc90a0ff9095c658d69f9c03c63a5f6d5d")
HS_RESPONSE = bytes.fromhex("e711004b42365199783477c70e12fd47c4b550a8f903b75415181afbe40044fd3ccccf0a5d5d878c04774f32d1de")
TX_IV_KEY = bytes.fromhex("636a4c22846bbcf8")
DEV_INFO = bytes.fromhex("48333030310f97dfc1c4fb")
DATA_FRAME = bytes.fromhex("00000001a99194e788ebeaf1d31d1600c05f61298b38e21dcfa0fdb0976cb57c9a10f11a")
DATA_PLAIN = bytes.fromhex("33090b010c0701fc000208ea07b85b6f6a0000c7")


def test_handshake_request_matches_capture():
    frame, _ = crypto.build_handshake(TX_IV_KEY, HS_REQUEST[3:15])
    assert frame == HS_REQUEST


def test_handshake_response_gives_device_info():
    _, dev_info = crypto.parse_handshake_response(HS_RESPONSE)
    assert dev_info == DEV_INFO
    assert dev_info[:5] == b"H3001"


def test_tampered_handshake_response_is_rejected():
    tampered = bytearray(HS_RESPONSE)
    tampered[20] ^= 0x01
    try:
        crypto.parse_handshake_response(bytes(tampered))
    except Exception:
        return
    raise AssertionError("a tampered reply verified")


def test_seal_matches_capture_and_counts_up():
    rx_iv_key, dev_info = crypto.parse_handshake_response(HS_RESPONSE)
    session = crypto.Session(TX_IV_KEY, rx_iv_key, dev_info)
    assert session.seal(DATA_PLAIN) == DATA_FRAME
    assert session.seal(DATA_PLAIN)[:4] == (2).to_bytes(4, "big")


def test_open_reverses_seal():
    sender = crypto.Session(TX_IV_KEY, TX_IV_KEY, DEV_INFO)
    receiver = crypto.Session(TX_IV_KEY, TX_IV_KEY, DEV_INFO)
    assert receiver.open(sender.seal(DATA_PLAIN)) == DATA_PLAIN


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok", name)
