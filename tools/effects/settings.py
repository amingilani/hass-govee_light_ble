"""settings.py <library.json> <effect,effect,...>: how often each value turns up at
each position of the layered effects' 15-byte settings, then the named
effects' layers"""
import json, base64, sys, collections
lib = json.load(open(sys.argv[1]))
rows = []
for cat in lib["data"]["categories"]:
    for s in cat["scenes"]:
        if s["sceneType"] != 2: continue
        for e in s["lightEffects"]:
            raw = base64.b64decode(e.get("scenceParam") or "")
            if not raw: continue
            i, k = 1, 0
            while i < len(raw):
                l = raw[i]; lay = raw[i+1:i+1+l]; i += 1 + l; k += 1
                hdr, n = lay[:15], lay[15]
                cols = lay[16:16+3*n]; tail = lay[16+3*n:]
                rows.append((s["sceneName"], k, hdr, n, tail))
print(len(rows), "layers in", len({r[0] for r in rows}), "effects")
for pos in range(15):
    c = collections.Counter(r[2][pos] for r in rows)
    print(f"byte {pos:2}: " + " ".join(f"{v:02x}x{n}" for v, n in c.most_common(10)))
c = collections.Counter(r[4].hex(" ") for r in rows); print("tails:", c.most_common(8))
names = sys.argv[2].split(",")
for r in rows:
    if r[0] in names: print(f"{r[0]:18} L{r[1]} {r[2].hex(' ')} | {r[3]} cols | {r[4].hex(' ')}")
