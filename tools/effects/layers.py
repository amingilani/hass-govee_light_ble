"""layers.py <library.json>: every effect's data, split into layers"""
import json, base64, sys
lib = json.load(open(sys.argv[1]))
def split(raw):
    n, i, out = raw[0], 1, []
    while i < len(raw):
        l = raw[i]
        out.append(raw[i:i + l]); i += l
        if i < len(raw): out.append(raw[i:i+1]); i += 1
    return n, out
for cat in lib["data"]["categories"]:
    for s in cat["scenes"]:
        for e in s["lightEffects"]:
            p = e.get("scenceParam")
            if not p: continue
            raw = base64.b64decode(p)
            n, parts = split(raw)
            print(f"== {s['sceneName']} type={s['sceneType']} code={e['sceneCode']} layers={n} len={len(raw)}")
            for part in parts:
                print("   ", part.hex(" "))
