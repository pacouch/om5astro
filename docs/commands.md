# Commands

`astro --help` lists the commands, and `astro run --help` lists the options for `run`. The same works for the others.

## Shooting

| Command | What it does |
| --- | --- |
| `run` | A whole session, asking before each stage |
| `run --resume` | Takes and downloads only what is missing from the latest session |
| `shoot` | One kind of frame: lights, or `--darks`, `--flats`, `--bias` |
| `setup` | Sets the camera up without shooting |
| `fetch --last 5` | Downloads the newest 5 raws on the card |

## Stacking and looking

| Command | What it does |
| --- | --- |
| `stack` | Stacks the latest session |
| `stack --comet` | Stacks it lined up on a comet instead of the stars |
| `stack --drizzle` | Makes a picture 1.5 times larger, for very sharp stars |
| `where` | RA and Dec of the centre of the latest session's pictures |
| `distance M31` | How far that is from a target, and which way |
| `dials --preset tracked300` | Measures the dials of a geared head, once, so that `distance` can say how far to turn them |
| `sessions` | Lists what has been shot |
| `presets` | Lists the presets |

## Checking the camera

| Command | What it does |
| --- | --- |
| `probe` | Shows what the camera supports, and changes nothing |
| `trial` | Takes a 1-second picture to find a way to release the shutter |
| `link` | Tests the connection for a minute |
| `speed` | Shows the download speed over a few minutes |

## Options for run and shoot

| Option | What it does |
| --- | --- |
| `--preset NAME` | Uses the settings from `presets.txt` |
| `--seconds`, `--iso`, `--aperture`, `--frames` | Override the preset for this session |
| `--name NAME` | A label for the new session |
| `--preview` | Keeps a rough stack in `live.jpg` as the lights arrive |
| `--stack` | Stacks when the downloads end |
| `--wait` | Downloads each frame while the next one exposes, and waits for it to arrive |
| `--wait separate` | Never downloads during an exposure. Gentler, but about half the frames |
| `--live` | Downloads during the exposures, if they're long enough for a raw to arrive |
| `--no-download` | Leaves the files on the card. `run --resume` can fetch them later |
| `--gap`, `--delay` | Seconds to pause after each frame, and before the first |

With `run`, `--darks`, `--flats` and `--bias` take a number: how many of each, or 0 for none.

With `shoot`, they choose the kind of frame. `--add` adds lights to the latest session, and `--every 5` downloads only every 5th frame.

## Choosing a session

| Option | What it does |
| --- | --- |
| `--session NAME` | Uses an earlier session. Part of its name will do |
| `--out FOLDER` | Uses exactly this folder, outside the dated sessions |

Adding frames to a session more than 18 hours old needs `--session`.
