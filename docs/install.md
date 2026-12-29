# Install

Install everything on your normal Wi-Fi, as the camera's has no internet.

## Ubuntu laptop

```bash
sudo apt update
sudo apt install -y git python3 siril astrometry.net astrometry-data-tycho2
mkdir -p ~/Documents/git
git clone https://github.com/pacouch/om5astro.git ~/Documents/git/om5astro
echo "alias astro='python3 ~/Documents/git/om5astro/om5astro.py'" >> ~/.bashrc
source ~/.bashrc
```

Don't clone it straight into your home folder. That would make `~/om5astro`, which is where the photos go.

To check that both are there:

```bash
siril-cli --version
astro presets
```

Siril must be 1.2 or newer. Turn off automatic suspend and keep the lid open while shooting.

### Keeping the photos on an SD card

Put the card's path in the first line:

```bash
CARD="/media/$USER/NAME"
mkdir -p ~/om5astro "$CARD/om5astro"
cp -r ~/om5astro/. "$CARD/om5astro/" && mv ~/om5astro ~/om5astro.old && ln -s "$CARD/om5astro" ~/om5astro
```

Delete `~/om5astro.old` once you've checked that everything is on the card. If the card is out, the script stops and asks for it.

### Updating

```bash
git -C ~/Documents/git/om5astro pull
```

## Android phone

Shooting runs in Termux. Siril runs in Ubuntu inside Termux, and the script starts it there by itself. In Termux:

```bash
termux-setup-storage
pkg upgrade -y && pkg install -y python proot-distro
proot-distro install ubuntu:24.04
proot-distro login ubuntu
```

Then, inside Ubuntu:

```bash
apt update
DEBIAN_FRONTEND=noninteractive apt install -y --no-install-recommends python3 siril astrometry.net astrometry-data-tycho2
exit
```

Copy `om5astro.py` to `/sdcard/om5astro` on the phone, then add the shortcut in Termux:

```bash
echo "alias astro='python /sdcard/om5astro/om5astro.py'" >> ~/.bashrc
source ~/.bashrc
```

While shooting, keep the screen on and Termux in front, or Android may slow the Wi-Fi.
