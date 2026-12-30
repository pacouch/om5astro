# Camera

## Settings to make by hand

The script sets the mode, drive, shutter, ISO and aperture. For flats it also raises the exposure compensation, and puts it back afterwards. It can't change these, so set them on the camera:

| Setting | Set it to | Why |
| --- | --- | --- |
| Image quality | RAW | The script only downloads raws |
| Focus | Manual | On autofocus the camera refocuses before every frame, and won't shoot with the lens cap on |
| Stabiliser | Off | It can blur long exposures on a tripod or tracker |
| Noise reduction | Off | Left on, each frame can take twice as long. The darks do the same job |
| Sleep and power saving | Off | Power saving can slow the downloads |
| Clock | Right, and on UTC | See below |

Noise reduction is in **MENU > Custom Menu > Noise Reduct.**

## The clock

Any time zone works, as long as the clock is right for the zone the camera is set to. UTC all year, with summer time off, is the easiest, as there is never a change to remember.

Don't change the clock or time zone partway through a session. Resuming a session and [stacking on a comet](stacking.md#stack-on-a-comet) both go by the camera's times.

## Connecting

1. Turn on the camera's Wi-Fi.
2. Join it from the laptop or phone.
3. Turn off any VPN, as it stops them reaching the camera.

Check the connection. This changes nothing on the camera:

```bash
astro probe
```

## First pictures

```bash
astro shoot --seconds 1 --iso 800 --frames 3 --name test
```

This takes three short pictures and downloads them. The first time, it also takes a 1-second picture or two to find out how to release the shutter, and remembers what worked.

If the downloads seem slow, `astro speed` shows the speed over a few minutes. A raw is about 17 MB.
