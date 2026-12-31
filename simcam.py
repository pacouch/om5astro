#!/usr/bin/env python3
"""
simcam.py - a simulated OM-5, for trying om5astro.py without the camera.

  python3 simcam.py                                       (in one terminal)
  python3 om5astro.py --camera 127.0.0.1:8095 probe       (in another)

It answers like the real camera as far as om5astro-notes.md describes it, and its
raws are small pictures of the real stars around Orion's sword that Siril can open.
Nothing has a lens cap here, so after --lights long exposures it starts giving darks.

Used by test_om5astro.py. Needs only Python 3.
"""
import argparse
import math
import random
import struct
import sys
import threading
import time
from array import array
from datetime import datetime
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

RA, DEC, WIDTH = 83.82, -5.39, 3.3             # centre and width of the picture, in degrees
BLACK, WHITE = 256, 4095
SKY, FLAT = 180, 1900                          # brightness in the middle, before the filters
TRAIL = 3                                      # a satellite crosses this light
SLIP = 6.7, 3.9                                # pixels the tracker slips by, every fifth frame. In between it holds
                                               # still, so hot pixels stay put and only the darks can remove them
COMET = datetime(2026, 1, 2, 22, 0), 83.35, -5.75, 0.012, 0.006     # when, RA and Dec, and degrees a minute. It
                                               # moves far faster than a real one

# RA, Dec and magnitude, from the Tycho-2 catalogue
STARS = [tuple(map(float, s.split(","))) for s in """
83.858,-5.910,2.5 83.847,-4.838,4.4 83.761,-6.002,4.4 83.845,-5.416,4.9 83.819,-5.390,5.0 83.754,-6.009,5.3
84.149,-6.065,5.5 83.915,-4.856,5.5 84.658,-6.574,5.7 84.364,-5.938,5.8 82.837,-6.708,6.0 83.843,-4.424,6.1
83.860,-5.417,6.1 84.472,-4.814,6.1 83.879,-4.364,6.3 84.063,-5.648,6.3 83.841,-4.494,6.4 83.725,-4.110,6.5
84.026,-4.426,6.9 84.403,-4.934,6.9 83.816,-6.033,7.0 83.600,-4.804,7.0 84.564,-4.108,7.0 83.889,-4.838,7.0
83.881,-5.267,7.1 83.975,-5.628,7.2 83.770,-4.732,7.2 83.796,-5.927,7.3 83.746,-4.354,7.4 84.760,-5.194,7.4
83.635,-4.487,7.5 83.029,-6.708,7.5 83.680,-4.392,7.6 83.238,-4.566,7.6 82.721,-4.255,7.7 83.776,-5.204,7.7
82.138,-4.697,7.8 82.287,-5.791,7.9 85.105,-4.421,8.0 83.609,-4.371,8.0 84.613,-5.045,8.0 84.129,-6.454,8.0
83.079,-6.393,8.1 83.705,-6.006,8.2 83.062,-4.518,8.2 84.462,-6.722,8.2 83.696,-5.571,8.2 82.751,-6.191,8.2
84.645,-6.164,8.3 83.997,-6.275,8.3 83.808,-5.827,8.4 83.791,-5.465,8.5 82.154,-5.362,8.5 82.543,-5.202,8.5
83.281,-5.341,8.6 83.112,-4.576,8.7 82.568,-5.988,8.8 83.765,-5.984,8.8 84.773,-5.897,8.8 83.734,-4.766,8.8
83.766,-4.385,8.8 83.784,-6.564,8.8 84.754,-6.497,8.9 83.805,-4.595,8.9 84.507,-6.394,8.9 84.582,-6.133,8.9
83.323,-4.354,8.9 83.880,-4.904,8.9 83.994,-5.375,9.0 83.194,-4.961,9.0 84.446,-6.708,9.0 83.730,-5.506,9.0
84.122,-5.770,9.0 82.679,-5.491,9.1 83.308,-4.635,9.1 83.782,-5.869,9.1 84.709,-4.272,9.2 84.760,-6.087,9.3
83.480,-5.607,9.3 83.067,-6.396,9.3 83.893,-5.106,9.4 82.278,-5.445,9.4 83.826,-5.065,9.4 83.942,-6.013,9.4
83.218,-6.510,9.5 83.640,-5.715,9.5 83.467,-6.616,9.5 84.161,-5.131,9.5 83.895,-6.084,9.5 83.676,-5.121,9.5
85.220,-5.568,9.5 84.505,-6.239,9.6 84.934,-5.051,9.6 84.626,-5.125,9.7 84.821,-4.685,9.8 84.664,-4.680,9.9
85.455,-5.311,9.9 84.247,-6.155,9.9 84.534,-6.429,9.9 83.110,-6.295,9.9 84.840,-4.778,9.9 83.921,-6.736,10.0
""".split()]


# ---- pictures --------------------------------------------------------------

def place(ra, dec, size, aim=(RA, DEC)):
    """(x, y) in a picture this size, with north up and east to the left."""
    scale = size[0] / math.radians(WIDTH)
    r0, d0 = map(math.radians, aim)
    r, d = math.radians(ra) - r0, math.radians(dec)
    c = math.sin(d0) * math.sin(d) + math.cos(d0) * math.cos(d) * math.cos(r)
    x = math.cos(d) * math.sin(r) / c
    y = (math.cos(d0) * math.sin(d) - math.sin(d0) * math.cos(d) * math.cos(r)) / c
    return size[0] / 2 - x * scale, size[1] / 2 - y * scale


@lru_cache(None)
def star_places(size, aim=(RA, DEC)):
    """[(x, y, brightness)] in a picture this size."""
    return [(*place(ra, dec, size, aim), min(3000, 2000 * 10 ** (-0.4 * (mag - 7)))) for ra, dec, mag in STARS]


def comet_at(when):
    """The comet's RA and Dec."""
    start, ra, dec, east, north = COMET
    minutes = (when - start).total_seconds() / 60
    return ra + east * minutes, dec + north * minutes


@lru_cache(None)
def glass(size):
    """What the lens and colour filters let through at each pixel: dark corners, and red-green-blue."""
    w, h = size
    far = (w / 2) ** 2 + (h / 2) ** 2
    across = [(x - w / 2) ** 2 / far for x in range(w)]
    out = array("f")
    for y in range(h):
        down = (y - h / 2) ** 2 / far
        even, odd = (0.5, 1.0) if y % 2 == 0 else (1.0, 0.6)
        out.extend((1 - 0.45 * (a + down)) * (odd if x & 1 else even) for x, a in enumerate(across))
    return out


@lru_cache(None)
def noise(spread, count=199999):
    dice = random.Random(spread)
    return array("h", (round(max(-5, min(5, dice.gauss(0, 1))) * spread) for _ in range(count)))


@lru_cache(None)
def background(kind, size):
    """A noiseless picture with no stars."""
    w, h = size
    if kind in ("lights", "flats"):
        level = SKY if kind == "lights" else FLAT
        out = array("H", (BLACK + int(level * g) for g in glass(size)))
    else:
        out = array("H", [BLACK]) * (w * h)
    if kind in ("lights", "darks"):
        dice = random.Random(7)
        for _ in range(w * h // 1000):         # hot pixels, in the same places every time
            out[dice.randrange(w * h)] += dice.randint(300, 2500)
    return out


def picture(kind, n, size, when=None, comet=False, cloud=False, aim=(RA, DEC), slip=None, blur=1.5, glow=0):
    """Frame number n, as the bytes of a raw file. slip is how many pixels it is shifted by, and blur the size of its stars.

    glow is how much brighter the sky is at the bottom right than at the top left, as near a town.
    """
    when = when or datetime.now()
    w, h = size
    out = background(kind, size)[:]
    if glow and kind == "lights":
        out = array("H", (v + int(glow * g * (i % w / w + i // w / h) / 2) for i, (v, g) in enumerate(zip(out, glass(size)))))
    if kind == "lights" and not cloud:
        through = glass(size)
        slip = slip or (SLIP[0] * (n // 5), SLIP[1] * (n // 5))
        for x, y, bright in star_places(size, aim) + ([(*place(*comet_at(when), size, aim), 900)] if comet else []):
            x, y = x + slip[0], y + slip[1]
            for py in range(max(0, int(y) - 6), min(h, int(y) + 8)):
                for px in range(max(0, int(x) - 6), min(w, int(x) + 8)):
                    i = py * w + px
                    out[i] += int(bright * through[i] * math.exp(-((px - x) ** 2 + (py - y) ** 2) / (2 * blur ** 2)))
        if n == TRAIL:
            for x in range(w):
                for y in range(trail_at(x) - 1, trail_at(x) + 2):
                    if y < h:
                        out[y * w + x] += 1200
    grain = noise({"lights": 12, "flats": 40}.get(kind, 3))
    start = random.Random(f"{kind}{n}").randrange(len(grain))
    grain = (grain[start:] + grain * (w * h // len(grain) + 1))[:w * h]
    return raw_file(array("H", (min(WHITE, a + b) for a, b in zip(out, grain))), size, when)


def trail_at(x):
    return 100 + x * 2 // 5


def raw_file(pixels, size, when):
    """A plain DNG. Siril goes by what is inside a raw, so it can be called .ORF."""
    w, h = size
    data = struct.pack(f"<{w * h}H", *pixels)
    short, whole, letters = "H", "I", "s"
    tags = [(254, whole, [0]), (256, whole, [w]), (257, whole, [h]), (258, short, [16]), (259, short, [1]),
            (262, short, [32803]), (271, letters, b"OM Digital Solutions\0"), (272, letters, b"OM-5\0"),
            (273, whole, [0]), (274, short, [1]), (277, short, [1]), (278, whole, [h]),
            (279, whole, [len(data)]), (284, short, [1]), (33421, short, [2, 2]), (33422, "B", [0, 1, 1, 2]),
            (34665, whole, [0]),               # where the date is
            (50706, "B", [1, 4, 0, 0]), (50707, "B", [1, 1, 0, 0]), (50708, letters, b"OM-5\0"),
            (50714, short, [BLACK]), (50717, short, [WHITE]),
            (50721, "i", [9, 10, -3, 10, -1, 10, -4, 10, 12, 10, 2, 10, -1, 10, 2, 10, 6, 10]),    # colour matrix
            (50728, "II", [5, 10, 1, 1, 6, 10]), (50778, short, [21])]                             # white balance
    numbers = {"B": 1, letters: 2, short: 3, whole: 4, "II": 5, "i": 10}
    extra, entries = b"", b""
    after = 8 + 2 + 12 * len(tags) + 4
    long = {tag: v if t == letters else struct.pack(f"<{len(v)}{t[0]}", *v) for tag, t, v in tags}
    start = after + sum(len(b) + len(b) % 2 for b in long.values() if len(b) > 4)
    for tag, t, values in tags:
        body = struct.pack("<I", start + len(data) * (tag == 34665)) if tag in (273, 34665) else long[tag]
        if len(body) > 4:
            where = struct.pack("<I", after + len(extra))
            extra += body + b"\0" * (len(body) % 2)
        else:
            where = body.ljust(4, b"\0")
        entries += struct.pack("<HHI", tag, numbers[t], len(values) // (2 if t in ("II", "i") else 1)) + where
    at = start + len(data) + 2 + 12 * 2 + 4    # the date and the offset from UTC, as the real camera stores them
    exif = struct.pack("<HHHIIHHIII", 2, 36867, 2, 20, at, 36881, 2, 7, at + 20, 0) \
        + f"{when:%Y:%m:%d %H:%M:%S}\0+00:00\0".encode()
    return b"II*\0" + struct.pack("<IH", 8, len(tags)) + entries + struct.pack("<I", 0) + extra + data + exif


# ---- the camera ------------------------------------------------------------

class SimCamera(ThreadingHTTPServer):
    """Runs on this computer until close(). What happened to it is kept in the lists below."""
    daemon_threads = True

    def __init__(self, port=0, lights=10 ** 6, size=(64, 48), rate=20.0,
                 refuse_mode_a=False, vanish_at=0, vanish_for=6, break_download=False,
                 autofocus=False, midnight_at=0, aims=((RA, DEC),), refuse_brighter=False):
        super().__init__(("127.0.0.1", port), Handler)
        self.lights, self.size, self.rate = lights, size, rate
        self.refuse_mode_a = refuse_mode_a     # as it might with the dial on M
        self.refuse_brighter = refuse_brighter
        self.vanish_at, self.vanish_for = vanish_at, vanish_for    # drop the link after this frame
        self.break_download = break_download   # drop the link halfway through the first download
        self.autofocus = autofocus             # won't shoot with the lens cap on
        self.midnight_at = midnight_at         # its clock is a day behind until this frame
        self.aims = aims                       # where each picture points. The last is for all the rest
        self.asked = []                        # every request: path and query
        self.shots = []                        # (file name, kind, {setting: value})
        self.sent = []                         # (file name, was the shutter open)
        self.cut = []                          # downloads the other end gave up on
        self.unknown = []                      # requests the real camera wouldn't know
        self.changed = []                      # settings changed
        self.card = {}                         # {path: (bytes, date, time)}
        self.mode, self.view, self.exposing, self.long, self.back = "play", False, False, 0, 0.0
        self.button = threading.Lock()
        shutter = [f'{s}"' for s in (60, 50, 40, 30, 25, 20, 15, 13, 10, 8, 6, 5, 4, 3, 2, 1)] + ["2", "60", "125", "8000"]
        self.settings = {
            "takemode": ["P", "getset", ["P", "A", "S", "M"]],
            "drivemode": ["lowvib-normal", "getset", ["normal", "lowvib-normal"]],
            "shutspeedvalue": ["125", "getset", shutter],
            "isospeedvalue": ["Auto", "getset", "Auto 64 100 200 400 800 1600 3200 6400 12800 25600".split()],
            "focalvalue": ["5.6", "getset", "2.0 2.8 4.0 5.6 8.0".split()],
            "expcomp": ["0.0", "getset", [f"{n / 3:+.1f}" if n else "0.0" for n in range(-15, 16)]],     # a guess
            "noisereduction": ["off", "get", ["off", "on", "auto"]]}
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def address(self):
        return f"127.0.0.1:{self.server_address[1]}"

    def close(self):
        self.shutdown()
        self.server_close()

    def handle_error(self, request, client):
        """The other end hanging up is normal, as when the script is stopped partway."""
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client)

    def setting(self, name):
        """[value, can it be changed, choices]. In M the real camera has no exposure compensation but 0.0."""
        return ["0.0", "getset", ["0.0"]] if name == "expcomp" and self.settings["takemode"][0] == "M" else self.settings[name]

    def kinds(self):
        return [kind for _, kind, _ in self.shots]

    def aimed(self):
        """What the next picture will be, and how many seconds it takes."""
        speed = self.settings["shutspeedvalue"][0]
        if self.settings["takemode"][0] == "A":
            return "flats", 0.05
        if not speed.endswith('"'):
            return "bias", 0.01
        return "lights" if self.long < self.lights else "darks", float(speed[:-1])

    def shoot(self):
        """Take a picture. Returns False if the link should drop instead of answering."""
        now = {name: self.setting(name)[0] for name in self.settings}
        kind, seconds = self.aimed()
        self.long += kind in ("lights", "darks")
        self.exposing = True
        time.sleep(seconds)
        self.exposing = False
        n = len(self.shots) + 1
        t = time.localtime(time.time() - 86400 * (n < self.midnight_at))
        name = f"P{'123456789ABC'[t.tm_mon - 1]}{t.tm_mday:02d}{n:04d}.ORF"
        self.card[f"/DCIM/100OMSYS/{name}"] = (picture(kind, n, self.size, aim=self.aims[min(n, len(self.aims)) - 1]),
                                               (t.tm_year - 1980) << 9 | t.tm_mon << 5 | t.tm_mday,
                                               t.tm_hour << 11 | t.tm_min << 5 | t.tm_sec // 2)
        self.shots.append((name, kind, now))
        if n == self.vanish_at:
            self.back = time.monotonic() + self.vanish_for
            return False
        return True


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def answer(self, text=""):
        self.send_response(200)
        self.send_header("Content-Length", str(len(text)))
        self.end_headers()
        self.wfile.write(text.encode())

    def refuse(self, code):
        text = f'<?xml version="1.0"?><errorcode>{code}</errorcode>'
        self.send_response(520)
        self.send_header("Content-Length", str(len(text)))
        self.end_headers()
        self.wfile.write(text.encode())

    def begin(self):
        """Note the request. Returns its path and values, or None if the link is down."""
        cam, url = self.server, urlparse(self.path)
        if time.monotonic() < cam.back:
            return None
        cam.asked.append(self.path)
        return url.path, {k: v[0] for k, v in parse_qs(url.query).items()}

    def do_POST(self):
        cam, body = self.server, self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
        got = self.begin()
        if not got:
            return
        path, q = got
        name, value = q.get("propname"), body.split("<value>")[-1].split("</value>")[0]
        if path != "/set_camprop.cgi" or name not in cam.settings:
            cam.unknown.append(self.path)
            return self.refuse(1004)
        if cam.mode != "rec" or cam.setting(name)[1] != "getset" or value not in cam.setting(name)[2] \
                or name == "takemode" and value == "A" and cam.refuse_mode_a or name == "expcomp" and cam.refuse_brighter:
            return self.refuse(1001)
        cam.settings[name][0] = value
        cam.changed.append((name, value))
        self.answer()

    def do_GET(self):
        cam, got = self.server, self.begin()
        if not got:
            return
        path, q = got
        if self.headers.get("User-Agent") != "OI.Share v2":
            return self.refuse(1000)
        if path == "/get_connectmode.cgi":
            return self.answer("<connectmode>OPC</connectmode>")
        if path == "/get_caminfo.cgi":
            return self.answer("<caminfo><model>OM-5</model></caminfo>")
        if path == "/get_commandlist.cgi":
            plain = ("get_connectmode", "switch_cammode", "get_camprop", "set_camprop", "get_imglist",
                     "get_caminfo", "exec_takemisc")
            return self.answer("<oishare>" + "".join(f'<cgi name="{c}"></cgi>' for c in plain)
                               + '<cgi name="exec_takemotion"><cmd1 name="com"><param1 name="newstarttake"/>'
                                 '<param1 name="starttake"/></cmd1></cgi></oishare>')
        if path == "/switch_cammode.cgi":
            if q.get("mode") not in ("rec", "play"):
                return self.refuse(3001)
            cam.mode, cam.view = q["mode"], False
            return self.answer()
        if path == "/get_camprop.cgi":
            if cam.mode != "rec":
                return self.refuse(1001)
            return self.answer("<desclist>" + "".join(
                f"<desc><propname>{name}</propname><attribute>{can}</attribute><value>{value}</value>"
                f"<enum>{' '.join(choices)}</enum></desc>"
                for name, (value, can, choices) in ((n, cam.setting(n)) for n in cam.settings)) + "</desclist>")
        if path == "/exec_takemisc.cgi" and q.get("com") in ("startliveview", "stopliveview"):
            cam.view = q["com"] == "startliveview"
            return self.answer()
        if path == "/exec_takemotion.cgi" and q.get("com") == "starttake":
            if cam.mode != "rec" or not cam.view:
                return self.refuse(1004)
            with cam.button:
                if cam.autofocus and cam.aimed()[0] in ("darks", "bias"):
                    return self.answer("<response><affocus>ng</affocus></response>")     # a guess at the rest
                answered = cam.shoot()
            focus = "ok" if cam.autofocus else "none"      # none was seen on the real camera, and ok is expected
            return self.answer('<?xml version="1.0"?><response><take>ok</take>'
                               f"<affocus>{focus}</affocus></response>") if answered else None
        if path == "/get_imglist.cgi":
            if cam.mode != "play":
                return self.refuse(1001)
            if q.get("DIR") == "/DCIM":
                return self.answer("VER_100\r\n/DCIM,100OMSYS,0,16,23963,40000\r\n")
            return self.answer("VER_100\r\n" + "".join(
                f"/DCIM/100OMSYS,{p.rsplit('/', 1)[1]},{len(data)},0,{date},{clock}\r\n"
                for p, (data, date, clock) in list(cam.card.items())))
        if path in cam.card:
            return self.send_raw(path)
        if not (path.startswith("/exec_takemotion.cgi") or path.startswith("/DCIM/")):
            cam.unknown.append(self.path)
        self.refuse(1004)

    def send_raw(self, path):
        cam, data = self.server, self.server.card[path][0]
        name, step = path.rsplit("/", 1)[1], 256 * 1024
        cam.sent.append((name, cam.exposing))
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if cam.break_download:
            cam.break_download = False
            self.wfile.write(data[:len(data) // 2])
            return
        try:
            for i in range(0, len(data), step):
                self.wfile.write(data[i:i + step])
                time.sleep(len(data[i:i + step]) / 1e6 / cam.rate)
        except OSError:
            cam.cut.append(name)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8095)
    ap.add_argument("--lights", type=int, default=10, help="long exposures after this many are darks (default 10)")
    ap.add_argument("--rate", type=float, default=3.4, help="download speed in MB/s (default 3.4)")
    args = ap.parse_args()
    cam = SimCamera(args.port, args.lights, (1000, 750), args.rate)
    print(f"Simulated OM-5 ready. Add this to om5astro.py: --camera {cam.address}\nCtrl+C to stop", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        cam.close()


if __name__ == "__main__":
    main()
