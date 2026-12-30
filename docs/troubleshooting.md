# Problems

## The camera

| Problem | What to try |
| --- | --- |
| No answer from the camera | Check you're on its Wi-Fi and any VPN is off, then run `astro link` |
| "Something answered, but it isn't the camera" | You're on another network that uses the same address. Join the camera's Wi-Fi |
| It stops answering partway | Turn it off and on, rejoin its Wi-Fi, then use `astro run --resume` |
| It says the camera autofocused, or couldn't focus | Switch to manual focus, focus by hand, then press Enter |
| "The first frame made no raw file" | Check manual focus, RAW quality and that the card isn't full |
| Frames take twice as long | Turn off noise reduction on the camera |
| "These flats will be dim" | The camera wouldn't change its exposure compensation. The flats still work, but take 30 or more |
| "Couldn't put the exposure compensation back" | Set it to 0 on the camera, or your ordinary pictures will come out too bright |
| Downloads are slow | Turn off power saving on the camera. On a phone, keep the screen on and Termux in front |

## Stacking

| Problem | What to try |
| --- | --- |
| Flats are skipped | Run `astro shoot --bias`, then `astro stack` again |
| "GB free space needed" | Free some space, or stack fewer lights. The photos are safe |
| Siril finds no stars | Check for cloud and focus. Pictures taken indoors can't be stacked |
| No RA and Dec | Install Astrometry.net and its star data, and check the stars are sharp |
| "Isn't in the picture", with `--comet` | Check the RA, the Dec and its sign, and that they are for the time shown |
| The comet is smeared | Check that both positions are J2000, from the same source, and exact |

`siril.log`, in the session's folder, has everything that Siril said.

## The photo folder

| Problem | What to try |
| --- | --- |
| "Is the SD card in?" | Put the card in. If it is in, its name may have changed, so make the `~/om5astro` link again |
| "Your presets and sessions are still in…" | The folder used to be called `siril`. Run the command it shows |

## On a phone

| Problem | What to try |
| --- | --- |
| A `pyexpat` error in Termux | Run `pkg upgrade` |
| "Permission denied" from `proot-distro` | This is a fault in the Play Store version of Termux. Its `proot` loader file needs replacing with a link to the copy inside the app |
