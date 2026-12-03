"""lan.py against packets known to work on a real H70C5.

The picture vector is ha-liday-show's test_pixel_packets_match_test_k
(https://github.com/gdeboos/ha-liday-show, MIT), the message that held still
on the light. Run with `python3 tests/test_lan.py` or pytest.
"""

import importlib.util
import json
import base64
import pathlib

_path = pathlib.Path(__file__).parent.parent / "custom_components/govee_light_ble/lan.py"
_spec = importlib.util.spec_from_file_location("lan", _path)
lan = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lan)

FIVE_BLOCKS = [
    "a3 00 01 06 03 0f 00 64 00 00 00 05 00 08 00 ff 00 00 00 3e",
    "a3 01 00 00 01 02 03 04 05 06 07 08 00 00 ff 00 00 00 0a 5f",
    "a3 02 0b 0c 0d 0e 0f 10 11 08 00 00 00 ff 00 00 14 15 16 4b",
    "a3 03 17 18 19 1a 1b 08 00 ff ff 00 00 00 1e 1f 20 21 22 9d",
    "a3 04 23 24 25 08 00 ff ff ff 00 00 28 29 2a 2b 2c 2d 2e 5d",
    "a3 ff 2f 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 73",
    "33 05 0a 20 03 00 00 00 00 00 00 00 00 00 00 00 00 00 00 1f",
]


def test_picture_matches_five_blocks():
    groups = {
        (255, 0, 0): list(range(0, 8)),
        (0, 255, 0): list(range(10, 18)),
        (0, 0, 255): list(range(20, 28)),
        (255, 255, 0): list(range(30, 38)),
        (255, 255, 255): list(range(40, 48)),
    }
    expected = [bytes.fromhex(p.replace(" ", "")) for p in FIVE_BLOCKS]
    assert lan.picture_packets(groups) == expected


def test_bulbs_past_255_take_two_bytes():
    raw = lan.picture({(255, 0, 0): [0, 299]})
    # header (8), count, colour, high count, bulb 0, bulb 299 little-endian
    assert raw[8:] == bytes([2, 0, 255, 0, 0, 1, 0, 0]) + (299).to_bytes(2, "little")


def test_bulb_groups_leave_out_background_and_none():
    colors = [(255, 0, 0), None, (0, 0, 0), (255, 0, 0), (0, 255, 0)]
    assert lan.bulb_groups(colors) == {(255, 0, 0): [0, 3], (0, 255, 0): [4]}


def test_segments_alternate_and_set_masks():
    red, green = lan.segment_packets([(255, 0, 0), (0, 255, 0)], 10)
    assert red == lan.ble_packet(bytes([0x33, 0x05, 0x15, 0x01, 255, 0, 0, 0, 0, 0, 0, 0, 0b01010101, 0b01]))
    assert green[12:14] == bytes([0b10101010, 0b10])


def test_messages_hold_at_most_twelve_packets():
    packets = [lan.ble_packet(bytes([0x33, i])) for i in range(25)]
    sent = [json.loads(m)["msg"]["data"]["command"] for m in lan.messages(packets)]
    assert [len(s) for s in sent] == [12, 12, 1]
    assert base64.b64decode(sent[2][0]) == packets[24]


# Govee's built-in Rainbow, and Classic Christmas with its data from the
# effect library: both played this way on a real H70C5
CLASSIC_CHRISTMAS = "AykAAv8ZAAH/cgH+FBQBABQG/38A/9aS////SYoA/08A0R8AAACAAACAAyAAAv8ZAAH/ZQP+FBQDABQD/38A/9aS/08AAACAAgD5AhoAAAABAAE+PgAAFBQDABQB/38AAACAAgD5AQ=="


def test_scene_by_code_alone():
    assert lan.scene_packets(22) == [bytes.fromhex("330504160000000000000000000000000000" "0024")]


def test_scene_with_its_data():
    packets = lan.scene_packets(34034, base64.b64decode(CLASSIC_CHRISTMAS))
    assert len(packets) == 8
    assert packets[0] == bytes.fromhex("a3 00 01 07 02 03 29 00 02 ff 19 00 01 ff 72 01 fe 14 14 1a".replace(" ", ""))
    assert packets[6] == bytes.fromhex("a3 ff 02 00 f9 01 00 00 00 00 00 00 00 00 00 00 00 00 00 a6".replace(" ", ""))
    assert packets[7] == bytes.fromhex("33 05 04 f2 84 00 00 00 00 00 00 00 00 00 00 00 00 00 00 44".replace(" ", ""))


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok", name)
