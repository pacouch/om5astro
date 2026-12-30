# Shooting

## A whole session

```bash
astro run --preset tracked300 --name orion --preview --stack
```

The script waits for you before each stage. Press Enter to start, `s` to skip or `q` to finish there.

1. **Lights:** aim and focus by hand, with the lens cap off.
2. **Darks:** lens cap on, without touching the focus.
3. **Bias:** lens cap still on. Later sessions can reuse these.
4. **Flats:** cover the lens with something plain and evenly lit, such as a white T-shirt facing the sky. Don't touch the focus or aperture. The script asks for them about 4 times brighter than the camera would choose, which makes them less grainy.
5. **Downloads:** keep the camera on and nearby until the rest have arrived.
6. **Stacking**, if you gave `--stack`.

Take the darks straight after the lights, outdoors, so that the sensor is at the same temperature.

If the camera is on autofocus, the script pauses after the first light and asks you to switch to manual focus. That first picture isn't used.

## Aiming at a target

Take one picture, see how far off it is, move the camera and repeat:

```bash
astro shoot --preset tracked300 --frames 1 --name aim
astro distance M31
```

For example, for the North America Nebula (`astro distance NGC7000`):

```
Target:   20h 59m 18.0s +44° 31' 00"  (NGC7000)
Centre:   20h 55m 07.8s +47° 08' 09"  (P7190001.ORF)
RA:       +1.04°
Dec:      -2.62°
Distance: 2.72° in all
Move:     down 46% of the picture's height and left 10% of its width
```

- **The target** can be a Messier, NGC, IC or Sh2 name, or a position such as `05:35:17.3 -05:23:28`. Leave it out and the script asks for it, which is the easiest way to paste a position with `°`, `'` and `"` in it.
- **RA and Dec** are the target's minus the centre's, for turning a tracker or mount. A plus means the target's figure is higher. For RA, plus is against the way a tracker turns to follow the stars.
- **Distance** is measured straight across the sky. Degrees of RA get smaller towards the poles, so it can be less than the RA figure.
- **Move** is for aiming by hand. It says which way to move the view, as you look at the picture, however the camera is turned. The edge is 50% from the centre, so anything over that is outside the picture.

It works offline, and needs Astrometry.net and a dozen or so sharp stars.

### With a geared head

If a geared pan and tilt head is screwed straight onto the tracker, its pan dial changes RA and its tilt dial changes Dec. `astro distance` can then say how far to turn each one, once the dials have been measured:

```bash
astro dials --preset tracked300 --seconds 10
```

1. Align the tracker and start it, and point at some stars, away from the pole.
2. Mark both dials, so that you can tell when they have gone round once.
3. The script takes a picture, asks you to turn the pan dial one full turn clockwise, takes another, and does the same for the tilt dial.

It compares the three pictures, says what each dial does and remembers it. From then on `astro distance` ends with a line like this:

```
Dials:    pan 0.23 turns clockwise, tilt 0.58 turns anticlockwise
```

- **Clockwise** is as you look at the dial.
- **The head doesn't need aligning.** Its pan axis follows the tracker's, and it doesn't matter where the dials start.
- **Nothing angled in between.** With a ball head or a tilted bracket under it, the dials no longer match RA and Dec.
- **Only on the tracker.** On a plain tripod, ignore the Dials line and use Move.
- **Measure again** if you use another head, or fit the camera facing the other way.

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
    drizzle.jpg, drizzle.fit   the larger stack made with --drizzle
    where.txt                  where the camera was pointing
```
