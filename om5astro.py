#!/usr/bin/env python3
"""
om5astro.py - shoot, download and stack star frames from an OM SYSTEM OM-5 over Wi-Fi.

  python3 om5astro.py probe
  python3 om5astro.py link
  python3 om5astro.py speed
  python3 om5astro.py trial
  python3 om5astro.py setup --preset untracked
  python3 om5astro.py run --preset tracked300 --name orion    (the whole session)
  python3 om5astro.py run --preset tracked300 --preview --stack
  python3 om5astro.py run --resume                      (carry on after a stop)
  python3 om5astro.py shoot --preset tracked300 --frames 20 --name orion
  python3 om5astro.py shoot --frames 10 --darks         (same session and settings)
  python3 om5astro.py shoot --flats                     (same session and aperture)
  python3 om5astro.py shoot --bias                      (needed once, then reused)
  python3 om5astro.py shoot --preset tracked300 --frames 20 --add   (more of the same)
  python3 om5astro.py sessions
  python3 om5astro.py presets
  python3 om5astro.py shoot --preset tracked12 --frames 20 --live
  python3 om5astro.py shoot --preset tracked300 --frames 20 --wait
  python3 om5astro.py shoot --seconds 8 --iso 1600 --aperture 2.0 --frames 20
  python3 om5astro.py fetch --last 5
  python3 om5astro.py stack                             (the latest session)
  python3 om5astro.py stack --session orion
  python3 om5astro.py stack --comet                     (lined up on a comet, not the stars)
  python3 om5astro.py stack --drizzle                   (larger, with finer detail)
  python3 om5astro.py where                             (RA and Dec of the latest session)
  python3 om5astro.py distance M31                      (how far that is from a target)
  python3 om5astro.py dials --preset tracked300         (measure a geared head, once)

"run" takes the lights, darks, bias and flats that the preset asks for, waiting for you
to say you're ready before each, and downloads them all at the end.

--preview keeps a rough stack of the lights so far in live.jpg, in the session's folder, and
says where the camera is pointing if astrometry.net is installed beside Siril.
--stack does the full one at the end. Siril can be in Termux's Ubuntu (proot-distro).
"stack --comet" asks for the comet's RA and Dec at the first and last lights.

Everything is kept in /sdcard/om5astro on a phone, or in an om5astro folder in your home folder
on a computer. Moving that folder between the two moves your presets and sessions.

Each "run" or "shoot" starts a dated folder such as om5astro/2026-12-26_2224_orion, with
lights, darks, flats and bias inside. --darks, --flats, --bias, --add, fetch and stack use the latest one.

Uses the camera's own phone-app Wi-Fi link (HTTP at 192.168.0.10). Needs only
Python 3, plus siril-cli for stacking. It never deletes anything from the card.

Presets are kept in om5astro/presets.txt, which you can edit. "presets" lists them.
Anything you add (--seconds, --iso, --aperture, --frames) overrides the preset.

The script sets mode M, single shot, shutter, ISO and aperture. Set these on the
camera yourself: RAW, manual focus, stabiliser off, noise reduction off.

UNOFFICIAL. "probe" only looks. "trial" takes a 1-second picture, trying each
known way of releasing the shutter until one works, and remembers it.
"""
import argparse
import atexit
import configparser
import html
import http.client
import json
import math
import os
import re
import shlex
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

PHONE = Path("/sdcard").is_dir()               # Termux, or Ubuntu inside it
DEVICE = "phone" if PHONE else "computer"
DEFAULT_OUT = "/sdcard/om5astro" if PHONE else str(Path.home() / "om5astro")     # the photo folder
OLD_NAME = "siril"                             # what the photo folder used to be called
RAW = ".ORF"


# Small files of the script's own. They go in the photo folder, as the script may be in a Git one.
MEMORY = "om5astro-shutter.txt"                # the shutter method that worked
SPEED = "om5astro-speed.txt"                   # the last download speed
DIALS = "om5astro-dials.txt"                   # what a turn of each dial on a geared head does


def recall(name):
    """What is in one of the script's own files, or ''."""
    try:
        return (Path(DEFAULT_OUT) / name).read_text().strip()
    except (OSError, ValueError):
        return ""


def keep(name, text):
    """Write one of the script's own files. Returns where it went, or None if it couldn't."""
    path = Path(DEFAULT_OUT) / name
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path
    except OSError:
        return None


PRESETS_FILE = "presets.txt"                   # in the photo folder, made on first use
STARTER_PRESETS = """\
# Presets for om5astro.py. Change these, or copy a block to make your own.
#
# seconds    1 to 60, and one the camera offers (for example 1, 2, 4, 8, 15, 30, 60)
# iso        for example 200, 800, 1600, 3200
# aperture   for example 2.8. Leave the line out to use whatever the camera is set to
# frames     optional: how many to take if you don't say --frames
# darks      optional: how many darks "run" should take. Leave the line out for none
# flats      optional: the same for flats
# bias       optional: the same for bias. Later sessions can reuse these
# note       optional: a reminder for you
#
# Anything typed on the command line wins over what is here.
# To get the original presets back, delete this file.

[untracked]
note = 12mm on a tripod
seconds = 8
iso = 3200
aperture = 2.0
frames = 30
darks = 10
flats = 15
bias = 15

[tracked12]
note = 12mm on the tracker
seconds = 60
iso = 800
aperture = 2.8
frames = 20
darks = 10
flats = 15
bias = 15

[tracked300]
note = 300mm on the tracker
seconds = 30
iso = 1600
aperture = 4.0
frames = 30
darks = 10
flats = 15
bias = 15
"""
FLAT_ISO = 200                                 # for flats, and the bias frames that go with them
FLAT_STOPS = 2.0                               # how much brighter than the camera's own choice to make flats
KINDS = ("lights", "darks", "flats", "bias")
ORDER = ("lights", "darks", "bias", "flats")   # the cap goes on once, and flats can wait for dawn
GET_READY = {
    "lights": "Aim at your target and focus by hand, with the lens cap off.",
    "darks": "Put the lens cap on, without touching the focus.",
    "bias": "Put the lens cap on, without touching the focus.",
    "flats": "Without touching the focus or taking the lens off, cover the front with something\n"
             "plain and evenly lit, such as a white T-shirt facing the sky.",
}
BASE = [("takemode", "M", "mode"), ("drivemode", "normal", "drive")]


class CameraError(Exception):
    pass


class NoAnswer(CameraError):
    """Nothing came back, so the link is down or the camera is busy."""


class Refused(CameraError):
    """The camera answered, but said no. Nothing happened, so it is safe to ask again."""


class NoFocus(CameraError):
    """The camera is on autofocus and found nothing to focus on, as with the lens cap on."""


def last_speed():
    """MB/s from the last downloads, or a cautious guess if there haven't been any."""
    try:
        return min(max(float(recall(SPEED)), 0.1), 50.0)
    except ValueError:
        return 0.45


class Camera:
    def __init__(self, address):
        host, _, port = address.partition(":")
        self.host, self.port = host, int(port or 80)
        self.view = None                       # socket receiving live view, when in use
        self.asked = 0.0                       # when we last asked for a picture
        self.usual_brightness = None           # the exposure compensation to go back to after flats
        self.rate = last_speed()               # MB/s, updated with every download
        self.awake = False
        self.began = time.monotonic()
        self.home = self.phone_address()       # our own address when we started

    # ---- HTTP ------------------------------------------------------------
    def request(self, path, body=None, timeout=10, tries=4):
        """Ask the camera something. Repeats after a missed reply, unless tries=1."""
        for left in range(tries - 1, -1, -1):
            try:
                return self.request_once(path, body, timeout)
            except NoAnswer:
                if not left:
                    raise
                time.sleep(2)

    def request_once(self, path, body, timeout):
        headers = {"User-Agent": "OI.Share v2", "Host": self.host, "Connection": "close"}
        if body is not None:
            headers["Content-Type"] = "text/xml"
        conn = http.client.HTTPConnection(self.host, self.port, timeout=timeout)
        try:
            conn.request("POST" if body is not None else "GET", path, body, headers)
            reply = conn.getresponse()
            data = reply.read()
        except (OSError, http.client.HTTPException) as e:
            raise NoAnswer(f"no answer from the camera ({e})") from None
        finally:
            conn.close()
        if reply.status != 200:
            detail = " ".join(data.decode("latin-1").split())[:160]
            raise Refused(f"camera refused {path}: HTTP {reply.status} {detail}")
        return data

    def clock(self):
        gone = int(time.monotonic() - self.began)
        return f"{gone // 60}:{gone % 60:02d}"

    def phone_address(self):
        """The phone's own address on the network that leads to the camera, or ''."""
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((self.host, 9))      # picks a route; sends nothing
                return s.getsockname()[0]
        except OSError:
            return ""

    def keep_awake(self):
        """Stop either end dozing: hold this device awake, and keep calling the camera."""
        if self.awake:
            return
        self.awake = True
        if shutil.which("termux-wake-lock"):
            try:
                subprocess.run(["termux-wake-lock"], timeout=10, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except (OSError, subprocess.SubprocessError):
                pass
        elif shutil.which("systemd-inhibit") and shutil.which("tail"):
            try:                               # ends by itself when this script does
                subprocess.Popen(["systemd-inhibit", "--what=idle:sleep", "--who=om5astro", "--why=shooting",
                                  "tail", f"--pid={os.getpid()}", "-f", "/dev/null"],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
            except OSError:
                pass
        if shutil.which("ping"):
            try:
                ping = subprocess.Popen(["ping", "-i", "1", self.host], stdin=subprocess.DEVNULL,
                                        start_new_session=True,     # so Ctrl+C doesn't end it
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                atexit.register(ping.kill)
                time.sleep(0.3)
                if ping.poll() is None:
                    return
            except OSError:
                pass

        def nudge():
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                while True:
                    try:
                        s.sendto(b"-", (self.host, 9))
                    except OSError:
                        pass
                    time.sleep(1)
        threading.Thread(target=nudge, daemon=True).start()

    def wait_until_ready(self, limit=40):
        """After an exposure the camera may be busy saving. Wait until it answers."""
        end = time.monotonic() + limit
        while True:
            try:
                return self.request("/get_connectmode.cgi", timeout=5, tries=1)
            except CameraError:
                if time.monotonic() > end:
                    raise NoAnswer(f"camera did not answer for {limit} seconds") from None
                time.sleep(1)

    def mode(self, name):
        path = f"/switch_cammode.cgi?mode={name}"
        if name == "rec":
            path += "&lvqty=0320x0240"         # smallest live view, to spare the Wi-Fi
        for attempt in range(3):
            try:
                self.request(path, timeout=20)
                time.sleep(0.5)
                return
            except CameraError:
                if attempt == 2:
                    raise
                time.sleep(2)

    # ---- settings --------------------------------------------------------
    def properties(self):
        """{name: (writable, current value, [allowed values])}. Needs rec mode."""
        return read_properties(self.request("/get_camprop.cgi?com=desc&propname=desclist"))

    def ensure(self, prop, wanted, label, quiet=False):
        """Set a property if need be, then read it back. Stops rather than shoot wrongly."""
        props = self.properties()
        if prop not in props:
            raise CameraError(f"the camera does not report {label}")
        writable, current, allowed = props[prop]
        if current == wanted:
            if not quiet:
                print(f"  {label}: {wanted}")
            return
        if prop == "takemode" and current not in allowed:
            print(f"  mode: {current} (a custom mode, left alone)")
            return
        if not writable:
            raise CameraError(f"{label} is {current} and can't be changed over Wi-Fi. "
                              f"Set it to {wanted} on the camera, then run this again.")
        if allowed and wanted not in allowed:
            raise CameraError(f"{label} {wanted} isn't offered. Choices: {' '.join(allowed)}")
        body = f'<?xml version="1.0"?><set><value>{wanted}</value></set>'
        self.request(f"/set_camprop.cgi?com=set&propname={prop}", body=body.encode())
        time.sleep(0.5)
        now = self.properties()[prop][1]
        if now != wanted:
            raise CameraError(f"asked for {label} {wanted} but the camera reports {now}")
        if not quiet:
            print(f"  {label}: {wanted} (was {current})")

    def brighten(self, stops, quiet=False):
        """Have mode A expose this much more than it would choose, or as near as the camera offers.

        Left alone, its mid grey fills only 3 to 8% of a raw, which makes flats grainy. They still work like
        that, so carry on if it can't be changed. The choices depend on the mode: in M there is only 0.0.
        """
        _, current, offered = self.properties().get("expcomp", (False, "", []))
        offered = [v for v in offered if re.fullmatch(r"[+-]?\d+(\.\d+)?", v)]
        best = min(offered, key=lambda v: abs(float(v) - stops), default="0")
        try:
            if float(best) <= 0:
                raise CameraError("not offered")
            if current != best:
                self.usual_brightness = current
            elif self.usual_brightness is None:
                self.usual_brightness = "0.0"  # left like this by a run that was cut short
            self.ensure("expcomp", best, "exposure compensation", quiet)
        except NoAnswer:
            raise
        except CameraError as e:
            if not quiet:
                print(f"  exposure compensation: can't be changed ({e}).\n"
                      "  These flats will be dim, so 30 or more would be better")

    def stop_brightening(self):
        """Put that back, or it would brighten your ordinary pictures too."""
        if self.usual_brightness is None:
            return
        try:
            self.request("/get_connectmode.cgi", timeout=5, tries=1)       # don't wait long for a lost camera
            self.enter_rec([("takemode", "A", "mode")], quiet=True)
            self.ensure("expcomp", self.usual_brightness, "exposure compensation", quiet=True)
        except CameraError:
            print("Couldn't put the exposure compensation back. Set it to 0 on the camera before taking other pictures")

    # ---- shutter ---------------------------------------------------------
    def enter_rec(self, settings, method="", quiet=False):
        """Go to recording mode by way of playback, apply settings, start live view if needed."""
        self.mode("play")
        self.mode("rec")
        for prop, wanted, label in settings:
            if prop == "expcomp":
                self.brighten(wanted, quiet)
            else:
                self.ensure(prop, wanted, label, quiet)
        if method.endswith("+view"):
            self.start_view()

    def start_view(self):
        """Some bodies only shoot while sending live view, so accept it and throw it away."""
        if self.view is None:
            self.view = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.view.bind(("", 0))
            threading.Thread(target=self.drain, args=(self.view,), daemon=True).start()
        port = self.view.getsockname()[1]
        self.request(f"/exec_takemisc.cgi?com=startliveview&port={port:05d}", timeout=20)
        time.sleep(1.5)

    @staticmethod
    def drain(sock):
        while True:
            try:
                sock.recv(65535)
            except OSError:
                return

    def fire(self, method, seconds):
        """Take a picture. Returns True if the camera autofocused for it."""
        command = method.removesuffix("+view")
        if command == "push":
            self.request("/exec_shutter.cgi?com=1st2ndpush", timeout=90, tries=1)
            time.sleep(1)
            self.request("/exec_shutter.cgi?com=2nd1strelease", timeout=90)
            return False
        # The answer may only come once the exposure is over.
        reply = self.request(f"/exec_takemotion.cgi?com={command}",
                             timeout=seconds * 2 + 40, tries=1).decode("latin-1")
        if tag("affocus", reply) == "ng":
            raise NoFocus("the camera could not focus. Switch it to manual focus.")
        if tag("take", reply) not in ("", "ok"):
            raise Refused(f"the camera did not shoot: {' '.join(reply.split())[:160]}")
        if command == "newstarttake":
            try:
                self.request("/exec_takemotion.cgi?com=newstoptake", timeout=30)
            except Refused:
                pass                           # not needed for single shots on some bodies
        return tag("affocus", reply) not in ("", "none")       # the OM-5 says none on manual focus

    def fire_when_free(self, method, seconds):
        """The camera says no while it is still saving the last frame, so ask again."""
        for attempt in range(8):
            try:
                self.asked = time.monotonic()
                return self.fire(method, seconds)
            except Refused:
                if attempt == 7:
                    raise
                time.sleep(2)

    # ---- card ------------------------------------------------------------
    def listing(self, folder):
        try:
            text = self.request(f"/get_imglist.cgi?DIR={folder}", timeout=60).decode("latin-1")
        except CameraError as e:
            if "HTTP 404" in str(e):        # empty folder on some bodies
                return
            raise
        for line in text.splitlines():
            part = line.strip().split(",")
            if len(part) >= 6:
                size, attr, date, clock = (int(x) for x in part[-4:])
                yield f"{part[0]}/{part[1]}", size, attr, (date, clock)

    def files(self):
        """{path: (size, (date, time))} for everything on the card. Needs play mode."""
        found = {}
        for folder, _, attr, _ in list(self.listing("/DCIM")):
            if attr & 0x10:
                for path, size, sub, when in self.listing(folder):
                    if not sub & 0x10:
                        found[path] = (size, when)
        return found

    def raws(self):
        return {p: v for p, v in self.files().items() if p.upper().endswith(RAW)}

    def stop_view(self):
        """End live view properly, so it isn't competing with a download."""
        if self.view is None:
            return
        try:
            self.request("/exec_takemisc.cgi?com=stopliveview", timeout=10)
        except CameraError:
            pass
        self.view.close()
        self.view = None
        time.sleep(1)

    def rejoin(self, limit=300, why=""):
        """The link has gone. Say what we can tell, then give it time to come back."""
        now = self.phone_address()
        print(f"  {self.clock()} Lost the camera. {why}")
        if now == self.home:
            print(f"    The {DEVICE} still has the same address ({now or 'none'}), so it hasn't changed network.\n"
                  "    The camera has stopped answering. If it isn't back in a minute, turn it off and on,\n"
                  "    start its Wi-Fi again and rejoin it.")
        else:
            print(f"    The {DEVICE}'s address was {self.home or 'none'} and is now {now or 'none'}, so it has\n"
                  "    left the camera's Wi-Fi. Rejoin it in Android's Wi-Fi settings.")
        print(f"    Waiting up to {limit // 60} minutes...", flush=True)
        self.wait_until_ready(limit)
        self.mode("play")
        print(f"  {self.clock()} Connected again", flush=True)

    def receive(self, path, part, timeout=20):
        """One attempt at a whole file. Returns (got, total).

        The OM-5 ignores requests to resume, and seems to lock up if a download is cut
        off partway, so once started this only stops if the camera goes quiet.
        """
        conn = http.client.HTTPConnection(self.host, self.port, timeout=timeout)
        try:
            conn.request("GET", path, headers={"User-Agent": "OI.Share v2", "Host": self.host,
                                               "Connection": "close"})
            reply = conn.getresponse()
            if reply.status != 200:
                raise Refused(f"HTTP {reply.status}")
            total, got = int(reply.getheader("Content-Length") or 0), 0
            with open(part, "wb") as f:
                while block := reply.read1(64 * 1024):
                    f.write(block)
                    got += len(block)
            return got, total
        finally:
            conn.close()

    def download(self, path, size, target):
        """Fetch one file, starting it again if the link drops."""
        if target.exists() and target.stat().st_size == size:
            return
        part = target.with_name(target.name + ".part")
        for attempt in range(6):
            start, problem = time.monotonic(), None
            try:
                self.receive(path, part, 30)
            except Refused:
                raise
            except (OSError, http.client.HTTPException) as e:
                problem = e
            got = part.stat().st_size if part.exists() else 0
            if got == size:
                part.replace(target)
                took = max(time.monotonic() - start, 0.001)
                print(f"  {target.name}: {size / 1e6:.1f} MB in {took:.0f}s ({size / 1e6 / took:.1f} MB/s)",
                      flush=True)
                self.learn(size / 1e6, took)
                return
            print(f"  {target.name}: stopped at {got / 1e6:.1f} of {size / 1e6:.1f} MB "
                  f"({problem or 'connection closed early'}), starting it again", flush=True)
            time.sleep(3)
            try:
                self.request("/get_connectmode.cgi", timeout=8)
            except NoAnswer as e:
                self.rejoin(why=str(e))
        raise CameraError(f"could not download {path}. It is still on the card: "
                          "try 'fetch', or use a card reader.")

    def learn(self, megabytes, seconds):
        """Remember how fast the link is, leaning on the newest downloads."""
        self.rate = (self.rate + megabytes / seconds) / 2
        keep(SPEED, f"{self.rate:.2f}\n")

    def grab(self, path, folder):
        """Fetch one file while the shutter is open. Tries once. Returns done, missing or failed."""
        target = folder / path.rsplit("/", 1)[1]
        part = target.with_name(target.name + ".part")
        start = time.monotonic()
        try:
            got, total = self.receive(path, part)
        except Refused:
            return "missing"
        except (OSError, http.client.HTTPException) as e:
            got, total, why = 0, 0, f"stalled: {e}"
        else:
            why = f"only {got / 1e6:.1f} of {total / 1e6:.1f} MB arrived"
        took = max(time.monotonic() - start, 0.001)
        if not total or got != total:
            print(f"      {target.name}: {why}", flush=True)
            return "failed"
        part.replace(target)
        self.learn(total / 1e6, took)
        print(f"      {target.name}: {total / 1e6:.1f} MB in {took:.0f}s, sent while shooting", flush=True)
        return "done"


def next_day(path):
    """The same file name with the camera's date a day later, or '' if it has no date. PC31 becomes P101."""
    m = re.fullmatch(r"(.*/.)([1-9A-C])(\d\d)(\d{4}\.\w+)", path)
    try:
        day = datetime(time.localtime().tm_year, "123456789ABC".index(m[2]) + 1, int(m[3])) + timedelta(days=1)
    except (TypeError, ValueError):
        return ""
    return f"{m[1]}{'123456789ABC'[day.month - 1]}{day.day:02d}{m[4]}"


class Courier:
    """Sends finished frames to the phone during the next exposures, when they fit."""
    SIZE = 18.0                                # MB, a full OM-5 raw

    def __init__(self, cam, folder, every):
        self.cam, self.folder, self.every = cam, folder, every
        self.queue, self.last, self.count = [], None, 0

    def finished(self, path=None):
        """A frame has been saved. Its name follows on from the one before."""
        path = path or self.next_name()
        self.last = path
        self.count += 1
        if path and (self.count - 1) % self.every == 0:
            self.queue.append(path)

    def next_name(self):
        m = re.fullmatch(r"(.*/.{4})(\d{4})(\.\w+)", self.last or "")
        if not m or m[2] == "9999":
            return None                        # leave the rest to the check at the end
        return f"{m[1]}{int(m[2]) + 1:04d}{m[3]}"

    def send(self, path):
        """Fetch a finished frame, trying the next day's name too, as it may be past midnight on the camera.

        The camera's own date is used, not ours: its clock may be on UTC, or a little slow.
        """
        result, later = self.cam.grab(path, self.folder), next_day(path)
        if result == "missing" and later:
            result = self.cam.grab(later, self.folder)
            if result == "done":               # so the ones after it have that date too
                old, new = path[:-8], later[:-8]
                self.queue = [p.replace(old, new) for p in self.queue]
                self.last = self.last and self.last.replace(old, new)
        if result == "missing":
            print(f"      {path.rsplit('/', 1)[1]}: camera wouldn't send it yet", flush=True)
        return result

    def fits(self, seconds):
        """Will a whole raw arrive in this long, going by the speeds seen so far?"""
        return self.SIZE / self.cam.rate + 2 < seconds

    def work(self, deadline=None):
        """Send what fits before the deadline, or everything waiting if there isn't one."""
        while self.queue and (deadline is None or self.fits(deadline - time.monotonic())):
            if self.send(self.queue[0]) == "failed":
                print("      Leaving the other downloads until the end, to protect the shooting", flush=True)
                self.queue, self.every = [], 10 ** 9
                return
            self.queue.pop(0)


# The camera's replies are short and flat, so plain patterns read them. This avoids
# Python's XML module, which is broken on some Termux installs.

def tag(name, text):
    """The text inside the first <name>...</name>, or ''."""
    m = re.search(rf"<{name}(?:\s[^>]*)?>(.*?)</{name}>", text, re.S)
    return html.unescape(m.group(1)).strip() if m else ""


def read_properties(data):
    found = {}
    for block in re.findall(r"<desc>(.*?)</desc>", data.decode("latin-1"), re.S):
        found[tag("propname", block)] = (tag("attribute", block) == "getset",
                                         tag("value", block), tag("enum", block).split())
    if not found:
        raise CameraError(f"could not read the camera's settings list: {data[:120]!r}")
    return found


def subcommands(command_list, cgi):
    """The com= values a command offers, for example starttake and stoptake."""
    m = re.search(rf'<cgi\s+name="{cgi}"\s*>(.*?)</cgi>', command_list, re.S)
    return re.findall(r'<param1\s+name="([^"]+)"', m.group(1)) if m else []


def shutter_methods(command_list):
    """Ways to shoot, likeliest first: those the camera lists, then the other known ones."""
    offered = subcommands(command_list, "exec_takemotion")
    known = ["starttake", "newstarttake"]
    known.sort(key=lambda c: c not in offered)
    methods = [c + view for c in known for view in ("", "+view")]
    if "1st2ndpush" in subcommands(command_list, "exec_shutter"):
        methods.insert(0, "push")
    return methods


# ---- sessions --------------------------------------------------------------

def check_storage():
    """Stop at once if the photo folder is a link to a card that isn't there."""
    root = Path(DEFAULT_OUT)
    if root.is_symlink() and not root.exists():
        raise CameraError(f"{root} is a link to {os.readlink(root)}, which isn't there. Is the SD card in?")


def check_moved():
    """Stop if everything is still in the folder's old name, rather than look empty."""
    root = Path(DEFAULT_OUT)
    old = root.with_name(OLD_NAME)

    def used(place):
        return (place / PRESETS_FILE).exists() or bool(all_sessions(place))

    if used(root) or not used(old):
        return
    a, b = shlex.quote(str(old)), shlex.quote(str(root))
    message = (f"your presets and sessions are still in {old}, but that folder is now called {root.name}.\n"
               f"To move them:\n  " + (f"mv {a}/* {b}/" if root.exists() else f"mv {a} {b}"))
    if Path(__file__).resolve().parent == old.resolve():
        message += f"\nThis script is in there too, so change your astro shortcut to {root}/{Path(__file__).name}"
    raise CameraError(message)


def all_sessions(root=None):
    """Every session folder, oldest first. The names start with the date and time."""
    root = Path(root or DEFAULT_OUT)
    return sorted(p for p in root.glob("*") if p.is_dir()
                  and re.match(r"\d{4}-\d\d-\d\d_\d{4}", p.name)) if root.exists() else []


def new_session(name):
    label = re.sub(r"[^\w.-]+", "-", name or "").strip("-.")
    return Path(DEFAULT_OUT) / (time.strftime("%Y-%m-%d_%H%M") + (f"_{label}" if label else ""))


def latest_session(purpose):
    found = all_sessions()
    if not found:
        raise CameraError(f"there is no session to {purpose} yet. Run 'shoot' first.")
    return found[-1]


def named_session(name):
    match = [p for p in all_sessions() if p.name == name] or \
            [p for p in all_sessions() if name.lower() in p.name.lower()]
    if len(match) != 1:
        raise CameraError((f"more than one session matches '{name}': " + ", ".join(p.name for p in match))
                          if match else f"no session matches '{name}'. See 'sessions' for the list.")
    return match[0]


def choose_session(args):
    """Decide which folder this command works in. Doesn't create anything."""
    if args.out:
        return Path(args.out)
    if args.session:
        return named_session(args.session)
    if args.cmd == "run" and not args.resume or args.cmd == "dials" or \
            args.cmd == "shoot" and args.kind == "lights" and not args.add:
        return new_session(args.name)
    folder = latest_session({"shoot": "add to", "run": "carry on with", "fetch": "download into", "where": "look at", "distance": "look at"}.get(args.cmd, "stack"))
    if args.cmd in ("shoot", "run"):
        started = time.mktime(time.strptime(folder.name[:15], "%Y-%m-%d_%H%M"))
        if time.time() - started > 18 * 3600:
            raise CameraError(f"the latest session is an old one ({folder.name}). "
                              f"To use it anyway, add --session {folder.name}")
    return folder


def read_runs(folder):
    try:
        return json.loads((folder / "session.json").read_text())
    except (OSError, ValueError):
        return []


def write_run(folder, run):
    """Add a run to the session's record, or update the one that started at the same time."""
    runs = [r for r in read_runs(folder) if r["started"] != run["started"]] + [run]
    (folder / "session.json").write_text(json.dumps(runs, indent=1) + "\n")


def describe(run):
    return (f"{run['seconds']:g}s" + (f" ISO {run['iso']}" if run["iso"] else "")
            + (f" f/{run['aperture']}" if run["aperture"] else ""))


def count_raws(folder):
    return sum(1 for p in folder.glob("*") if p.suffix.upper() == RAW)


def f_number(text):
    """Write an aperture the way the camera does: 4, f4 and F/4.0 all become 4.0."""
    value = float(re.sub(r"^f/?", "", str(text).strip(), flags=re.I))
    return f"{value:.1f}" if value < 10 else f"{value:g}"


def load_presets():
    """Read the presets file, writing the starter one first if there isn't one."""
    path = Path(DEFAULT_OUT) / PRESETS_FILE
    try:
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(STARTER_PRESETS)
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        text = STARTER_PRESETS                 # no access to storage, so use the originals
    book = configparser.ConfigParser(interpolation=None)
    try:
        book.read_string(text)
    except configparser.Error as e:
        raise CameraError(f"can't read {path}: {str(e).splitlines()[0]}") from None
    presets = {}
    for name in book.sections():
        block = dict(book[name])
        counts = ("frames", "darks", "flats", "bias")
        unknown = set(block) - {"seconds", "iso", "aperture", "note", *counts}
        try:
            if unknown:
                raise ValueError(f"'{sorted(unknown)[0]}' isn't a setting")
            if "seconds" not in block:
                raise ValueError("it has no 'seconds' line")
            preset = {"seconds": float(block["seconds"].rstrip('s" ')),
                      "iso": int(block["iso"]) if block.get("iso") else None,
                      "aperture": f_number(block["aperture"]) if block.get("aperture") else None,
                      "note": block.get("note", ""),
                      **{k: int(block[k]) if block.get(k) else None for k in counts}}
            if any((preset[k] or 0) < 0 for k in counts):
                raise ValueError("a number of frames can't be below 0")
            if not 1 <= preset["seconds"] <= 60:
                raise ValueError("'seconds' must be 1 to 60")
        except ValueError as e:
            raise CameraError(f"problem with [{name}] in {path}: {e}") from None
        presets[name.lower()] = preset
    return presets


def cmd_presets(cam, args):
    for name, p in load_presets().items():
        print(f"{name}: {describe(p)}" + (f"   ({p['note']})" if p["note"] else ""))
        counts = [f"{p[k]} {k}" for k in ("frames", "darks", "flats", "bias") if p[k]]
        if counts:
            print("    " + ", ".join(counts))
    print(f"\nTo change them, edit {DEFAULT_OUT}/{PRESETS_FILE}")


def cmd_sessions(cam, args):
    found = all_sessions()
    if not found:
        print("No sessions yet")
    for folder in found:
        runs = [describe(r) for r in read_runs(folder) if r["kind"] == "lights"]
        print(f"{folder.name}\n    " + ", ".join(f"{count_raws(folder / k)} {k}" for k in KINDS
                                                  if k in ("lights", "darks") or count_raws(folder / k))
              + (f", {' and '.join(dict.fromkeys(runs))}" if runs else "")
              + (", stacked" if (folder / "result.fit").exists() else ""))
        if (folder / "where.txt").exists():
            print("    " + (folder / "where.txt").read_text(encoding="utf-8").strip())
    loose = sum(count_raws(Path(DEFAULT_OUT) / kind) for kind in ("lights", "darks"))
    if loose:
        print(f"\n{loose} older files are in {DEFAULT_OUT}/lights or darks, outside any session")


def fetch_files(cam, files, folder):
    folder.mkdir(parents=True, exist_ok=True)
    need = sum(size for size, _ in files.values())
    free = shutil.disk_usage(folder).free
    if need * 1.1 > free:
        raise CameraError(f"not enough space: need {need / 1e9:.1f} GB, {free / 1e9:.1f} GB free")
    print(f"Downloading {len(files)} raw files ({need / 1e6:.0f} MB) to {folder}")
    # The OM-5 sent files faster in shooting mode, so try that first.
    fast = True
    try:
        cam.mode("rec")
    except CameraError:
        fast = False
        cam.mode("play")
    for path in sorted(files):
        target = folder / path.rsplit("/", 1)[1]
        try:
            cam.download(path, files[path][0], target)
        except Refused:
            if not fast:
                raise
            fast = False
            cam.mode("play")
            cam.download(path, files[path][0], target)


# ---- commands --------------------------------------------------------------

def cmd_probe(cam, args):
    """Look, don't touch: no pictures taken, no settings changed."""
    raw = []                                   # everything the camera said, for fault-finding
    failed = []

    def ask(path):
        data = cam.request(path, timeout=30)
        text = re.sub(r"<(Serial\d+)>.*?</", r"<\1>(removed)</", data.decode("latin-1"))
        raw.append(f"=== {path}\n{text}\n")
        return data

    def step(label, work):
        """Carry on after a failure, so one run shows as much as possible."""
        try:
            work()
        except CameraError as e:
            failed.append(label)
            print(f"  FAILED: {label}: {e}")

    def commands():
        offered = re.findall(r'<cgi\s+name="([^"]+)"', ask("/get_commandlist.cgi").decode("latin-1"))
        for name in ("switch_cammode", "get_camprop", "set_camprop", "exec_shutter", "get_imglist"):
            print(f"  {name}: {'yes' if name in offered else 'NOT OFFERED'}")
            if name not in offered and name != "exec_shutter":
                failed.append(name)
        text = raw[-1]
        print(f"  exec_takemotion offers: {' '.join(subcommands(text, 'exec_takemotion')) or '(nothing listed)'}")

    def settings():
        cam.mode("rec")
        props = read_properties(ask("/get_camprop.cgi?com=desc&propname=desclist"))
        for name in ("takemode", "drivemode", "shutspeedvalue", "isospeedvalue", "focalvalue"):
            if name in props:
                writable, value, allowed = props[name]
                print(f"  {name} = {value} ({'can be set' if writable else 'read only'})")
                print(f"      {' '.join(allowed)}")
            else:
                print(f"  {name}: not reported")

    def card():
        cam.mode("play")
        ask("/get_imglist.cgi?DIR=/DCIM")
        print(f"  raw files on card: {len(cam.raws())}")

    print("Camera:", tag("model", ask("/get_caminfo.cgi").decode("latin-1")) or "(no name given)")
    step("command list", commands)
    step("settings", settings)
    step("card", card)
    saved = keep("probe_raw.txt", "\n".join(raw))
    print(f"  full replies saved to {saved}" if saved else f"  could not save the full replies in {DEFAULT_OUT}")
    print("\nLooks usable. Next: trial" if not failed
          else f"\nProblems with: {', '.join(failed)}")


def find_method(cam):
    """Take a 1-second picture each known way, until a file turns up on the card."""
    commands = cam.request("/get_commandlist.cgi").decode("latin-1")
    settings = BASE + [("shutspeedvalue", '1"', "shutter")]
    print("Looking for a way to release the shutter")
    for method in shutter_methods(commands):
        name = method.replace("+view", " with live view")
        try:
            cam.mode("play")
            before = set(cam.files())
            cam.enter_rec(settings, method, quiet=True)
            cam.fire(method, 1)
            time.sleep(4)
            cam.wait_until_ready()
            cam.stop_view()
            cam.mode("play")
            new = set(cam.files()) - before
        except Refused as e:
            print(f"  {name}: no ({str(e).split('HTTP ')[-1]})")
            continue
        except NoFocus:
            raise
        except CameraError as e:
            print(f"  {name}: no reply ({e})")
            cam.wait_until_ready(60)
            continue
        if not new:
            print(f"  {name}: accepted, but no picture appeared")
            continue
        print(f"  {name}: WORKS ({', '.join(sorted(p.rsplit('/', 1)[1] for p in new))})")
        if not any(p.upper().endswith(RAW) for p in new):
            raise CameraError("it took a JPEG only. Set the camera to RAW, then run this again.")
        if not keep(MEMORY, method):
            print(f"  could not save that in {DEFAULT_OUT}, so it will have to be found again next time")
        return method
    raise CameraError("none of the known ways took a picture. "
                      "Check it is on manual focus with the card in, and send this output.")


def cmd_trial(cam, args):
    find_method(cam)
    print("\nReady. The camera is now set to a 1 second shutter.\n"
          "Next: shoot --preset untracked --frames 3")


def exposure(args):
    """The settings to apply: the preset, with anything given on the command line on top."""
    kind = getattr(args, "kind", "lights")
    if kind == "flats":
        # In A the camera finds the shutter speed itself, whatever the light.
        return [("takemode", "A", "mode"), BASE[1], ("isospeedvalue", str(FLAT_ISO), "ISO")] + \
               ([("focalvalue", args.aperture, "aperture")] if args.aperture else []) + \
               [("expcomp", FLAT_STOPS, "exposure compensation")]
    if kind == "bias":
        return BASE + [("shutspeedvalue", "8000", "shutter"), ("isospeedvalue", str(FLAT_ISO), "ISO")]
    settings = BASE + [("shutspeedvalue", f'{args.seconds:g}"', "shutter")]
    if args.iso:
        settings.append(("isospeedvalue", str(args.iso), "ISO"))
    if args.aperture:
        settings.append(("focalvalue", args.aperture, "aperture"))
    return settings


def warn_noise_reduction(cam):
    """The camera reports this setting but won't let it be changed over Wi-Fi."""
    value = cam.properties().get("noisereduction", (False, "off", []))[1]
    if value != "off":
        print(f"\nNoise Reduct. is {value.upper()}. Each frame can take twice as long, so you get half\n"
              "the exposure per hour. Turn it off: MENU > Custom Menu > Noise Reduct. > Off")
    return value != "off"


def cmd_setup(cam, args):
    """Apply the settings without shooting, then say what is left to do by hand."""
    print("Set over Wi-Fi")
    cam.enter_rec(exposure(args))
    print("\nPlease check these on the camera, as Wi-Fi can't see them")
    print("  RAW, manual focus, stabiliser off")
    warn_noise_reduction(cam)


def steady(cam, work):
    """Do something that is safe to repeat, starting it again if the link drops midway."""
    for attempt in range(6):
        try:
            return work()
        except NoAnswer as e:
            if attempt == 5:
                raise
            cam.rejoin(why=str(e))


def cmd_link(cam, args):
    """Call the camera once a second for a minute, to show how good the connection is."""
    model = tag("model", cam.request("/get_caminfo.cgi").decode("latin-1"))
    if not model:
        raise CameraError(f"something answered, but it isn't the camera. Check which Wi-Fi the {DEVICE} is on.")
    print(f"Connected to {model}. One dot a second: . answered, x missed")
    times, gap, longest, why = [], 0, 0, {}
    for n in range(60):
        start = time.monotonic()
        try:
            cam.request("/get_connectmode.cgi", timeout=3, tries=1)
            times.append(time.monotonic() - start)
            gap = 0
            print(".", end="", flush=True)
        except CameraError as e:
            gap += max(1, time.monotonic() - start)
            longest = max(longest, gap)
            why[str(e)] = why.get(str(e), 0) + 1
            print("x", end="", flush=True)
        if n == 29:
            print()
        time.sleep(max(0, 1 - (time.monotonic() - start)))
    print(f"\n{len(times)} of 60 answered, longest gap {longest:.0f}s")
    if times:
        times.sort()
        print(f"Reply time: usually {times[len(times) // 2] * 1000:.0f} ms, slowest {times[-1] * 1000:.0f} ms")
    for reason, count in why.items():
        print(f"  {count} x {reason}")


def cmd_speed(cam, args):
    """Download one raw over and over, showing the speed every 5 seconds. Keeps nothing."""
    def look():
        cam.mode("play")
        return cam.raws()

    raws = steady(cam, look)
    if not raws:
        raise CameraError("there are no raw files on the card to test with")
    path = max(raws, key=lambda p: (raws[p][1], p))
    cam.mode("rec")
    if not args.no_ping:
        cam.keep_awake()
    print(f"Sending {path.rsplit('/', 1)[1]} repeatedly for {args.minutes:g} min, then finishing the last one."
          + ("\nIf it slows down, touch the phone's screen and see if it recovers." if PHONE else ""))
    began = tick = time.monotonic()
    moved = 0
    while time.monotonic() - began < args.minutes * 60:
        conn = http.client.HTTPConnection(cam.host, cam.port, timeout=30)
        try:
            conn.request("GET", path, headers={"User-Agent": "OI.Share v2", "Host": cam.host,
                                               "Connection": "close"})
            reply = conn.getresponse()
            if reply.status != 200:
                raise CameraError(f"the camera refused the file (HTTP {reply.status})")
            while block := reply.read1(64 * 1024):      # always to the end, never cut off
                moved += len(block)
                now = time.monotonic()
                if now - tick >= 5:
                    rate = moved / 1e6 / (now - tick)
                    print(f"  {cam.clock()}  {rate:4.2f} MB/s  {'#' * round(rate * 20)}", flush=True)
                    tick, moved = now, 0
        except (OSError, http.client.HTTPException) as e:
            print(f"  {cam.clock()}  stopped: {e}", flush=True)
            cam.wait_until_ready(120)
            tick, moved = time.monotonic(), 0
        finally:
            conn.close()


def expose(cam, method, args, frame, courier):
    """Take one picture, sending earlier ones to the phone while the shutter is open.

    Returns True if the camera autofocused for it.
    """
    problem, focused = [], []

    def shoot():
        try:
            focused.append(cam.fire_when_free(method, args.seconds))
        except CameraError as e:
            problem.append(e)

    began = time.monotonic()
    cam.asked = began
    shot = threading.Thread(target=shoot, daemon=True)
    shot.start()
    if courier and courier.queue and args.wait != "separate":
        # A refusal comes back at once, so 2 quiet seconds mean the shutter is open.
        while shot.is_alive() and time.monotonic() - cam.asked < 2:
            time.sleep(0.2)
        if shot.is_alive():
            courier.work(None if args.wait else cam.asked + args.seconds - 1.5)
    shot.join()
    if problem:
        raise problem[0]
    # The camera times the exposure itself; we only wait for it to end.
    time.sleep(max(0.0, frame - (time.monotonic() - max(began, cam.asked))))
    cam.wait_until_ready()
    return focused[0]


def ask(prompt):
    """Wait for an answer. Anything typed earlier is dropped, so a stray Enter can't count."""
    if sys.stdin.isatty():
        try:
            import termios
            termios.tcflush(sys.stdin, termios.TCIFLUSH)
        except (ImportError, OSError):
            pass
        print("\a", end="")                    # Termux buzzes, in case you've wandered off
    try:
        return input(prompt).strip().lower()
    except EOFError:
        raise CameraError("nobody there to answer") from None


def wait_for_focus(problem, kind):
    """Give the chance to switch to manual focus, which can't be seen or changed over Wi-Fi."""
    print("\nThe camera couldn't focus, so it is on autofocus. Switch it to manual focus.\n"
          "If you have to turn it off and on to do that, rejoin its Wi-Fi afterwards.")
    if kind == "lights":
        print("Then focus on the stars by hand.")
    else:
        print("The lights may have been refocused between frames too, so check that they are sharp."
              + (" Leave the lens cap on." if kind != "flats" else ""))
    try:
        ask("Press Enter to try again, or Ctrl+C to end this stage: ")
    except CameraError:                        # nobody there to answer
        raise problem from None


def keep_autofocus():
    """The first light was autofocused. Returns True to carry on like that, or False to start again."""
    print("\nThe camera autofocused for that picture, and would do so before every one. Switch it to manual\n"
          "focus, then focus on the stars by hand. That first picture won't be used.\n"
          "If you have to turn it off and on to do that, rejoin its Wi-Fi afterwards.")
    try:
        while (answer := ask("Press Enter to start the lights again, or c to carry on with autofocus: ")) not in ("", "c"):
            pass
    except CameraError:                        # nobody there, and autofocused lights are better than none
        print("\nNobody answered, so carrying on with autofocus")
        return True
    return answer == "c"


def take(cam, args, ready=False):
    """Shoot one set of frames. Returns the new raws on the card, {path: (size, when)}."""
    kind = args.kind
    out = args.folder / kind
    method = recall(MEMORY) or find_method(cam)
    settings = exposure(args)

    def look():
        cam.mode("play")
        return cam.raws()

    if not args.no_ping:
        cam.keep_awake()
    before = steady(cam, look)
    out.mkdir(parents=True, exist_ok=True)     # only now, so a failed start leaves no empty folder
    for old in out.glob("*.part"):             # leftovers from a run that was cut short
        old.unlink()
    if not ready:
        print(f"Session: {args.folder.name}")
    # "after" lets a later --resume work out which files are ours if this is cut short.
    run = {"started": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": kind, "asked": args.frames, "taken": 0,
           "seconds": args.seconds, "iso": FLAT_ISO if kind in ("flats", "bias") else args.iso, "aperture": args.aperture, "preset": args.preset,
           "after": max(((when, path) for path, (_, when) in before.items()), default=None)}
    if getattr(args, "plan", None):
        run["plan"] = args.plan
    write_run(args.folder, run)
    if kind != "lights" and not ready:
        ask(GET_READY[kind] + "\nPress Enter when ready ")
    print("Settings")
    steady(cam, lambda: cam.enter_rec(settings, method))
    slow = kind in ("lights", "darks") and warn_noise_reduction(cam)
    frame = args.seconds * (2 if slow else 1) + args.gap
    if slow or not ready:
        print(f"\nAbout {max(1, round(args.frames * (frame + 1) / 60))} min for {args.frames} frames")
    live = (args.live or args.wait) and not args.no_download
    every = args.preview_every or args.every
    courier = Courier(cam, out, every) if live else None
    if courier and every == 1 and not args.wait and not courier.fits(args.seconds - 4):
        print(f"A raw takes about {Courier.SIZE / cam.rate:.0f}s to send, too long to fit in these exposures, so\n"
              "the downloads will come at the end. Add --wait to hold each frame until the last has\n"
              "arrived, or --every 10 to have a few sent as you go.")
        courier = None
    if args.delay:
        print(f"Starting in {args.delay}s")
        time.sleep(args.delay)

    preview = Preview(args.folder) if args.preview and courier and kind == "lights" else None
    n = lost = refused = 0
    try:
        while n < args.frames:
            try:
                focused = expose(cam, method, args, frame, courier)
                refused = 0
            except Refused:
                refused += 1                   # it may have slipped out of shooting mode
                if refused > 2:
                    raise
                steady(cam, lambda: cam.enter_rec(settings, method, quiet=True))
                continue
            except NoFocus as e:
                wait_for_focus(e, kind)
                steady(cam, lambda: cam.enter_rec(settings, method, quiet=True))
                continue
            except NoAnswer as e:
                lost += 1
                if lost > 20:
                    raise
                cam.rejoin(why=str(e))                   # a frame may or may not have been saved
                steady(cam, lambda: cam.enter_rec(settings, method, quiet=True))
                if courier:
                    courier.last = None        # names can't be predicted any more
                continue
            n += 1
            print(f"  {cam.clock()} frame {n}/{args.frames}", flush=True)
            if n == 1:
                # The camera can say OK without taking a picture, so look for the file.
                time.sleep(2)
                card = steady(cam, look)
                new = sorted(set(card) - set(before))
                if not new:
                    raise CameraError("the first frame made no raw file. Check manual focus, "
                                      "RAW quality and that the card isn't full.")
                if focused and kind == "lights" and not keep_autofocus():
                    # Count from here instead, so that picture stays on the card but isn't one of ours.
                    before, n = card, 0
                    run["after"] = max((when, path) for path, (_, when) in card.items())
                    write_run(args.folder, run)
                    steady(cam, lambda: cam.enter_rec(settings, method, quiet=True))
                    continue
                if courier:
                    courier.finished(new[-1])
                if args.frames > 1:
                    steady(cam, lambda: cam.enter_rec(settings, method, quiet=True))
            elif courier:
                courier.finished()
            if courier and (args.wait == "separate" or not args.wait and courier.every > 1
                            and not courier.fits(args.seconds - 4)):
                courier.work()                 # nothing else is going on while this one is sent
    except KeyboardInterrupt:
        print("\nStopped early. Keeping what was taken.")
        cam.wait_until_ready(int(frame) + 40)
    finally:
        if preview:
            preview.finish()
        if kind == "flats":
            cam.stop_brightening()

    cam.stop_view()
    time.sleep(2)
    new = {p: v for p, v in steady(cam, look).items() if p not in before}
    print(f"{len(new)} new raw files on the card")
    write_run(args.folder, {**run, "taken": len(new), "files": sorted(new)})
    return new


def bring(cam, wanted, out):
    """Download whichever of these the phone doesn't already have."""
    here = {p for p in wanted if (out / p.rsplit("/", 1)[1]).exists()
            and (out / p.rsplit("/", 1)[1]).stat().st_size == wanted[p][0]}
    if here:
        print(f"{len(here)} {out.name} already on the {DEVICE}")
    if len(here) < len(wanted):
        fetch_files(cam, {p: v for p, v in wanted.items() if p not in here}, out)


SIRIL = []
NO_SIRIL = "can't find Siril" + (", here or in Termux's Ubuntu" if PHONE else "")


def siril_command():
    """How to start Siril: directly, or from Termux by way of Ubuntu. [] if it isn't there."""
    if not SIRIL:
        for way in (["siril-cli"], ["proot-distro", "login", "ubuntu", "--", "siril-cli"]):
            try:
                if shutil.which(way[0]) and not subprocess.run(
                        way + ["--version"], timeout=60, stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
                    SIRIL.extend(way)
                    break
            except (OSError, subprocess.SubprocessError):
                pass
    return SIRIL


def siril_run(folder, work, script):
    """The command that runs a Siril script in a folder, using a copy of Siril's settings.

    Siril saves set16bits and cd for good, so without the copy they would change your own Siril.
    """
    kept = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "siril"
    copy = work / "settings.ini"
    try:
        newest = max(kept.glob("config*.ini"), key=lambda p: p.stat().st_mtime)
        copy.write_bytes(newest.read_bytes())
    except (OSError, ValueError):
        copy.write_text("")                    # Siril fills in its usual settings
    return [*siril_command(), "-i", str(copy), "-d", str(folder), "-s", str(script)]


def ubuntu(program):
    """The same way in as for Siril, but for another program."""
    return [*siril_command()[:-1], program]


def has_solver():
    try:
        return bool(siril_command()) and not subprocess.run(
            ubuntu("solve-field") + ["--help"], timeout=60, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
    except (OSError, subprocess.SubprocessError):
        return False


def solver_steps(picture, near=None):
    """Match the stars to a catalogue, for any lens. Works offline, and cleans up in /tmp.

    near is the (RA, Dec, width) in degrees of a picture taken with the same lens of about the same place,
    which makes it many times quicker.
    """
    low, high, where = 1, 100, []
    if near:
        low, high = 0.9 * near[2], 1.1 * near[2]
        where = ["--ra", str(near[0]), "--dec", str(near[1]), "--radius", str(max(10, near[2]))]
    return [*ubuntu("solve-field"), "--no-plots", "--overwrite", "--no-remove-lines", "--uniformize", "0",
            "--downsample", "2", "--cpulimit", "120", "--scale-units", "degwidth", "--scale-low", str(low),
            "--scale-high", str(high), *where, "--dir", "/tmp/om5astro", str(picture)]


def field_centre(log):
    """'RA 00h 42m 44s, Dec +41 16 08 ...' from the solver's output, or ''."""
    at = re.search(r"Field center: \(RA H:M:S, Dec D:M:S\) = \((\d+):(\d+):([\d.]+), ([+-]?\d+):(\d+):([\d.]+)\)", log)
    size = re.search(r"Field size: ([\d.]+) x ([\d.]+) (\w+)", log)
    if not at:
        return ""
    text = f"RA {at[1]}h {at[2]}m {float(at[3]):02.0f}s, Dec {at[4]}\u00b0 {at[5]}' {float(at[6]):02.0f}\""
    if size:
        text += f" ({float(size[1]):.1f} x {float(size[2]):.1f} {size[3]} across)"
    return text


def read_solution(folder, log):
    """The same, kept in where.txt."""
    text = field_centre(log)
    if text:
        (folder / "where.txt").write_text(text + "\n", encoding="utf-8")
    return text


def need_solver():
    if not siril_command():
        raise CameraError(NO_SIRIL + " (apt install siril)")
    if not has_solver():
        raise CameraError("the star matcher isn't installed. In Ubuntu, on home Wi-Fi:\n"
                          "  apt install -y --no-install-recommends astrometry.net astrometry-data-tycho2")


def output(command):
    """What a command prints."""
    return subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, errors="replace").stdout


def sketch(folder, light, picture):
    """Save a half-size JPEG of one light. picture is its path without the .jpg. Returns how many stars it has."""
    work = folder / "quick"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir()
    (work / "one.ssf").write_text(f"requires 1.2.0\nset16bits\ncd quick\nload ../lights/{light.name}\n"
                                  f"extract_Green\nload Green_{light.stem}\nfindstar\nautostretch\n"
                                  f"savejpg {picture} 90\nclose\n")
    stars = re.search(r"Found (\d+) .*stars", output(siril_run(folder, work, work / "one.ssf")))
    shutil.rmtree(work, ignore_errors=True)
    return int(stars[1]) if stars else 0


class Solved:
    """A picture whose stars have been matched, so it knows which pixel a place in the sky is at."""
    def __init__(self, folder, picture, near=None):
        self.picture, self.scale, stars = picture, 1, None
        if picture.suffix.upper() == RAW:
            self.scale, jpeg = 2, folder / f"solve-{picture.stem}.jpg"        # a sketch is half-size
            stars = sketch(folder, picture, f"../{jpeg.stem}")
        else:
            jpeg = picture
        # On a cloudy light the solver would spend two minutes trying to match the noise.
        log = output(solver_steps(jpeg, near)) if jpeg.exists() and (stars is None or stars >= 6) else ""
        if jpeg != picture:
            jpeg.unlink(missing_ok=True)
        self.centre = field_centre(log)
        self.wcs = f"/tmp/om5astro/{jpeg.stem}.wcs"
        about = output([*ubuntu("wcsinfo"), self.wcs]) if self.centre else ""
        found = dict(re.findall(r"^(\w+) (-?[\d.]+)$", about, re.M))
        width, height, scale, ra, dec = (float(found.get(k, 0)) for k in
                                         ("imagew", "imageh", "pixscale", "ra_center", "dec_center"))
        self.width, self.height = self.scale * width, self.scale * height
        self.near = ra, dec, width * scale / 3600

    def pixel(self, place):
        """(x, y) in the full-size picture, from its top left corner. Beyond its edges too, but None if far away."""
        at = re.search(r"pixel \((-?[\d.]+), (-?[\d.]+)\)",
                       output([*ubuntu("wcs-rd2xy"), "-w", self.wcs, "-r", str(place[0]), "-d", str(place[1])]))
        return tuple(self.scale * (float(v) - 1) + (self.scale - 1) / 2 for v in at.groups()) if at else None

    def shows(self, place):
        at = self.pixel(place)
        return bool(at) and 0 <= at[0] < self.width and 0 <= at[1] < self.height


def newest_pictures(folder):
    """The finished stack and the preview, or the newest light if that has arrived since."""
    lights = sorted(p for p in folder.glob("lights/*") if p.suffix.upper() == RAW)
    since = lights[-1].stat().st_mtime if lights else 0
    stacks = [p for p in (folder / "preview.jpg", folder / "live.jpg") if p.exists() and p.stat().st_mtime >= since]
    return stacks or lights[-1:]


def solve_newest(folder):
    """Match the stars in a session's newest picture, and keep where that is in where.txt."""
    print(f"Session: {folder.name}", flush=True)
    pictures = newest_pictures(folder)
    if not pictures:
        raise CameraError("there are no pictures in it yet")
    solved = next((s for s in (Solved(folder, p) for p in pictures) if s.width), None)
    if not solved:
        raise CameraError(f"couldn't match the stars in {pictures[0].name}. It needs a dozen or so sharp ones, "
                          "without trails or cloud")
    (folder / "where.txt").write_text(solved.centre + "\n", encoding="utf-8")
    return solved


def cmd_where(cam, args):
    """Say where a session's pictures point."""
    need_solver()
    solved = solve_newest(args.folder.resolve())
    print(f"The centre of {solved.picture.name} is\n  {solved.centre}")


def find_object(name):
    """(its name, (RA, Dec)) from the lists of Messier, NGC, IC and Sharpless objects that come with Siril, or None."""
    def plain(text):
        return re.sub(r"[^a-z0-9]", "", text.lower())

    wanted = re.sub(r"^messier(?=\d)", "m", plain(name))
    for line in output([*ubuntu("cat"), *(f"/usr/share/siril/catalogue/{kind}.{ending}"
                                          for kind in ("messier", "ngc", "ic", "sh2") for ending in ("csv", "txt"))]).splitlines():
        try:
            if ";" in line:                    # Siril 1.2: M1;5.5755480;+;22.014467;6;8.4;Crab nebula;NGC1952/Sh2-244;
                code, ra, sign, dec, _, _, called, others = line.split(";")[:8]
                place, names = (float(ra) * 15, float(sign + dec)), [called, *others.split("/")]
            else:                              # Siril 1.4: M1,83.63322,22.014467,6,8.4,Crab nebula/NGC1952/Sh2-244
                code, ra, dec, *rest = line.split(",")
                place, names = (float(ra), float(dec)), rest[-1].split("/") if rest else []
        except ValueError:                     # a heading, or a file that this version doesn't have
            continue
        if wanted and wanted in map(plain, [code, *names]):
            return ", ".join([code, *(n for n in names[:1] if re.search("[a-z]{3}", n))]), place
    return None


def find_target(text):
    """(name, (RA, Dec)) from an object's name or a position, or None."""
    if re.match(r"\s*(?!ra\b)[a-z]", text, re.I):
        return find_object(text)               # first, or Sh2-50 could pass for a position
    place = read_place(text)
    return ("", place) if place else None


def between(a, b):
    """Degrees across the sky from one (RA, Dec) to another."""
    return math.degrees(2 * math.asin(min(1, math.dist(sky(a), sky(b)) / 2)))


def sky(place):
    ra, dec = map(math.radians, place)
    return math.cos(dec) * math.cos(ra), math.cos(dec) * math.sin(ra), math.sin(dec)


def ra_change(a, b):
    """Degrees of RA from one (RA, Dec) to another, the short way round."""
    return (b[0] - a[0] + 180) % 360 - 180


def part_way(a, b, degrees):
    """The (RA, Dec) this far from a, in the direction of b."""
    whole, part = math.radians(between(a, b)), math.radians(degrees)
    x, y, z = ((math.sin(whole - part) * i + math.sin(part) * j) / math.sin(whole) for i, j in zip(sky(a), sky(b)))
    return math.degrees(math.atan2(y, x)) % 360, math.degrees(math.asin(max(-1, min(1, z))))


def how_far(solved, target):
    """Lines saying how far a target is from the centre of a picture, and how to move the camera to it."""
    centre, (width, height) = solved.near[:2], (solved.width, solved.height)
    far = between(centre, target)
    lines = [f"RA:       {ra_change(centre, target):+.2f}\u00b0", f"Dec:      {target[1] - centre[1]:+.2f}\u00b0", f"Distance: {far:.2f}\u00b0 in all"]
    if far < 0.01:
        return lines + ["Move:     no need, it's at the centre"]
    if far > 3 * solved.near[2]:
        return lines + ["Move:     it's a long way outside the picture, so go by the RA and Dec"]
    inside = solved.shows(target)
    # A match is only good in and around the picture, so further out the direction comes from a point nearby.
    x, y = solved.pixel(target if inside else part_way(centre, target, solved.near[2] / 10))
    x, y = x - (width - 1) / 2, y - (height - 1) / 2
    if not inside:
        x, y = (v / math.hypot(x, y) * far / solved.near[2] * width for v in (x, y))
    return lines + [f"Move:     {'down' if y > 0 else 'up'} {abs(y) / height:.0%} of the picture's height and "
                    f"{'right' if x > 0 else 'left'} {abs(x) / width:.0%} of its width"
                    + ("" if inside else " (it's outside the picture)")]


def cmd_distance(cam, args):
    """Say how far a target is from where a session's pictures point."""
    need_solver()
    text = " ".join(args.target)
    while True:
        target = find_target(text or ask("Target, such as M31, NGC7000 or 05h 35m 17.3s -05\u00b0 23' 28\": "))
        if target:
            break
        problem = "that isn't an RA and a Dec, or an object in Siril's lists (Messier, NGC, IC and Sh2)"
        if text:
            raise CameraError(problem)
        print(f"  {problem[0].upper()}{problem[1:]}")
    name, place = target
    solved = solve_newest(args.folder.resolve())
    print(f"Target:   {show_place(*place)}{f'  ({name})' if name else ''}\n"
          f"Centre:   {show_place(*solved.near[:2])}  ({solved.picture.name})")
    print("\n".join(how_far(solved, place) + dial_turns(solved.near[:2], place)))


# ---- a geared head on the tracker --------------------------------------------

def dial_turns(centre, target):
    """[a line saying how far to turn each dial], or [] if 'dials' hasn't measured them."""
    size = {name: float(v) for name, v in re.findall(r"^(pan|tilt) = ([+-]?\d+\.\d+)$", recall(DIALS), re.M)}
    if not size.get("pan") or not size.get("tilt"):
        return []
    turns = {"pan": ra_change(centre, target) / size["pan"], "tilt": (target[1] - centre[1]) / size["tilt"]}
    if max(map(abs, turns.values())) < 0.005:
        return []
    return ["Dials:    " + ", ".join(
        f"{name} {abs(t):.2f} turns" + ("" if abs(t) < 0.005 else " clockwise" if t > 0 else " anticlockwise")
        for name, t in turns.items())
        + (" (move it most of the way by hand)" if max(map(abs, turns.values())) > 3 else "")]


def measure_dials(start, panned, tilted):
    """What one turn of each dial does, from where the pictures before and after point: degrees of RA, and of Dec."""
    pan, tilt = ra_change(start, panned), tilted[1] - panned[1]
    sideways = ra_change(panned, tilted) * math.cos(math.radians(tilted[1]))
    for name, moves, moved, other, strayed in (("pan", "RA", pan, "Dec", panned[1] - start[1]),
                                               ("tilt", "Dec", tilt, "RA", sideways)):
        if abs(moved) < 0.2:
            raise CameraError(f"the {name} dial should change the {moves}, but it changed by only {abs(moved):.2f}\u00b0. "
                              "Was it the right dial?")
        if abs(strayed) > max(0.05, 0.05 * abs(moved)):
            raise CameraError(f"the {name} dial should only change the {moves}, but the view moved {abs(strayed):.2f}\u00b0 in "
                              f"{other} too.\nCheck that the tracker is aligned and running, that the head is screwed "
                              "straight onto it\nwith nothing angled in between, and that you aren't pointing close to "
                              "the pole. Then start again")
    return pan, tilt


def cmd_dials(cam, args):
    """Measure what the dials of a geared head do, from pictures taken before and after turning each one."""
    need_solver()
    print("This finds out how far each dial of a geared head moves the view, and which way. It takes three pictures.\n"
          "The head must be screwed straight onto the tracker, and the tracker must be aligned and running.\n"
          "Point at some stars, and mark both dials so that you can tell when they have gone round once.")
    ask("Press Enter when ready ")
    places, near, lights = [], None, args.folder / "lights"
    for dial in ("", "pan", "tilt"):
        if dial:
            ask(f"\nTurn the {dial} dial one full turn clockwise, as you look at the dial, and leave the other alone.\n"
                "Press Enter when done ")
        while True:
            new = take(cam, args, ready=bool(places))
            if not new:
                raise CameraError("no picture was taken")
            bring(cam, new, lights)
            solved = Solved(args.folder.resolve(), lights / max(new).rsplit("/", 1)[1], near)
            if solved.width:
                break
            near = None                        # in case it moved further than expected
            ask("Couldn't match the stars in that picture. It needs a dozen or so sharp ones, without trails or cloud.\n"
                "Press Enter to take it again without turning anything, or Ctrl+C to stop ")
        near = solved.near
        places.append(near[:2])
        print(f"The centre is {show_place(*places[-1])}")
    pan, tilt = measure_dials(*places)
    if not keep(DIALS, f"pan = {pan:+.3f}\ntilt = {tilt:+.3f}\n"):
        raise CameraError(f"couldn't save the result in {DEFAULT_OUT}")
    print(f"\nOne turn clockwise:\n  pan   {pan:+.2f}\u00b0 in RA\n  tilt  {tilt:+.2f}\u00b0 in Dec\n"
          "From now on, 'distance' says how far to turn each dial.")


class Preview:
    """Restacks the lights that have arrived, in the background. It never holds up the shooting.

    It uses half-size frames in one colour, without darks or flats, so it is quick and rough.
    """
    def __init__(self, folder):
        self.folder = folder.resolve()
        self.work = self.folder / "quick"      # only ever holds this class's temporary files
        shutil.rmtree(self.work, ignore_errors=True)
        self.quit, self.job = threading.Event(), None
        self.seen, self.total, self.lost = set(), 0, 0
        self.tries = 4                         # goes at finding where the camera points
        self.thread = threading.Thread(target=self.watch, daemon=True)
        self.thread.start()

    def watch(self):
        while not self.quit.wait(2):
            names = [p.name for p in sorted((self.folder / "lights").glob("*"))
                     if p.suffix.upper() == RAW and p.name not in self.seen]
            if names:
                self.seen.update(names)
                try:
                    self.update(names)
                except (OSError, ValueError) as e:
                    print(f"      Preview: {e}", flush=True)

    def update(self, names):
        self.work.mkdir(exist_ok=True)
        for old in {*self.work.glob("*.seq"), *self.work.glob("r_q_*")}:
            old.unlink()                       # or Siril would only see the frames it knew last time
        steps = ["requires 1.2.0", "set16bits", "cd quick"]
        for n, name in enumerate(names, self.total + 1):
            steps += [f"load ../lights/{name}", "extract_Green",
                      f"load Green_{name.rsplit('.', 1)[0]}", f"save q_{n:05d}"]
        self.total = total = self.total + len(names)
        if total > 1:
            steps += ["register q_", "stack r_q_ rej 3 3 -norm=addscale -output_norm -out=sofar", "load sofar"]
        steps += ["autostretch", "savejpg ../live 90", "close"]
        script = self.work / "quick.ssf"
        script.write_text("\n".join(steps) + "\n")
        log = self.start(siril_run(self.folder, self.work, script))
        if self.job.returncode < 0:            # told to stop by finish()
            return
        used = re.search(r"Total: \d+ failed, (\d+) registered", log)
        used = int(used[1]) if used else 0
        wide = re.findall(r"FWHM:\s+([\d.]+)", log)
        worked = "Script execution finished successfully" in log
        if worked:
            width = 2 * float(sorted(wide, key=float)[len(wide) // 2]) if wide else 0
            note = f", stars about {width:.1f} pixels wide" if wide else ""
            print(f"      Preview: {total if total == 1 else used} of {total} lights in live.jpg{note}", flush=True)
        if total > 1 and total - used > self.lost:
            print("      Preview: a new light couldn't be lined up. Check for cloud, dew, focus or a "
                  "knocked tripod", flush=True)
        self.lost = total - used if total > 1 else 0
        if self.quit.is_set():
            return
        if worked and self.tries:
            self.locate()
        elif not worked and total > 1 and (not used or total > 2):
            # They are all lined up with the first, so if that was cloudy nothing will ever match.
            print("      Preview: starting again from the newest light", flush=True)
            for old in self.work.glob("q_*.fit"):
                old.unlink()
            self.total = self.lost = 0
            self.update(names[-1:])

    def locate(self):
        """Say where the camera points, once. A cloudy or blurred first frame gets a few more goes."""
        if self.tries == 4 and not has_solver():
            self.tries = 0
            return
        self.tries -= 1
        found = read_solution(self.folder, self.start(solver_steps(self.folder / "live.jpg")))
        if found:
            self.tries = 0
            print(f"      Pointing at {found}", flush=True)
        elif not self.tries and self.job.returncode >= 0:
            print("      Couldn't work out where the camera is pointing. Check the focus, and for cloud", flush=True)

    def start(self, command):
        """Run something at low priority and return what it printed."""
        nice = ["nice", "-n", "10"] if shutil.which("nice") else []
        self.job = subprocess.Popen([*nice, *command], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, errors="replace", start_new_session=True)
        return self.job.communicate()[0]

    def finish(self):
        """Stop, giving any preview that's being made a little time to finish."""
        self.quit.set()
        self.thread.join(20)
        if self.job and self.job.poll() is None:
            try:
                os.killpg(self.job.pid, signal.SIGTERM)
            except OSError:
                pass
        self.thread.join(10)
        shutil.rmtree(self.work, ignore_errors=True)


def cmd_shoot(cam, args):
    new = take(cam, args)
    out = args.folder / args.kind
    if args.no_download:
        print(f"Copy them to {out}")
        return
    bring(cam, {p: new[p] for p in sorted(new)[::args.every]}, out)
    if args.stack:
        cmd_stack(cam, args)


# ---- a whole session -------------------------------------------------------

def already_taken(cam, folder):
    """{kind: {path: (size, when), or None if it has left the card}} from the session's record."""
    def look():
        cam.mode("play")
        return cam.raws()

    raws, runs = steady(cam, look), read_runs(folder)
    order = sorted((when, path) for path, (_, when) in raws.items())
    mark = [((tuple(r["after"][0]), r["after"][1]) if r.get("after") else ()) for r in runs]
    found = {kind: {} for kind in KINDS}
    for i, run in enumerate(runs):
        if "files" not in run and "after" in run:
            # It was cut short, so its files are those saved between it and the run after it.
            end = mark[i + 1] if i + 1 < len(runs) else None
            run["files"] = [k[1] for k in order if k > mark[i] and (end is None or k <= end)][:run["asked"]]
            write_run(folder, {**run, "taken": len(run["files"])})
        found[run["kind"]].update({p: raws.get(p) for p in run.get("files", [])})
    return found


def minutes(kind, count, args):
    each = (args.seconds if kind in ("lights", "darks") else 1) + args.gap + 1
    return f"about {max(1, round(count * each / 60))} min"


def cmd_run(cam, args):
    """Every stage in turn, asking before each, with the downloads at the end."""
    plan = args.plan["frames"]
    name = f"--out {args.out}" if args.out else f"--session {args.folder.name}"
    again = f"python3 {Path(__file__).resolve()} run --resume {name}"
    try:
        if not args.no_ping:
            cam.keep_awake()
        have = already_taken(cam, args.folder) if args.resume else {kind: {} for kind in KINDS}
        todo = [k for k in ORDER if plan[k] > len(have[k])]
        what = {"lights": describe(vars(args)), "darks": "same settings, lens cap on",
                "bias": "lens cap on", "flats": "plain, even light"}
        print(f"Session: {args.folder.name}")
        for kind in ORDER:
            if kind in todo:
                left = plan[kind] - len(have[kind])
                print(f"  {left} {'more ' if have[kind] else ''}{kind}: {what[kind]}, {minutes(kind, left, args)}")
            elif plan[kind]:
                print(f"  {kind}: done")
        if todo and not (args.no_download or args.live or args.wait):
            count = sum(plan[k] - len(have[k]) for k in todo)
            print(f"  then {count} raws to download, "
                  f"roughly {max(1, round(count * Courier.SIZE / cam.rate / 60))} min")
        if plan["flats"] and not plan["bias"] and not find_bias(args.folder):
            print("  The flats won't be used without bias frames, and there are none yet")

        for i, kind in enumerate(todo, 1):
            left = plan[kind] - len(have[kind])
            print(f"\n---- Stage {i} of {len(todo)}: {left} {kind}, {minutes(kind, left, args)} ----")
            capped = kind == "bias" and have["darks"] and i > 1 and todo[i - 2] == "darks"
            print("Leave the lens cap on." if capped else GET_READY[kind])
            old = find_bias(args.folder) if kind == "bias" and not have["bias"] else None
            if old:
                print(f"You already have {count_raws(old)} from {old.parent.name}: type s to use those.")
            while (answer := ask("Enter when ready, s to skip, q to finish here: ")) not in ("", "s", "q", "y"):
                pass
            if answer == "q":
                break
            if answer == "s":
                continue
            quick = kind in ("bias", "flats")  # over in a moment, so nothing is sent during them
            stage = argparse.Namespace(**{**vars(args), "kind": kind, "frames": left,
                                          "seconds": 1 if quick else args.seconds,
                                          "live": args.live and not quick
                                          and not (args.preview_every and kind == "darks"),
                                          "wait": None if quick else args.wait})
            have[kind].update(take(cam, stage, ready=True))

        total = sum(len(v) for v in have.values())
        if not total:
            print("\nNothing was taken")
            return
        if todo:
            print("\nThat's the shooting finished.")
        missing = [k for k in ORDER if plan[k] > len(have[k]) and not (k == "bias" and find_bias(args.folder))]
        if args.no_download:
            for kind in ORDER:
                names = sorted(p.rsplit("/", 1)[1] for p in have[kind])
                if names:
                    print(f"  {kind}: {names[0]} to {names[-1]} ({len(names)})")
            print(f"Copy each kind to its own folder in {args.folder}\nor download them later with: {again}")
        else:
            print(f"You can pack up, but keep the camera on and near the {DEVICE} until this is done.")
            for kind in ORDER:
                bring(cam, {p: v for p, v in have[kind].items() if v}, args.folder / kind)
            print(f"Everything is on the {DEVICE}")
        if missing:
            print(f"Still to take: {', '.join(missing)}. To do that later: {again}")
    except (CameraError, KeyboardInterrupt) as e:
        if (args.folder / "session.json").exists():
            print(f"\nWhat has been taken is safe on the card. To carry on from here:\n  {again}")
        raise e
    if args.stack:
        cmd_stack(cam, args)


def cmd_fetch(cam, args):
    def look():
        cam.mode("play")
        return cam.raws()

    cam.keep_awake()
    raws = steady(cam, look)
    latest = sorted(raws, key=lambda p: (raws[p][1], p))[-args.last:]
    fetch_files(cam, {p: raws[p] for p in latest},
                args.folder / args.kind)


def find_bias(folder):
    """This session's bias frames, or the newest from any other: they change very little."""
    for place in [folder] + all_sessions()[::-1]:
        if count_raws(place / "bias") >= 3:
            return (place / "bias").resolve()
    return None


def taken_at(raw):
    """When a raw was taken, and whether that is UTC, from the EXIF data inside it."""
    try:
        with open(raw, "rb") as f:
            def entries(at):
                f.seek(at)
                block = f.read(12 * struct.unpack("<H", f.read(2))[0])
                return {tag: value for tag, _, _, value in struct.iter_unpack("<HHII", block)}

            def text(at, size):
                f.seek(at)
                return f.read(size).decode("latin-1")

            f.seek(4)
            exif = entries(entries(struct.unpack("<I", f.read(4))[0])[0x8769])
            when = datetime.strptime(text(exif[0x9003], 19), "%Y:%m:%d %H:%M:%S")
            ahead = re.fullmatch(r"([+-]\d\d):(\d\d)", text(exif[0x9011], 6) if 0x9011 in exif else "")
    except (OSError, KeyError, ValueError, struct.error):
        raise CameraError(f"{raw.name} doesn't say when it was taken") from None
    if ahead:
        when -= timedelta(minutes=60 * int(ahead[1]) + int(ahead[1][0] + ahead[2]))
    return when, bool(ahead)


def read_place(text):
    """(RA, Dec) in degrees from 05h 35m 17.3s -05\u00b0 23' 28", 05:35:17.3 -05:23:28 or 83.822 -5.391. Or None."""
    text = re.sub(r"j2000(\.0)?", "", text.lower()).replace("\u2212", "-")
    parts = re.findall(r"[+-]?\d+(?:\.\d+)?", text)
    if len(parts) not in (2, 4, 6):
        return None
    half = len(parts) // 2
    numbers = [abs(float(p)) for p in parts]
    ra, dec = (sum(n / 60 ** i for i, n in enumerate(half_of)) for half_of in (numbers[:half], numbers[half:]))
    if half > 1 or "h" in text:                # hours, not degrees
        ra *= 15
    if any(p[0] == "-" for p in parts[:half] + parts[half + 1:]) or ra >= 360 or dec > 90 \
            or any(n >= 60 for n in numbers[1:half] + numbers[half + 1:]):
        return None
    return ra, -dec if parts[half][0] == "-" else dec


def show_place(ra, dec):
    tenths, seconds = round(ra * 2400) % 864000, round(abs(dec) * 3600)
    return (f"{tenths // 36000:02d}h {tenths // 600 % 60:02d}m {tenths % 600 / 10:04.1f}s "
            f"{'-' if dec < 0 else '+'}{seconds // 3600:02d}\u00b0 {seconds // 60 % 60:02d}' {seconds % 60:02d}\"")


def read_alignment(seq, count):
    """A Siril .seq file's text, its reference light, and the nine numbers of each light that carry its pixels to
    where they are in the reference light, all 0 if it couldn't be lined up."""
    text = seq.read_text()
    reference = re.search(r"^S '.*?'(?: -?\d+){4} (\d+)", text, re.M)
    lines = re.findall(r"^R\S+ .*H (.+)$", text, re.M)
    if not reference or len(lines) != count:
        raise CameraError(f"couldn't read Siril's alignment in {seq}")
    return text, int(reference[1]), [[float(v) for v in line.split()] for line in lines]


def carried(h, at):
    """Where nine such numbers put a light's (x, y)."""
    x, y, w = (h[i] * at[0] + h[i + 1] * at[1] + h[i + 2] for i in (0, 3, 6))
    return x / w, y / w


class Comet:
    """Where the comet was at the first and last lights, for lining the lights up on it."""
    def __init__(self, folder, lights):
        need_solver()
        self.lights = lights                   # in order of name, as Siril numbers them
        self.times = [taken_at(p) for p in lights]
        order = sorted(range(len(lights)), key=lambda n: self.times[n])
        self.first, self.last = order[0], order[-1]
        if self.times[self.first] == self.times[self.last]:
            raise CameraError("the lights were all taken at the same moment, so the comet can't have moved")
        print("Matching the stars in the first and last lights...", flush=True)
        self.solved = []
        for way in (order, order[::-1]):       # one of these could be cloudy, so try a few
            near = self.solved[0].near if self.solved else None       # the comet is in both, so they can't be far apart
            found = next((s for s in (Solved(folder, lights[n], near) for n in way[:3]) if s.width), None)
            if not found:
                raise CameraError(f"couldn't match the stars in the {'first' if way is order else 'last'} few lights. "
                                  "They need a dozen or so sharp ones, without trails or cloud")
            self.solved.append(found)
        self.ask(folder / "comet.txt")

    def ask(self, kept):
        before = {}
        try:
            for line in kept.read_text().splitlines():
                name, ra, dec = line.split()
                before[name] = float(ra), float(dec)
        except (OSError, ValueError):
            pass
        print("\nLook up the comet's RA and Dec (J2000) at the two times below, both from the same place, such as\n"
              "Stellarium or JPL Horizons. Type them like 05h 35m 17.3s -05\u00b0 23' 28\" or 83.8221 -5.3911")
        self.places = []
        for word, n, solved in zip(("First", "Last"), (self.first, self.last), self.solved):
            name, (when, utc) = self.lights[n].name, self.times[n]
            print(f"\n{word} light, {name}: {when.day} {when:%B %Y, %H:%M:%S} {'UTC' if utc else 'by the camera'}")
            old = before.get(name)
            while True:
                answer = ask("RA and Dec" + (f" (Enter for {show_place(*old)})" if old else "") + ": ")
                place = old if old and not answer else read_place(answer)
                if not place:
                    print("  That needs an RA and a Dec, such as 05h 35m 17.3s -05\u00b0 23' 28\"")
                elif not solved.shows(place):
                    print(f"  {show_place(*place)} isn't in the picture. The centre is\n  {solved.centre}")
                else:
                    break
            self.places.append(place)
        kept.write_text("".join(f"{self.lights[n].name} {ra:.6f} {dec:.6f}\n"
                                for n, (ra, dec) in zip((self.first, self.last), self.places)))
        self.paths = [(s.picture, [s.pixel(p) for p in self.places]) for s in self.solved]
        if not all(all(ends) for _, ends in self.paths):
            raise CameraError("those two places are too far apart for one comet in one night")
        moved = math.dist(*self.paths[0][1])
        print(f"\nThe comet moves {moved:.0f} pixels between those two lights"
              + (", so this will look much like the ordinary stack" if moved < 3 else ""))

    def follow(self, seq):
        """Add the comet's movement to Siril's star alignment, so the comet stays still instead of the stars.

        Siril has no command for this, so it is done in its .seq file.
        """
        text, reference, carry = read_alignment(seq, len(self.lights))
        paths = []                             # from its first place to its last, by each solved light
        for light, ends in self.paths:
            h = carry[self.lights.index(light)]
            if h[8]:
                (x0, y0), (x1, y1) = (carried(h, at) for at in ends)
                paths.append((x1 - x0, y1 - y0))
        if not paths:
            raise CameraError("Siril couldn't line up the first or last lights with the others, so the comet "
                              "can't be followed")
        across, down = (sum(p[i] for p in paths) / len(paths) for i in (0, 1))
        start, whole = self.times[self.first][0], self.times[self.last][0] - self.times[self.first][0]
        still = self.times[reference][0]
        for n, h in enumerate(carry):
            gone = (self.times[n][0] - still) / whole
            for i in range(3):
                h[i] -= across * gone * h[6 + i]
                h[3 + i] -= down * gone * h[6 + i]
        numbers = iter(carry)
        seq.write_text(re.sub(r"^(R\S+ .*H ).+$", lambda line: line[1] + " ".join(f"{v:.9g}" for v in next(numbers)),
                              text, flags=re.M))


DRIZZLE = 1.5                                  # how many times larger a drizzled picture is, each way


def check_drizzle(lights, darks):
    """Stop now if the lights can't be drizzled, or Siril is too old or would run out of memory partway."""
    if len(darks) < 3:                         # it lined simulated lights up on their hot pixels instead
        raise CameraError(f"--drizzle needs at least 3 darks, found {len(darks)}. Without them Siril can take hot pixels for stars")
    version = re.search(r"(\d+)\.(\d+)[.\d]*", output([*siril_command(), "--version"]))
    if not version or (int(version[1]), int(version[2])) < (1, 4):
        raise CameraError("--drizzle needs Siril 1.4 or newer" + (f", and this is {version[0]}" if version else ""))
    try:
        free = int(re.search(r"^MemAvailable: +(\d+)", Path("/proc/meminfo").read_text(), re.M)[1]) * 1024 / 1e9
    except (OSError, TypeError):
        return                                 # not Linux, so leave it to Siril
    if free < 1.6 and lights[0].stat().st_size > 5e6:      # Siril asks for 1.4 GB, out of 90% of what is free
        raise CameraError(f"--drizzle needs about 1.6 GB of free memory, and there is {free:.1f} GB. "
                          "Close some programs, such as a web browser, and try again")


def gaps(carry, size):
    """The share of a drizzled picture, 0 to 1, that no light has a red pixel for. It is the same for blue.

    Only 1 pixel in 4 is red, in a pattern that repeats every 2 pixels, so the lights have to be shifted by
    different parts of 2 pixels to cover everything. This looks at 9 places, as the sky may turn a little too.
    """
    missed = tried = 0
    for at in ((x * size[0], y * size[1]) for x in (0.1, 0.5, 0.9) for y in (0.1, 0.5, 0.9)):
        shifts = [(x - at[0], y - at[1]) for x, y in (carried(h, at) for h in carry if h[8])]
        for i in range(64):
            x, y = i % 8 / 4, i // 8 / 4
            tried += 1
            missed += not any((x - a) % 2 < 1 and (y - b) % 2 < 1 for a, b in shifts)
    return missed / tried


def fits_size(path):
    """(width, height) of a FITS file."""
    with open(path, "rb") as f:
        head = f.read(2880).decode("latin-1")
    return tuple(int(re.search(rf"^.*?{name} *= *(\d+)", head)[1]) for name in ("NAXIS1", "NAXIS2"))


def siril_steps(out, work, script, steps, log="w"):
    """Run these steps in Siril, adding what it says to siril.log. Returns that too."""
    script.write_text("\n".join(steps) + "\n")
    said = subprocess.run(siril_run(out, work, script), stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    with open(out / "siril.log", log) as f:
        f.write(said.stdout)
    if said.returncode or "Script execution finished successfully" not in said.stdout:
        raise CameraError(f"Siril failed. The end of {out}/siril.log:\n" + said.stdout[-600:])
    return said.stdout


def make_picture(out, work, name, picture):
    """Brighten a finished stack into a JPEG to look at. The stack itself isn't changed.

    Sky glow is uneven and mostly green, so that is taken out first. It is only for looks, so do without if it fails.
    """
    for even_sky in (["subsky 1 -samples=20", "rmgreen"], []):
        try:
            siril_steps(out, work, work / "picture.ssf",
                        ["requires 1.2.0", "set16bits", f"load {name}", *even_sky, "autostretch",
                         f"savejpg {picture} 95", "close"], log="a")
            return
        except CameraError:
            if not even_sky:
                raise
            print(f"  Siril couldn't even out the sky, so {picture}.jpg may have a green tint")


def cmd_stack(cam, args):
    out = args.folder.resolve()
    lights = sorted(p for p in out.glob("lights/*") if p.suffix.upper() == RAW)
    darks = [p for p in out.glob("darks/*") if p.suffix.upper() == RAW]
    if len(lights) < 3:
        raise CameraError(f"need at least 3 light frames in {out}/lights, found {len(lights)}")
    if not siril_command():
        raise CameraError(NO_SIRIL + " (apt install siril)")
    use_darks = len(darks) >= 3
    if not use_darks:
        print("Fewer than 3 darks, so stacking without them")
    flats = count_raws(out / "flats")
    bias = find_bias(out) if flats >= 3 else None
    if flats and flats < 3:
        print("Fewer than 3 flats, so stacking without them")
    elif flats and not bias:
        print("Flats need at least 3 bias frames to work, and there are none yet, so stacking\n"
              "without the flats. To fix it: shoot --bias, then stack again")
    free = shutil.disk_usage(out).free / 1e9
    drizzle = getattr(args, "drizzle", False)
    room = (0.55 if drizzle else 0.3) * len(lights)
    if free < room:
        raise CameraError(f"about {room:.0f} GB free space needed, {free:.0f} GB available")
    if drizzle:
        check_drizzle(lights, darks)
    comet = Comet(out, lights) if getattr(args, "comet", False) else None
    name, picture = ("comet", "comet") if comet else ("drizzle", "drizzle") if drizzle else ("result", "preview")

    steps = ["requires 1.2.0", "set16bits"]
    if use_darks:
        steps += ["cd darks", "convert dark -out=../process", "cd ../process",
                  "stack dark rej 3 3 -nonorm -out=dark_stacked", "cd .."]
    if bias:
        steps += [f"cd {bias}", f"convert bias -out={out}/process", f"cd {out}/process",
                  "stack bias rej 3 3 -nonorm -out=bias_stacked", "cd ../flats",
                  "convert flat -out=../process", "cd ../process", "calibrate flat -bias=bias_stacked",
                  "stack pp_flat rej 3 3 -norm=mul -out=flat_stacked", "cd .."]
    # A dark already contains the bias, so only one of the two is taken off the lights.
    fix = (" -dark=dark_stacked -cc=dark" if use_darks else " -bias=bias_stacked" if bias else "") \
        + (" -flat=flat_stacked -equalize_cfa" if bias else "")
    # To drizzle, the colours have to stay in their mosaic.
    steps += ["cd lights", "convert light -out=../process", "cd ../process",
              f"calibrate light{fix}{' -cfa' if fix else ''}{'' if drizzle else ' -debayer'}"]
    finish = [f"stack r_pp_light rej 3 3 -norm=addscale -fastnorm -output_norm -out=../{name}", "close"]
    work = out / "process"                     # only ever holds Siril's temporary files
    if work.exists():
        shutil.rmtree(work)
    work.mkdir()
    extras = ([f"{len(darks)} darks"] if use_darks else []) + \
             ([f"{flats} flats", f"{count_raws(bias)} bias"] if bias else [])
    print(f"Stacking {out.name}{' on the comet' if comet else ' with drizzle' if drizzle else ''}: {len(lights)} lights"
          + (f" with {', '.join(extras)}" if extras else ""), flush=True)
    began = time.monotonic()
    if comet:
        said = siril_steps(out, work, work / "align.ssf", steps + ["register pp_light -2pass", "close"])
        comet.follow(work / "pp_light_.seq")
        siril_steps(out, work, work / "comet.ssf",
                    ["requires 1.2.0", "set16bits", "cd process", "seqapplyreg pp_light", *finish], log="a")
    elif drizzle:
        said = siril_steps(out, work, work / "align.ssf", steps + ["register pp_light -2pass", "close"])
        _, _, carry = read_alignment(work / "pp_light_.seq", len(lights))
        missed = gaps(carry, fits_size(work / "pp_light_00001.fit"))
        if missed > 0.05:
            shutil.rmtree(work, ignore_errors=True)
            raise CameraError(f"these lights can't be drizzled, as about {missed:.0%} of the colours would have gaps. It needs "
                              "20 or more lights,\nwith the stars on slightly different pixels in each. Next time, nudge "
                              "the aim a little every few lights.\nThey will still stack without --drizzle")
        siril_steps(out, work, work / "drizzle.ssf",
                    ["requires 1.4.0", "set16bits", "cd process",
                     f"seqapplyreg pp_light -drizzle -scale={DRIZZLE} -pixfrac=1.0 -kernel=square", *finish], log="a")
    else:
        said = siril_steps(out, work, out / "stack.ssf", steps + ["register pp_light", *finish])
    make_picture(out, work, name, picture)
    for line in said.splitlines():
        if "registered." in line:
            print(" ", line.replace("log: ", ""))
    shutil.rmtree(work, ignore_errors=True)
    print(f"  Siril took {(time.monotonic() - began) / 60:.1f} min")
    print(f"Done: {out}/{picture}.jpg to look at, {out}/{name}.fit to edit")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--camera", default="192.168.0.10", help=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("probe", help="check what the camera supports; changes nothing")
    sub.add_parser("link", help="measure the Wi-Fi link for a minute")
    v = sub.add_parser("speed", help="show how download speed changes over a few minutes")
    v.add_argument("--minutes", type=float, default=3)
    v.add_argument("--no-ping", action="store_true", help="don't keep the link awake (to compare)")
    sub.add_parser("trial", help="take a 1-second picture to find out how the shutter works")
    r = sub.add_parser("run", help="a whole session: lights, darks, bias and flats, asking before each")
    r.set_defaults(kind="lights", add=False, every=1)
    r.add_argument("--frames", type=int, help="how many lights")
    for kind in ("darks", "flats", "bias"):
        r.add_argument(f"--{kind}", type=int, metavar="N", help=f"how many {kind} (0 for none)")
    r.add_argument("--resume", action="store_true",
                   help="carry on with the latest session: take and download only what's missing")
    s = sub.add_parser("shoot", help="take one kind of frame, then download them")
    s.add_argument("--frames", type=int, help="how many (15 if not given, for darks, flats and bias)")
    s.add_argument("--every", type=int, default=1, metavar="N",
                   help="download only every Nth frame, to check on things as you go")
    t = sub.add_parser("dials", help="measure how far the dials of a geared head move the view, for 'distance'")
    t.set_defaults(kind="lights", frames=1, every=1, preview_every=0, name="dials", session=None, out=None,
                   live=False, wait=None, no_download=False, preview=False)
    for p in (r, s, t):
        p.add_argument("--gap", type=float, default=2, help="pause after each frame (default 2)")
        p.add_argument("--delay", type=int, default=5, help="wait before the first frame (default 5)")
        p.add_argument("--no-ping", action="store_true", help="don't keep calling the camera (for testing)")
    for p in (r, s):
        p.add_argument("--live", action="store_true",
                       help="download during the exposures, if they're long enough for a raw to arrive")
        p.add_argument("--wait", nargs="?", const="overlap", choices=("overlap", "separate"),
                       help="hold each frame until the one before has arrived. 'separate' never "
                            "downloads during an exposure: gentler, but about half the frames")
        p.add_argument("--no-download", action="store_true", help="leave the files on the card")
        p.add_argument("--stack", action="store_true", help="stack when the download ends")
        p.add_argument("--preview", action="store_true",
                       help="keep a rough stack of the lights so far in live.jpg. Downloads as it "
                            "goes: every light if your link is quick enough, otherwise 1 in 10")
        p.add_argument("--name", help="a label for the new session, such as orion")
    u = sub.add_parser("setup", help="set the camera up without shooting")
    for p in (r, s, t, u):
        p.add_argument("--preset", help="a name from presets.txt")
        p.add_argument("--seconds", type=float, help="shutter time, 1 to 60")
        p.add_argument("--iso", type=int)
        p.add_argument("--aperture", type=f_number, help="for example 2.8 (leave out to use the camera setting)")
    f = sub.add_parser("fetch", help="download the newest raws already on the card")
    f.add_argument("--last", type=int, required=True)
    k = sub.add_parser("stack", help="stack what has been downloaded")
    g = k.add_mutually_exclusive_group()
    g.add_argument("--drizzle", action="store_true",
                   help=f"make a picture {DRIZZLE:g} times larger, with finer detail, called drizzle.fit and drizzle.jpg. "
                        "Needs darks, 20 or more lights that are slightly shifted from each other, and Siril 1.4")
    g.add_argument("--comet", action="store_true",
                   help="line the lights up on a comet instead of the stars. Asks for its RA and Dec at "
                        "the first and last lights, and makes comet.fit and comet.jpg")
    w = sub.add_parser("where", help="RA and Dec of the centre of a session's pictures")
    d = sub.add_parser("distance", help="how far a target is from the centre of a session's pictures")
    d.add_argument("target", nargs="*", help="a name such as M31 or NGC7000, or an RA and Dec such as "
                                             "05:35:17.3 -05:23:28. Asks for one if left out")
    d._negative_number_matcher = re.compile(r"-\d")        # so that -05:23:28 isn't taken for an option
    for p in (s, f):
        g = p.add_mutually_exclusive_group()
        g.add_argument("--darks", dest="kind", action="store_const", const="darks", default="lights",
                       help="dark frames: lens cap on, same settings as the lights")
        g.add_argument("--flats", dest="kind", action="store_const", const="flats", default="lights",
                       help="flat frames: plain, evenly lit, same focus and aperture")
        g.add_argument("--bias", dest="kind", action="store_const", const="bias", default="lights",
                       help="bias frames: lens cap on, shortest shutter. Reused between sessions")
    s.add_argument("--add", action="store_true", help="add to the latest session, not a new one")
    for p in (r, s, f, k, w, d):
        p.add_argument("--session", metavar="NAME", help="use this session; part of its name will do")
        p.add_argument("--out", help="use exactly this folder, outside the dated sessions")
    sub.add_parser("sessions", help="list what has been shot")
    sub.add_parser("presets", help="list the presets")
    args = ap.parse_args()
    if getattr(args, "stack", False) or getattr(args, "preview", False):
        if args.no_download:
            ap.error(f"--stack and --preview need the files on the {DEVICE}, so leave out --no-download")
        if not siril_command():
            ap.error(NO_SIRIL + ", so leave out --stack and --preview")
    if args.cmd == "run" and args.session:
        args.resume = True
    try:
        if not getattr(args, "out", None):
            if args.cmd not in ("probe", "link", "speed", "trial"):
                check_storage()
            if args.cmd != "link":             # the only one that never uses the photo folder
                check_moved()
        if hasattr(args, "session"):
            args.folder = choose_session(args)
        presets = load_presets() if args.cmd in ("run", "shoot", "dials", "setup") else {}
    except CameraError as e:
        sys.exit(f"Stopped: {e}")
    if args.cmd == "run" and args.resume:
        if args.preset or args.seconds or args.iso or args.aperture:
            ap.error("--resume uses the session's own settings, so leave out the preset, "
                     "--seconds, --iso and --aperture")
        plans = [x["plan"] for x in read_runs(args.folder) if "plan" in x]
        if not plans:
            sys.exit(f"Stopped: {args.folder.name} has nothing to carry on, as 'run' didn't start it")
        for key in ("seconds", "iso", "aperture", "preset"):
            setattr(args, key, plans[-1][key])
        args.plan = plans[-1]
    if args.cmd in ("run", "shoot", "dials", "setup"):
        seconds = iso = aperture = None
        preset = {}
        if args.preset and not getattr(args, "resume", False):
            if args.preset.lower() not in presets:
                ap.error(f"no preset called '{args.preset}'. There is: {', '.join(presets)}")
            preset = presets[args.preset.lower()]
            seconds, iso, aperture = preset["seconds"], preset["iso"], preset["aperture"]
            if args.cmd in ("run", "shoot") and args.kind == "lights":
                args.frames = args.frames or preset["frames"]
        if args.cmd == "shoot" and not args.preset and not args.seconds:
            # Darks and extra frames should match what the session already has.
            same = [r for r in read_runs(args.folder) if r["kind"] == "lights"]
            if same:
                seconds, iso, aperture = (same[-1][k] for k in ("seconds", "iso", "aperture"))
        args.seconds = args.seconds or seconds
        args.iso = args.iso or iso
        args.aperture = args.aperture or aperture
        if args.cmd == "shoot":
            if args.kind in ("flats", "bias"):
                args.seconds = 1               # only used for timing: these are very short
            if args.frames is None:
                if args.kind == "lights":
                    ap.error("say how many --frames")
                args.frames = 15
        if not args.seconds:
            ap.error("give a --preset or --seconds")
        if not 1 <= args.seconds <= 60:
            ap.error("--seconds must be 1 to 60")
        if args.cmd == "run":
            asked = {"lights": args.frames, "darks": args.darks, "flats": args.flats, "bias": args.bias}
            usual = args.plan["frames"] if args.resume else {k: preset.get(k) for k in KINDS}
            counts = {k: asked[k] if asked[k] is not None else usual[k] or 0 for k in KINDS}
            if not counts["lights"]:
                ap.error("say how many --frames, or add a line such as 'frames = 30' to the preset")
            if not any(counts[k] for k in KINDS[1:]):
                sys.exit("Stopped: no darks, flats or bias to take. Either add lines like these to the preset\n"
                         f"in {DEFAULT_OUT}/{PRESETS_FILE}:\n\n  darks = 10\n  flats = 15\n  bias = 15\n\n"
                         "or add --darks 10 --flats 15 --bias 15 to the command")
            if min(counts.values()) < 0:
                ap.error("a number of frames can't be below 0")
            args.plan = {"frames": counts, "seconds": args.seconds, "iso": args.iso,
                         "aperture": args.aperture, "preset": args.preset}
        if args.cmd == "shoot" and args.frames < 1:
            ap.error("--frames must be at least 1")
        if args.cmd in ("run", "shoot"):
            args.preview_every = 0
            if args.preview and not (args.live or args.wait):
                # Send every light if that adds little to each frame, or the frames are long.
                raw = Courier.SIZE / last_speed()
                if args.seconds >= 20 or args.seconds >= 4 and raw + 2 - args.seconds <= 6:
                    args.wait = "overlap"
                elif raw <= 6 and args.every == 1:
                    args.wait = "separate"     # too short to send anything during an exposure
                elif args.every == 1:
                    args.live, args.preview_every = True, 10
                else:
                    args.live = True
        if args.cmd == "shoot" and args.every < 1:
            ap.error("--every must be at least 1")
    try:
        globals()["cmd_" + args.cmd](Camera(args.camera), args)
    except CameraError as e:
        sys.exit(f"\nStopped: {e}")
    except KeyboardInterrupt:
        sys.exit("\nStopped.")


if __name__ == "__main__":
    main()
