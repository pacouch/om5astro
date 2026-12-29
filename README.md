# om5astro

Shoot, download and stack star frames from an OM SYSTEM OM-5 over the camera's own Wi-Fi.

One command takes a whole astrophotography session: lights, darks, bias and flats. It tells you when to put the lens cap on or cover the lens, downloads the raws into a dated folder, and stacks them with [Siril](https://siril.org). It runs on an Ubuntu laptop, or on an Android phone in Termux, and needs no internet while shooting.

It never deletes anything from the camera's card.

This is an unofficial project. It isn't made, approved or supported by OM Digital Solutions, the maker of the camera.

This page has the basics. The [full documentation](docs/index.md) covers the rest.

## What you need

- An OM SYSTEM OM-5
- Python 3. No extra Python packages are needed.
- Siril 1.2 or newer, for stacking and the live preview.
- Optional: Astrometry.net, to work out where the camera is pointing and to stack on a comet.

## Install on an Ubuntu laptop

Do this on your normal Wi-Fi, as the camera's has no internet.

```bash
sudo apt update
sudo apt install -y git python3 siril astrometry.net astrometry-data-tycho2
mkdir -p ~/Documents/git
git clone https://github.com/pacouch/om5astro.git ~/Documents/git/om5astro
echo "alias astro='python3 ~/Documents/git/om5astro/om5astro.py'" >> ~/.bashrc
source ~/.bashrc
```

Don't clone it straight into your home folder. That would make `~/om5astro`, which is where the photos go.

On a phone, copy `om5astro.py` to `/sdcard/om5astro` and run it with Termux's Python. Siril goes in Ubuntu inside Termux (`proot-distro`), and the script finds it there.

## Set up the camera

The script sets the mode, shutter, ISO and aperture. Set these yourself, as it can't change them over Wi-Fi:

- RAW quality
- Manual focus
- Stabiliser off
- Noise reduction off, or each frame can take twice as long
- Sleep off, as power saving can slow the downloads

It's also best to keep the camera's clock on UTC all year, with summer time off.

Then turn on the camera's Wi-Fi, join it from the laptop or phone, and turn off any VPN.

## First try

```bash
astro probe
astro shoot --seconds 1 --iso 800 --frames 3 --name test
```

`probe` checks the connection and changes nothing. `shoot` takes three short pictures and downloads them. The first time, it also takes a 1-second picture or two to find out how to release the shutter.

## Shoot a session

```bash
astro run --preset tracked300 --name orion --preview --stack
```

It waits for you before each stage. Press Enter to start, `s` to skip or `q` to finish there.

1. **Lights:** aim and focus by hand, with the lens cap off.
2. **Darks:** lens cap on.
3. **Bias:** lens cap still on. Later sessions can reuse these.
4. **Flats:** cover the lens with something plain and evenly lit. Don't touch the focus or aperture.

Then it downloads what is left and makes the stack. Ctrl+C ends the current stage and keeps what was taken. If the script or camera stops partway, carry on with:

```bash
astro run --resume
```

## Stack on a comet

A comet drifts against the stars, so the ordinary stack blurs it. This lines the lights up on the comet instead:

```bash
astro stack --comet
```

It shows when the first and last lights were taken, and asks for the comet's RA and Dec at those two times. Look up both in the same place, such as Stellarium or [JPL Horizons](https://ssd.jpl.nasa.gov/horizons/), using J2000 coordinates. You can type them like `05h 35m 17.3s -05° 23' 28"` or `83.8221 -5.3911`.

It makes `comet.fit` and `comet.jpg`, and leaves the ordinary stack alone. The times come from the camera's clock, so set that before you shoot.

## Commands

| Command | What it does |
| --- | --- |
| `run` | A whole session, asking before each stage |
| `run --resume` | Takes and downloads only what is missing from the latest session |
| `shoot` | One kind of frame: lights, or `--darks`, `--flats`, `--bias` |
| `setup` | Sets the camera up without shooting |
| `fetch --last 5` | Downloads the newest 5 raws on the card |
| `stack` | Stacks the latest session |
| `stack --comet` | Stacks it lined up on a comet instead of the stars |
| `stack --drizzle` | Makes a picture 1.5 times larger, for very sharp stars |
| `where` | RA and Dec of the centre of the latest session's pictures |
| `distance M31` | How far that is from a target, and which way |
| `dials --preset tracked300` | Measures the dials of a geared head, once, so that `distance` can say how far to turn them |
| `sessions`, `presets` | Lists what has been shot, or the presets |
| `probe`, `trial` | Checks what the camera supports, or tests the shutter |
| `link`, `speed` | Tests the connection, or the download speed |

`astro run --help` lists the options for `run`, and the same works for the others.

## Presets

| Preset | For | Seconds | ISO | Aperture | Lights |
| --- | --- | --- | --- | --- | --- |
| `untracked` | 12mm on a tripod | 8 | 3200 | 2.0 | 30 |
| `tracked12` | 12mm on a tracker | 60 | 800 | 2.8 | 20 |
| `tracked300` | 300mm on a tracker | 30 | 1600 | 4.0 | 30 |

Each also takes 10 darks, 15 flats and 15 bias. To change them or add your own, edit `presets.txt` in the photo folder. `--seconds`, `--iso`, `--aperture` and `--frames` override a preset for one session.

## Where the photos go

Everything is kept in `~/om5astro` on a laptop, or `/sdcard/om5astro` on a phone. Nothing is written to this repo.

```
om5astro/
  presets.txt
  2026-12-26_2224_orion/
    lights/  darks/  flats/  bias/
    live.jpg       the rough stack so far, with --preview
    preview.jpg    the finished stack, to look at
    result.fit     the finished stack, to edit in Siril
    comet.jpg, comet.fit    the same, lined up on a comet
```

Stacking needs about 0.3 GB of free space for each light, mostly temporary.

## If something goes wrong

| Problem | What to try |
| --- | --- |
| No answer from the camera | Check you're on its Wi-Fi and any VPN is off, then run `astro link` |
| The camera stops partway | Turn it off and on, rejoin its Wi-Fi, then use `astro run --resume` |
| It says the camera autofocused, or couldn't focus | Switch to manual focus, focus by hand, then press Enter |
| Downloads are slow | Turn off power saving on the camera. `astro speed` shows the effect |
| Flats are skipped when stacking | Run `astro shoot --bias`, then `astro stack` |

## Try it without the camera

`simcam.py` is a simulated OM-5. Start it in one terminal, from this folder:

```bash
python3 simcam.py --lights 5
```

Then use the script in another:

```bash
astro --camera 127.0.0.1:8095 trial
astro --camera 127.0.0.1:8095 run --seconds 2 --frames 4 --darks 3 --flats 3 --bias 3 --stack --out ~/om5astro-practice
```

Always give `--out` when practising, so the simulated pictures don't mix with your real ones.

After changing the script, run the tests. They take about a minute and use temporary folders:

```bash
python3 test_om5astro.py
```

## License

[MIT](LICENSE)
