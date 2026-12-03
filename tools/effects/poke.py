"""poke.py <base64 param> <layer> <byte>=<hex>... -> base64 param, settings bytes changed"""
import base64, sys
raw = bytearray(base64.b64decode(sys.argv[1]))
i, k, starts = 1, 0, []
while i < len(raw):
    starts.append(i + 1); i += 1 + raw[i]
layer = int(sys.argv[2])
for kv in sys.argv[3:]:
    b, v = kv.split("=")
    raw[starts[layer - 1] + int(b)] = int(v, 16)
print(base64.b64encode(bytes(raw)).decode())
