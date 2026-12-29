# Shooting

## A whole session

```bash
astro run --preset tracked300 --name orion --preview --stack
```

The script waits for you before each stage. Press Enter to start, `s` to skip or `q` to finish there.

1. **Lights:** aim and focus by hand, with the lens cap off.
2. **Darks:** lens cap on, without touching the focus.
3. **Bias:** lens cap still on. Later sessions can reuse these.
4. **Flats:** cover the lens with something plain and evenly lit, such as a white T-shirt facing the sky. Don't touch the focus or aperture.
5. **Downloads:** keep the camera on and nearby until the rest have arrived.
6. **Stacking**, if you gave `--stack`.

Take the darks straight after the lights, outdoors, so that the sensor is at the same temperature.

If the camera is on autofocus, the script pauses after the first light and asks you to switch to manual focus. That first picture isn't used.

## Stopping and carrying on

Ctrl+C ends the current stage and keeps what was taken. If the camera disappears, the script waits up to 5 minutes for it to come back. After anything longer, such as a flat battery, carry on with:

```bash
astro run --resume
```

It takes and downloads only what is missing.

## Presets

A preset holds the settings for a kind of session:

| Preset | For | Seconds | ISO | Aperture | Lights | Darks | Flats | Bias |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `untracked` | 12mm on a tripod | 8 | 3200 | 2.0 | 30 | 10 | 15 | 15 |
| `tracked12` | 12mm on a tracker | 60 | 800 | 2.8 | 20 | 10 | 15 | 15 |
| `tracked300` | 300mm on a tracker | 30 | 1600 | 4.0 | 30 | 10 | 15 | 15 |

They are kept in `presets.txt` in the photo folder. Edit that file to change them or add your own. Deleting it brings the originals back.

For a lens with its own aperture ring, leave out the `aperture` line:

```
[samyang135]
note = Samyang 135mm on the tracker, ring at f/2.8
seconds = 30
iso = 800
frames = 40
darks = 10
flats = 15
bias = 15
```

`--seconds`, `--iso`, `--aperture` and `--frames` override a preset for one session. Exposures can be 1 to 60 seconds.

## The live preview

`--preview` keeps a rough stack of the lights so far in `live.jpg`, in the session's folder. It works in the background and never holds up the shooting.

- It says how wide the stars are. If that number rises, the focus is drifting or the stars are trailing.
- It warns when a light can't be lined up, which usually means cloud, dew, focus or a knocked tripod.
- It says where the camera is pointing, if Astrometry.net is installed.

## One kind of frame at a time

```bash
astro shoot --preset tracked300 --frames 20 --name orion
astro shoot --darks
astro shoot --bias
astro shoot --flats
```

The first line starts a new session. The others add to it, taking 15 frames unless you give `--frames`. Darks use the same settings as the lights.

To add more lights to the latest session:

```bash
astro shoot --preset tracked300 --frames 20 --add
```

## Where the photos go

Everything is kept in `~/om5astro` on a laptop, or `/sdcard/om5astro` on a phone. Moving that folder from one to the other moves your presets and sessions.

```
om5astro/
  presets.txt
  2026-12-26_2224_orion/
    lights/  darks/  flats/  bias/
    session.json               what was taken, with which settings
    live.jpg                   the rough stack so far, with --preview
    preview.jpg, result.fit    the finished stack
    comet.jpg, comet.fit       the stack lined up on a comet
    where.txt                  where the camera was pointing
```
