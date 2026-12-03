# Govee effects over the LAN API (H70C5): notes and tools

Work in progress: what's known about playing the Govee app's effects (its
"scenes") on a light over its LAN API, so they run on the light itself
rather than as pictures sent from Home Assistant (`lan_set_bulbs`, which
the light takes only about 4 of a second, so fades show as steps).

Worked out on an H70C5 (Christmas String Lights 2, 300 bulbs) in December
2026, with LAN Control on in the Govee app.

## The effect library

The app downloads each model's effects from Govee, and each effect carries
the exact data it sends the light. `fetch.sh H70C5` saves it as
`H70C5.json` (left out of git: it's Govee's). Only the model name is sent;
nothing about an account.

`.data.categories[].scenes[]` has `sceneName`, `sceneType` and
`lightEffects[]`, each with `sceneCode` and, for most, `scenceParam`
(base64; Govee's spelling). The H70C5 has 154 effects in 7 categories
(Natural, Festival, Funny, Life, Emotion, Relaxation, Zootopia 2).

## Playing an effect

`scene.py <host> <sceneCode> [scenceParam]` plays one, as the app does (in
Home Assistant, the `govee_light_ble.lan_set_scene` action does the same):

1. The param, if any, as a3 multi-packets of kind `02` (`lan.multi_packets`)
2. `33 05 04 <code low> <code high>`

all sent as ptReal over UDP 4003 (`lan.send`). Both kinds below work this
way on the H70C5, with no Govee servers involved:

- `sceneType` 0, no param: built in, by code alone. Twinkle (8) flashes
  through colours; Breathe is 10.
- `sceneType` 2, a param of layers: Classic Christmas, Christmas Tree,
  Meditation and 79 more. Played on the light, so they're smooth.
- `sceneType` 5 (the "B" effects): a different, shorter format, not yet
  tried.

## The layered format (`sceneType` 2)

`layers.py` splits every effect; `settings.py` counts each settings byte.

```
<layer count>
per layer: <length of the rest> <15 settings bytes> <colour count n>
           <n colours, RGB> <a tail, mostly 7 bytes>
```

Classic Christmas, for example:

```
03
29 | 00 02 ff 19 00 01 ff 72 01 fe 14 14 01 00 14 | 06 | ff7f00 ffd692 ffffff 498a00 ff4f00 d11f00 | 00 00 80 00 00 80 03
20 | 00 02 ff 19 00 01 ff 65 03 fe 14 14 03 00 14 | 03 | ff7f00 ffd692 ff4f00 | 00 00 80 02 00 f9 02
1a | 00 00 00 01 00 01 3e 3e 00 00 14 14 03 00 14 | 01 | ff7f00 | 00 00 80 02 00 f9 01
```

`make.py <library> <template effect> "<colours>;<colours>"` rebuilds an
effect's layers with other colours (each layer keeps its template's
settings); `poke.py <param> <layer> <byte>=<hex>` changes one setting.

### What's known

- **Colour lists are stepped through by the light, and smooth fades come
  from many in-between shades in the list.** Meditation's layer is
  `0000ff 000096 000032 00000a 000032 000096`, a blue fading out and back,
  and looks very smooth. Winter Twilight has a layer of 201 colours.
- **Layers are stacked and blended on the same bulbs.** Meditation's two
  layers with red→gold and green→white swapped in showed as pale green and
  yellow, never red. One layer showed its colours true.
- **Settings byte 3 is the kind of motion.** With Meditation's `06`, the
  whole string is one colour at a time, stepping through the list slowly
  (one 48-colour list took a long time to go round).
- **Bytes 6 and 7 are probably a brightness range** (top and bottom of a
  breath), not speed: Meditation has `ff 32` and `cc 66`. Lowering byte 7
  to `05` and then `01` looked faster at first, but made the colours dip
  towards black ("out of whack"), which a wider breath would do.

### Not known yet

- Speed. Likeliest: bytes 10 and 11 (`14 14`, 20, in most layers) or byte
  14 (`14`). Candy Cane has a speed slider in the app (`speedInfo.supSpeed`),
  so a capture of the app while moving it would show which.
- A kind of motion where each bulb has its own colour (needed for a
  twinkle): the Christmas effects use `19` and `01`, among others.
- The tail bytes, and the separator-like last byte of each layer.
- The `sceneType` 5 format.

## Reading the light back

`status.py <host> <seconds> <interval>` polls `devStatus` (replies come to
UDP 4002, which the sender's firewall must let in). While an effect plays
it reports one fixed colour, left from before; there's no way to read an
effect's colours, or any bulb's, back.
