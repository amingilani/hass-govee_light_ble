"""Govee lights over their LAN API (UDP), for models whose colours and bulbs
Bluetooth can't reach, such as the H70C5 string lights.

The light must have LAN Control switched on in the Govee app. It listens on
UDP 4003 for JSON commands; "ptReal" carries Govee's own 20-byte packets
(base64), so it can do what the app does:

- Segments: `33 05 15 01 R G B 00 00 00 00 00 <mask>`, one packet per colour,
  the mask a bit per segment (the H70C5 has 10 segments of 30 bulbs).
- Single bulbs: a "Finger sketch" picture, uploaded as a3 multi-packets and
  then shown with `33 05 0a 20 03`. The picture is
  `<effect> <speed> <brightness> <background r g b> <groups, 2 LE>`, then per
  colour `<bulbs, 2 LE> <r g b> <bulbs from 256 up, 2 LE> <bulbs below 256, a
  byte each> <the rest, 2 LE each>`. Bulbs count from 0 at the plug; bulbs
  in no group show the background.

The picture format and its framing were worked out by Gavin's ha-liday-show
(https://github.com/gdeboos/ha-liday-show, MIT, Copyright (c) 2026 Gavin),
from a decrypted capture of the Govee app. Pure functions, so they can be
tested without Home Assistant.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging

_LOGGER = logging.getLogger(__name__)

PORT = 4003
# Packets per ptReal message, and the gap between messages: larger messages
# were dropped (ha-liday-show's measurements)
PACKETS_PER_MESSAGE = 12
MESSAGE_GAP_S = 0.04
# Distinct colours per picture that ha-liday-show found to work
MAX_PICTURE_COLOURS = 24

# Picture header: the "Gradient" effect at speed 0 holds a picture still
_EFFECT_STILL = 0x0F
_PICTURE_KIND = 0x03
_SCENE_KIND = 0x02
_SHOW_PICTURE = bytes([0x33, 0x05, 0x0A, 0x20, 0x03])

RGB = tuple[int, int, int]


def ble_packet(data: bytes) -> bytes:
    """Govee's 20-byte packet: up to 19 bytes, zero-padded, then their XOR"""
    if len(data) > 19:
        raise ValueError(f"packet body is {len(data)} bytes, at most 19 fit")
    checksum = 0
    for byte in data:
        checksum ^= byte
    return bytes(data).ljust(19, b"\0") + bytes([checksum])


def multi_packets(raw: bytes, kind: int) -> list[bytes]:
    """raw split into a3 packets: `a3 00 01 <count> <kind>` and 14 bytes,
    then `a3 <n>` and 17 bytes each, the last numbered ff"""
    data = bytearray([0xA3, 0x00, 0x01, 0x00, kind])
    lines, last = 0, 1
    for byte in raw:
        if len(data) % 19 == 0:
            lines += 1
            data.append(0xA3)
            last = len(data)
            data.append(lines)
        data.append(byte)
    data[last] = 0xFF
    data[3] = lines + 1
    return [ble_packet(data[i : i + 19]) for i in range(0, len(data), 19)]


def segment_packets(colors: list[RGB], segments: int) -> list[bytes]:
    """One packet per colour, setting the segments it covers. The colours
    repeat along the light, so two colours alternate"""
    if not 1 <= segments <= 56:
        raise ValueError("segments must be 1 to 56")
    masks: dict[RGB, int] = {}
    for segment in range(segments):
        color = tuple(colors[segment % len(colors)])
        masks[color] = masks.get(color, 0) | 1 << segment
    return [
        ble_packet(bytes([0x33, 0x05, 0x15, 0x01, *color, 0, 0, 0, 0, 0]) + mask.to_bytes(7, "little"))
        for color, mask in masks.items()
    ]


def picture(groups: dict[RGB, list[int]], background: RGB = (0, 0, 0), brightness: int = 100) -> bytes:
    """A still picture: each colour with the bulbs it lights"""
    out = bytearray([_EFFECT_STILL, 0, brightness, *background]) + len(groups).to_bytes(2, "little")
    for color, bulbs in groups.items():
        high = [b for b in bulbs if b > 255]
        out += len(bulbs).to_bytes(2, "little") + bytes(color) + len(high).to_bytes(2, "little")
        out += bytes(b for b in bulbs if b <= 255)
        out += b"".join(b.to_bytes(2, "little") for b in high)
    return bytes(out)


def bulb_groups(colors: list[RGB | None], background: RGB = (0, 0, 0)) -> dict[RGB, list[int]]:
    """Bulb i's colour is colors[i]; bulbs that are None, or the background,
    are left out (they show the background)"""
    groups: dict[RGB, list[int]] = {}
    for bulb, color in enumerate(colors):
        if color is None or tuple(color) == tuple(background):
            continue
        groups.setdefault(tuple(color), []).append(bulb)
    if len(groups) > MAX_PICTURE_COLOURS:
        raise ValueError(f"{len(groups)} colours in one picture; at most {MAX_PICTURE_COLOURS}")
    return groups


def picture_packets(groups: dict[RGB, list[int]], background: RGB = (0, 0, 0), brightness: int = 100) -> list[bytes]:
    """Everything to send for a picture: its upload, then the show command"""
    return multi_packets(picture(groups, background, brightness), _PICTURE_KIND) + [ble_packet(_SHOW_PICTURE)]


def scene_packets(code: int, param: bytes = b"") -> list[bytes]:
    """One of the app's effects (scenes), as the app sends it: the effect's
    data from Govee's effect library (`scenceParam`), if it has any, then
    `33 05 04` and its code. See tools/effects"""
    if not 0 <= code <= 0xFFFF:
        raise ValueError("code must be 0 to 65535")
    packets = multi_packets(param, _SCENE_KIND) if param else []
    return packets + [ble_packet(bytes([0x33, 0x05, 0x04, code & 0xFF, code >> 8]))]


def messages(packets: list[bytes]) -> list[bytes]:
    """The packets as ptReal messages, a few packets each"""
    return [
        json.dumps(
            {"msg": {"cmd": "ptReal", "data": {"command": [base64.b64encode(p).decode() for p in packets[i : i + PACKETS_PER_MESSAGE]]}}},
            separators=(",", ":"),
        ).encode()
        for i in range(0, len(packets), PACKETS_PER_MESSAGE)
    ]


async def send(host: str, packets: list[bytes]) -> None:
    """Send packets to a light's LAN API. UDP, so nothing confirms they
    arrived"""
    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(asyncio.DatagramProtocol, remote_addr=(host, PORT))
    try:
        for i, message in enumerate(messages(packets)):
            if i:
                await asyncio.sleep(MESSAGE_GAP_S)
            transport.sendto(message)
    finally:
        transport.close()
    _LOGGER.debug("Sent %d packets to %s", len(packets), host)
