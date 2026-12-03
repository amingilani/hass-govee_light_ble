"""status.py <host> <seconds> <interval>: poll devStatus, print each reply"""
import json, socket, sys, time
host, secs, gap = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
rx.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
rx.bind(("", 4002)); rx.settimeout(gap)
tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
msg = json.dumps({"msg": {"cmd": "devStatus", "data": {}}}).encode()
t0 = time.time()
while time.time() - t0 < secs:
    tx.sendto(msg, (host, 4003))
    try:
        data, _ = rx.recvfrom(4096)
        d = json.loads(data)["msg"]["data"]
        print(f"{time.time() - t0:5.1f}s", json.dumps(d, separators=(",", ":")), flush=True)
    except socket.timeout:
        print(f"{time.time() - t0:5.1f}s no reply", flush=True)
    time.sleep(gap)
