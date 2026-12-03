"""make.py <library> <template effect> <layer colours: hex,hex;hex,...> -> base64 param
Each layer keeps the template layer's settings; only its colours change"""
import json, base64, sys
lib = json.load(open(sys.argv[1]))
s = [s for c in lib["data"]["categories"] for s in c["scenes"] if s["sceneName"] == sys.argv[2]][0]
raw = base64.b64decode(s["lightEffects"][0]["scenceParam"])
layers, i = [], 1
while i < len(raw):
    l = raw[i]; layers.append(raw[i + 1:i + 1 + l]); i += 1 + l
out = bytearray([0])
specs = sys.argv[3].split(";")
for k, spec in enumerate(specs):
    lay = layers[min(k, len(layers) - 1)]
    n = lay[15]
    cols = bytes.fromhex("".join(spec.split(",")))
    body = lay[:15] + bytes([len(cols) // 3]) + cols + lay[16 + 3 * n:]
    out += bytes([len(body)]) + body
out[0] = len(specs)
print(base64.b64encode(bytes(out)).decode())
