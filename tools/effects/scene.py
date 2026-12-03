"""Play a Govee effect over the LAN API: scene.py <host> <code> [base64 param]"""
import asyncio, base64, sys
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2] / "custom_components/govee_light_ble"))
import lan

host, code = sys.argv[1], int(sys.argv[2])

packets = lan.scene_packets(code, base64.b64decode(sys.argv[3]) if len(sys.argv) > 3 else b"")
for p in packets:
    print(p.hex(" "))
asyncio.run(lan.send(host, packets))
