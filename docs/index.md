# om5astro

om5astro shoots star frames on an OM SYSTEM OM-5 over the camera's own Wi-Fi, downloads the raws, sorts them into dated sessions and stacks them with [Siril](https://siril.org). It is one Python script that runs on an Ubuntu laptop or an Android phone, and it needs no internet while shooting.

One command takes a whole session:

```bash
astro run --preset tracked300 --name orion --preview --stack
```

It takes the lights, darks, bias and flats in turn, and tells you when to put the lens cap on or cover the lens. It never deletes anything from the camera's card.

This is an unofficial project. It isn't made, approved or supported by OM Digital Solutions, the maker of the camera.

## Where to start

1. [Install](install.md) it on a laptop or phone.
2. [Set up the camera](camera.md) and take a few test pictures.
3. [Shoot a session](shooting.md).
4. [Stack the pictures](stacking.md), on the stars or on a comet.

There is also a list of [commands and options](commands.md), help with [common problems](troubleshooting.md), and a page on [practising without the camera and changing the script](development.md).

## What you need

- An OM SYSTEM OM-5
- Python 3. No extra Python packages are needed.
- Siril 1.2 or newer, for stacking and the live preview
- Optional: Astrometry.net, to work out where the camera is pointing and to stack on a comet

## The kinds of frame

| Frame | What it is | What it's for |
| --- | --- | --- |
| Lights | Pictures of the sky | The picture itself |
| Darks | Lens cap on, same settings as the lights | Removes hot pixels |
| Bias | Lens cap on, the shortest exposure | Makes the flats work properly |
| Flats | An evenly lit, plain surface | Removes dark corners and dust spots |
