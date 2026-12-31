# Stacking

## Stack a session

```bash
astro stack
```

This stacks the latest session. For an earlier one, give part of its name:

```bash
astro stack --session orion
```

You get `preview.jpg` to look at and `result.fit` to edit in Siril.

Sky glow is taken out of `preview.jpg`, as light pollution often leaves a green tint that is stronger on one side. `result.fit` is left as it is. To do the same to it, open it in Siril and type these in the command box, one at a time:

```
subsky 1 -samples=20
rmgreen
autostretch
```

Save it under another name to keep the original.

Siril combines the darks, bias and flats, corrects each light with them, lines the lights up on their stars, and combines them. Satellite trails and other odd pixels are left out.

- It needs at least 3 lights. Darks or flats are left out if there are fewer than 3.
- Flats need at least 3 bias frames, from this session or an earlier one.
- It needs about 0.3 GB of free space for each light, mostly temporary.
- Your own Siril settings aren't changed.

## Stack on a comet

A comet drifts against the stars, so the ordinary stack blurs it. This lines the lights up on the comet instead:

```bash
astro stack --comet
```

It needs Astrometry.net, and internet access for looking up the comet.

1. It matches the stars in the first and last lights, and shows when each was taken, in UTC.
2. Look up the comet's RA and Dec at those two times and type them in. Stellarium and [JPL Horizons](https://ssd.jpl.nasa.gov/horizons/) both give them.
3. It works out where the comet was in every light, and stacks on that.

You get `comet.jpg` and `comet.fit`, and the ordinary stack is left alone.

Either of these ways of typing a position works:

```
05h 35m 17.3s -05° 23' 28"
83.8221 -5.3911
```

For a sharp comet:

- Use J2000 coordinates, from the same source for both times.
- Be as exact as you can: to 0.1s of RA and 1″ of Dec.
- Take plenty of lights over as long as you can. The stars are only removed if they move far enough between lights. Otherwise they leave dots or short trails.

Your answers are kept in `comet.txt`, so next time you can press Enter to use them again.

## A larger picture with drizzle

```bash
astro stack --drizzle
```

Drizzle makes a picture 1.5 times larger each way. You get `drizzle.jpg` and `drizzle.fit`, and the ordinary stack is left alone, so you can compare them.

**The gain is small.** It can show a little more detail when the stars are very sharp, less than about 2 pixels wide in a raw. With softer stars it adds nothing but size, and it always adds some grain. Try the ordinary stack first.

It needs:

- **Siril 1.4 or newer.** `siril-cli --version` says which you have.
- **At least 3 darks**, or hot pixels can be taken for stars.
- **20 or more lights that are slightly shifted from each other.** If the stars fall on the same pixels every time, or drift in one straight line, there would be gaps in the colours, and the script says so and stops.
- **About 1.6 GB of free memory**, and 0.5 GB of disk space for each light while it works. Close your web browser first on a small laptop.

To shift the lights, shoot in batches and nudge the aim a little between them, by any small amount in any direction:

```bash
astro shoot --preset tracked300 --frames 5 --name m31
astro shoot --preset tracked300 --frames 5 --add
```

## Where the camera was pointing

```bash
astro where
```

This gives the RA and Dec (J2000) of the centre of the latest session's pictures. It works offline, with any lens, and needs a dozen or so sharp stars.

To see how far that is from a target, use [`astro distance`](shooting.md#aiming-at-a-target).
