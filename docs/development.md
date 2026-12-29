# Development

## Practise without the camera

`simcam.py` is a simulated OM-5 whose pictures show the real stars around Orion's sword. Start it in one terminal, from the repo's folder:

```bash
python3 simcam.py --lights 5
```

Then use the script in another:

```bash
astro --camera 127.0.0.1:8095 trial
astro --camera 127.0.0.1:8095 run --seconds 2 --frames 4 --darks 3 --flats 3 --bias 3 --stack --out ~/om5astro-practice
```

- It can't tell when a lens cap is on, so `--lights` says how many long exposures show stars before the darks begin. Here that is 1 for `trial` and 4 for the lights.
- Always give `--out` when practising, so the simulated pictures don't mix with your real ones.
- Before another go, restart it and use a new `--out` folder, as the file names begin again.

## Run the tests

```bash
python3 test_om5astro.py
python3 test_om5astro.py resume stack
```

The first line runs all of them, which takes a minute or two. The second runs only those with these words in their names. They work in temporary folders, so your photos, presets and Siril settings aren't touched. The stacking tests are skipped if Siril isn't installed, and the ones that match stars if Astrometry.net isn't.

## Rules for changing the script

- Use only Python's standard library, and no XML modules, as they can be broken in Termux.
- Never delete anything from the camera's card.
- Never cut a download short, as it can make the camera stop answering.
- Never resend a shutter command blindly, as the picture may already have been taken.
- Never mix the camera's clock with the computer's.
- The preview must never hold up or break the shooting.
- Record each stage in `session.json` before it starts, so that `run --resume` knows what is missing.
- Keep photos and working files out of the repo. The script keeps its own in the photo folder.
- Keep it working on both laptop and phone, and run the tests after every change.
