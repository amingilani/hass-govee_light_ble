"""The encrypted Bluetooth transport newer Govee lights (the H3001) require.

They silently ignore plain frames: every 20-byte Govee frame has to be wrapped
in AES-128-GCM, after a handshake on each new connection. Ported from
homebridge-govee's lib/utils/ble-crypto.js (homebridge-plugins/homebridge-govee
#1328), which was worked out from an H3001's traffic.

Wire format on ...2b11 (write) and ...2b10 (notify):

  handshake request   e7 11 01 | iv(12) | tagLen(1) | GCM{ txIvKey(8) }
                      AAD = frame[0..15]                key = KEY_HANDSHAKE
  handshake response  e7 11 00 | iv(12) |            GCM{ rxIvKey(8) ++ devInfo(11) }
                      AAD = frame[0..14]                key = KEY_HANDSHAKE
  deviceKey           AES-128-ECB(KEY_DEVICE, devInfo ++ 00*5)
  data frame          counter(4, big endian) | GCM{ 20-byte frame } | tag(12)
                      nonce = ivKey(8) ++ counter(4), AAD = counter(4)

devInfo is the SKU in ASCII ("H3001") then the MAC in reverse byte order. The
keys are the same for every device, so no Govee account is involved. Counters
start at 1 on each connection.
"""

import os

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

KEY_HANDSHAKE = bytes.fromhex("fc03783c7c42cb83e202a1643648aff6")
KEY_DEVICE = bytes.fromhex("ae028b630bae6ecc4bff1b249e22f955")
TAG_LEN = 12

# Models that need this transport
ENCRYPTED_MODELS = frozenset({"H3001"})


def _seal(key: bytes, iv: bytes, aad: bytes, plaintext: bytes) -> bytes:
    enc = Cipher(algorithms.AES(key), modes.GCM(iv)).encryptor()
    enc.authenticate_additional_data(aad)
    out = enc.update(plaintext) + enc.finalize()
    # A truncated GCM tag is the full tag's leading bytes
    return out + enc.tag[:TAG_LEN]


def _open(key: bytes, iv: bytes, aad: bytes, blob: bytes) -> bytes:
    """Decrypt and verify; raises cryptography.exceptions.InvalidTag."""
    dec = Cipher(
        algorithms.AES(key), modes.GCM(iv, blob[-TAG_LEN:], min_tag_length=TAG_LEN)
    ).decryptor()
    dec.authenticate_additional_data(aad)
    return dec.update(blob[:-TAG_LEN]) + dec.finalize()


def is_handshake_frame(data: bytes) -> bool:
    return len(data) >= 3 and data[0] == 0xE7 and data[1] == 0x11


def build_handshake(tx_iv_key: bytes | None = None, iv: bytes | None = None) -> tuple[bytes, bytes]:
    """The frame to write first on a new connection, and the txIvKey to keep."""
    tx_iv_key = tx_iv_key or os.urandom(8)
    iv = iv or os.urandom(12)
    head = bytes([0xE7, 0x11, 0x01]) + iv + bytes([TAG_LEN])
    return head + _seal(KEY_HANDSHAKE, iv, head, tx_iv_key), tx_iv_key


def parse_handshake_response(frame: bytes) -> tuple[bytes, bytes]:
    """The light's reply: (rxIvKey, devInfo). Raises if it doesn't verify."""
    if not is_handshake_frame(frame):
        raise ValueError(f"not a handshake reply: {frame[:4].hex()}")
    if frame[2] != 0x00:
        raise ValueError(f"handshake rejected, status 0x{frame[2]:02x}")
    blob = _open(KEY_HANDSHAKE, frame[3:15], frame[:15], frame[15:])
    if len(blob) != 19:
        raise ValueError(f"expected a 19-byte handshake blob, got {len(blob)}")
    return blob[:8], blob[8:19]


def _device_key(dev_info: bytes) -> bytes:
    enc = Cipher(algorithms.AES(KEY_DEVICE), modes.ECB()).encryptor()
    return enc.update(dev_info.ljust(16, b"\0")) + enc.finalize()


class Session:
    """One connection's keys and counters."""

    def __init__(self, tx_iv_key: bytes, rx_iv_key: bytes, dev_info: bytes):
        self._tx_iv_key = tx_iv_key
        self._rx_iv_key = rx_iv_key
        self._key = _device_key(dev_info)
        self._tx_counter = 1

    def seal(self, frame: bytes) -> bytes:
        ctr = self._tx_counter.to_bytes(4, "big")
        self._tx_counter += 1
        return ctr + _seal(self._key, self._tx_iv_key + ctr, ctr, frame)

    def open(self, data: bytes) -> bytes:
        """A frame from the light. Assumed to mirror seal with rxIvKey (not
        confirmed on the wire); raises if it doesn't verify."""
        ctr = data[:4]
        return _open(self._key, self._rx_iv_key + ctr, ctr, data[4:])
