#!/usr/bin/env python3
"""
test_om5astro.py - checks om5astro.py against the simulated camera in simcam.py.

  python3 test_om5astro.py                all the tests, several at once
  python3 test_om5astro.py resume stack   only those with these words in their names

Needs only Python 3. The stacking tests are skipped if Siril isn't installed, and the RA and
Dec one without solve-field. Everything is done in temporary folders: your photos, presets,
sessions and Siril settings aren't touched.
"""
import math
import os
import re
import shutil
import signal
import statistics
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

sys.dont_write_bytecode = True
import om5astro
import simcam

SCRIPT = Path(om5astro.__file__).resolve()
# Starts the script with its photo folder moved somewhere safe, on a phone as well.
START = """import sys
sys.path.insert(0, sys.argv[1])
import om5astro
om5astro.DEFAULT_OUT = sys.argv[2]
sys.argv = ["om5astro.py"] + sys.argv[3:]
om5astro.main()"""
QUICK = ["--gap", "0", "--delay", "0", "--no-ping"]
BIG = (1000, 750)                              # large enough for Siril to line up the stars
SOLVER = threading.Lock()                      # solve-field always works in /tmp/om5astro, so tests that solve
                                               # pictures with the same names take turns


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="om5astro-test-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.app, self.home, self.photos = self.tmp / "app", self.tmp / "home", self.tmp / "om5astro"
        self.here = self.tmp / "here"          # where the script is started from
        for folder in (self.app, self.home, self.here):
            folder.mkdir()
        shutil.copy(SCRIPT, self.app)
        self.shutter = "starttake+view"        # as if trial had been run, or "" if not
        self.cam = None

    def tearDown(self):
        """The script may be in a Git folder, so it must leave nothing beside itself or where it was started."""
        self.assertEqual([p.name for p in self.app.iterdir()], [SCRIPT.name], "files were left beside the script")
        self.assertEqual(list(self.here.iterdir()), [], "files were left where it was started")

    def camera(self, **how):
        self.cam = simcam.SimCamera(**how)
        self.addCleanup(self.cam.close)
        return self.cam

    def start(self, *words):
        address = self.cam.address if self.cam else "127.0.0.1:9"
        if self.shutter and (self.photos.exists() or not self.photos.is_symlink()):
            self.photos.mkdir(exist_ok=True)
            (self.photos / "om5astro-shutter.txt").write_text(self.shutter)
        return subprocess.Popen(
            [sys.executable, "-B", "-u", "-c", START, str(self.app), str(self.photos), "--camera", address,
             *map(str, words)], cwd=self.here, env={**os.environ, "HOME": str(self.home), "XDG_CONFIG_HOME": ""},
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")

    def astro(self, *words, typed="", code=0):
        """Run the script to the end and return what it printed."""
        job = self.start(*words)
        try:
            said = job.communicate(typed, timeout=150)[0]
        except subprocess.TimeoutExpired:
            job.kill()
            self.fail(f"{words} didn't finish. It said:\n{job.communicate()[0]}")
        self.assertNotIn("Traceback", said)
        self.assertEqual(job.returncode, code, said)
        return said

    def session(self):
        found = [p for p in self.photos.iterdir() if p.is_dir()]
        self.assertEqual(len(found), 1, found)
        return found[0]

    def check_files(self, folder):
        """Every picture taken is in the right folder, whole, and nothing upset the camera."""
        for name, kind, _ in self.cam.shots:
            whole = next(v[0] for p, v in self.cam.card.items() if p.endswith(name))
            self.assertTrue((folder / kind / name).exists(), f"{name} should be in {kind}")
            self.assertEqual((folder / kind / name).read_bytes(), whole, name)
        have = [p.name for p in folder.glob("*/*") if p.suffix == ".ORF"]
        self.assertCountEqual(have, [name for name, _, _ in self.cam.shots])
        self.check_manners()

    def check_manners(self):
        self.assertEqual(self.cam.cut, [], "a download was cut short")
        self.assertEqual(self.cam.unknown, [], "the camera was sent something it doesn't know")
        self.assertEqual(len(self.cam.asked) and len(self.cam.card), len(self.cam.shots), "the card lost a file")


class Shooting(Case):
    def test_probe_changes_nothing(self):
        self.camera()
        self.assertIn("Looks usable", self.astro("probe"))
        self.assertIn("OM-5", (self.photos / "probe_raw.txt").read_text())
        self.assertEqual((self.cam.changed, self.cam.shots), ([], []))

    def test_trial_finds_the_shutter(self):
        self.camera()
        self.shutter = ""                      # and there is no photo folder yet, either
        self.astro("trial")
        self.assertEqual((self.photos / "om5astro-shutter.txt").read_text(), "starttake+view")
        self.assertEqual(len(self.cam.shots), 1)

    def test_run_takes_every_kind_with_its_settings(self):
        self.camera(lights=2)
        card = self.tmp / "card"               # as when the photos are kept on an SD card
        card.mkdir()
        self.photos.symlink_to(card)
        self.cam.settings["expcomp"][0] = "-0.3"               # as you might leave it for ordinary pictures
        self.astro("run", "--seconds", 1, "--iso", 1600, "--aperture", "4", "--frames", 2, "--darks", 2,
                   "--flats", 2, "--bias", 2, *QUICK, typed="\n" * 4)
        self.assertEqual(self.cam.kinds(), ["lights"] * 2 + ["darks"] * 2 + ["bias"] * 2 + ["flats"] * 2)
        for name, kind, had in self.cam.shots:
            self.assertEqual((had["drivemode"], had["focalvalue"]), ("normal", "4.0"), name)
            self.assertEqual(had["isospeedvalue"], "1600" if kind in ("lights", "darks") else "200", name)
            self.assertEqual(had["takemode"], "A" if kind == "flats" else "M", name)
            self.assertEqual(had["expcomp"], "+2.0" if kind == "flats" else "0.0", name)
            if kind != "flats":
                self.assertEqual(had["shutspeedvalue"], "8000" if kind == "bias" else '1"', name)
        self.assertEqual(self.cam.settings["expcomp"][0], "-0.3", "ordinary pictures would come out brighter")
        self.check_files(self.session())

    def test_flats_after_a_run_that_was_cut_short(self):
        self.camera(lights=0)
        self.cam.settings["expcomp"][0] = "+2.0"
        self.astro("shoot", "--flats", "--out", self.tmp / "sky", "--frames", 1, *QUICK, typed="\n")
        self.assertEqual([had["expcomp"] for _, _, had in self.cam.shots], ["+2.0"])
        self.assertEqual(self.cam.settings["expcomp"][0], "0.0")

    def test_flats_that_cannot_be_brighter(self):
        self.camera(refuse_brighter=True)
        said = self.astro("shoot", "--flats", "--out", self.tmp / "sky", "--frames", 2, *QUICK, typed="\n")
        self.assertEqual(said.count("These flats will be dim"), 1, said)
        self.assertNotIn("Couldn't put", said)
        self.assertEqual([(kind, had["expcomp"]) for _, kind, had in self.cam.shots], [("flats", "0.0")] * 2)
        self.check_files(self.tmp / "sky")

    def test_resume_after_the_script_is_killed(self):
        self.camera(lights=4)
        job = self.start("run", "--seconds", 1, "--frames", 4, "--darks", 1, *QUICK)
        job.stdin.write("\n")
        job.stdin.flush()
        end = time.monotonic() + 60
        while len(self.cam.shots) < 2 and time.monotonic() < end:
            time.sleep(0.1)
        job.kill()
        job.communicate()
        time.sleep(2)                          # the camera finishes any picture it had started
        self.assertIn(len(self.cam.shots), (2, 3))
        self.astro("run", "--resume", *QUICK, typed="\n" * 2)
        self.assertEqual(self.cam.kinds(), ["lights"] * 4 + ["darks"])
        self.check_files(self.session())

    def test_ctrl_c_keeps_what_was_taken(self):
        self.camera()
        job = self.start("shoot", "--seconds", 1, "--frames", 30, *QUICK)
        end = time.monotonic() + 60
        while len(self.cam.shots) < 2 and time.monotonic() < end:
            time.sleep(0.1)
        job.send_signal(signal.SIGINT)
        said = job.communicate(timeout=60)[0]
        self.assertIn("Stopped early", said)
        self.assertEqual(job.returncode, 0, said)
        self.assertLess(len(self.cam.shots), 5)
        self.check_files(self.session())

    def test_downloads_while_the_shutter_is_open(self):
        self.camera()
        self.astro("shoot", "--seconds", 4, "--frames", 3, "--wait", *QUICK)
        self.assertTrue(any(opened for _, opened in self.cam.sent), self.cam.sent)
        self.assertCountEqual([name for name, _ in self.cam.sent], [name for name, _, _ in self.cam.shots])
        self.check_files(self.session())

    def test_downloads_when_the_camera_has_another_date(self):
        """Its date is in the file names. Here it is a day behind ours, then passes midnight."""
        self.camera(midnight_at=4)
        said = self.astro("shoot", "--seconds", 2, "--frames", 5, "--wait", *QUICK)
        days = [name[:4] for name, _, _ in self.cam.shots]
        self.assertTrue(days[0] == days[2] != days[3] == days[4], days)
        self.assertEqual(said.count("sent while shooting"), 4, said)          # the last has no exposure to go with
        self.check_files(self.session())


class Trouble(Case):
    def test_card_out(self):
        self.camera()
        self.photos.symlink_to(self.tmp / "no-card" / "om5astro")
        for words in (["shoot", "--seconds", 1, "--frames", 2], ["run", "--preset", "untracked"],
                      ["setup", "--preset", "untracked"], ["fetch", "--last", 1], ["stack"], ["where"],
                      ["sessions"], ["presets"]):
            with self.subTest(words[0]):
                self.assertIn("Is the SD card in?", self.astro(*words, code=1))
        self.assertEqual(self.cam.asked, [])
        other = self.tmp / "elsewhere"         # --out doesn't use the card
        other.mkdir()
        self.assertNotIn("SD card", self.astro("stack", "--out", other, code=1))

    def test_photos_still_in_the_old_folder(self):
        self.camera()
        old = self.photos.with_name("siril")
        for self.shutter in ("", "starttake+view"):    # without a new folder, then with one already begun
            shutil.rmtree(self.photos, ignore_errors=True)
            shutil.rmtree(old, ignore_errors=True)
            (old / "2026-01-02_2200_mine" / "lights").mkdir(parents=True)
            (old / "presets.txt").write_text("[mine]\nseconds = 8\n")
            for words in (["trial"], ["sessions"], ["shoot", "--preset", "mine", "--frames", 1]):
                said = self.astro(*words, code=1)
                self.assertIn("still in", said)
            subprocess.run(re.search(r"^  (mv .*)$", said, re.M)[1], shell=True, check=True)
            self.assertIn("2026-01-02_2200_mine", self.astro("sessions"))
            self.assertIn("mine: 8s", self.astro("presets"))
        self.assertEqual(self.cam.asked, [])

    def test_siril_folder_of_your_own_is_left_alone(self):
        own = self.photos.with_name("siril")
        (own / "images").mkdir(parents=True)
        self.assertIn("No sessions yet", self.astro("sessions"))
        self.astro("presets")
        self.assertEqual([p.name for p in own.iterdir()], ["images"])

    def test_link_lost_during_a_frame(self):
        self.camera(vanish_at=2)
        said = self.astro("shoot", "--seconds", 1, "--frames", 3, *QUICK)
        self.assertIn("Lost the camera", said)
        self.assertIn("Connected again", said)
        # The lost frame may or may not have been saved, so one extra is right, and more would not be.
        self.assertEqual(len(self.cam.shots), 4)
        after = [a for a in self.cam.asked if "starttake" in a or "imglist" in a or "cammode" in a]
        presses = [i for i, a in enumerate(after) if "starttake" in a]
        self.assertGreater(presses[2] - presses[1], 1, "the shutter command was sent again blindly")
        self.check_files(self.session())

    def test_broken_download_starts_again(self):
        self.camera(break_download=True)
        said = self.astro("shoot", "--seconds", 1, "--frames", 2, *QUICK)
        self.assertIn("starting it again", said)
        self.assertEqual(list(self.photos.glob("*/*/*.part")), [])
        self.check_files(self.session())

    def test_autofocus_left_on(self):
        self.camera(lights=1, autofocus=True)
        said = []
        job = self.start("run", "--seconds", 1, "--frames", 1, "--darks", 2, *QUICK)
        job.stdin.write("\nc\n\n")             # carry on with autofocus after the first light
        job.stdin.flush()
        for line in job.stdout:
            said.append(line)
            if "couldn't focus" in line and self.cam.autofocus:
                self.assertEqual(self.cam.kinds(), ["lights"])
                self.cam.autofocus = False     # switched off, set to manual focus, and switched on again
                self.cam.mode, self.cam.view, self.cam.back = "play", False, time.monotonic() + 4
                job.stdin.write("\n")
                job.stdin.flush()
        job.stdin.close()
        code = job.wait(60)
        job.stdout.close()
        said = "".join(said)
        self.assertNotIn("Traceback", said)
        self.assertEqual(code, 0, said)
        self.assertEqual(said.count("couldn't focus"), 1, said)
        self.assertEqual(self.cam.kinds(), ["lights", "darks", "darks"])
        self.check_files(self.session())

    def test_autofocus_noticed_at_the_first_light(self):
        """The first light isn't used, even if the script is then killed and the session resumed."""
        self.camera(lights=4, autofocus=True)
        job = self.start("run", "--seconds", 1, "--frames", 3, "--darks", 1, *QUICK)
        job.stdin.write("\n")
        job.stdin.flush()
        end = time.monotonic() + 60
        for line in job.stdout:
            if "autofocused for that picture" in line:
                break
        self.cam.autofocus = False             # switched off, set to manual focus, and switched on again
        self.cam.mode, self.cam.view, self.cam.back = "play", False, time.monotonic() + 3
        job.stdin.write("\n")
        job.stdin.flush()
        while len(self.cam.shots) < 3 and time.monotonic() < end:
            time.sleep(0.1)
        job.kill()
        job.communicate()
        time.sleep(2)                          # the camera finishes any picture it had started
        self.astro("run", "--resume", *QUICK, typed="\n" * 2)
        self.assertEqual(self.cam.kinds(), ["lights"] * 4 + ["darks"])
        names = [name for name, _, _ in self.cam.shots]
        self.assertEqual(sorted(p.name for p in self.session().glob("lights/*")), names[1:4])
        self.assertEqual(sorted(p.name for p in self.session().glob("darks/*")), names[4:])
        self.check_manners()

    def test_autofocus_with_nobody_there(self):
        self.camera(lights=0, autofocus=True)
        self.assertIn("Switch it to manual focus", self.astro("shoot", "--seconds", 1, "--frames", 2, *QUICK, code=1))
        self.shutter = ""
        shutil.rmtree(self.photos)
        self.assertIn("Switch it to manual focus", self.astro("trial", code=1))
        self.assertEqual(self.cam.shots, [])

    def test_autofocus_kept_if_nobody_answers(self):
        self.camera(autofocus=True)
        said = self.astro("shoot", "--seconds", 1, "--frames", 2, *QUICK)
        self.assertEqual(said.count("autofocused for that picture"), 1, said)
        self.assertIn("carrying on with autofocus", said)
        self.check_files(self.session())

    def test_flats_refused_then_skipped(self):
        self.camera(lights=1, refuse_mode_a=True)
        said = self.astro("run", "--seconds", 1, "--frames", 1, "--flats", 2, "--bias", 1, *QUICK,
                          typed="\n" * 3, code=1)
        self.assertIn("run --resume", said)
        self.astro("run", "--resume", *QUICK, typed="s\n")
        self.assertEqual(self.cam.kinds(), ["lights", "bias"])
        self.check_files(self.session())


class Pieces(Case):
    def presets(self, text):
        self.photos.mkdir()
        (self.photos / "presets.txt").write_text(text)

    def test_starter_presets_are_written_once(self):
        self.assertIn("tracked300", self.astro("presets"))
        path = self.photos / "presets.txt"
        path.write_text("[samyang135]\nseconds = 30\niso = 800\n")
        said = self.astro("presets")
        self.assertIn("samyang135: 30s ISO 800", said)
        self.assertNotIn("tracked300", said)

    def test_bad_presets_are_explained(self):
        self.presets("[a]\nseconds = 90\n")
        self.assertIn("'seconds' must be 1 to 60", self.astro("presets", code=1))
        (self.photos / "presets.txt").write_text("[a]\nseconds = 8\napature = 2\n")
        self.assertIn("'apature' isn't a setting", self.astro("presets", code=1))

    def test_apertures(self):
        self.assertEqual([om5astro.f_number(x) for x in ("4", "f4", "F/4.0", "2.8", "11")],
                         ["4.0", "4.0", "4.0", "2.8", "11"])

    def test_places_in_the_sky(self):
        """The ways Stellarium, JPL Horizons and people write RA and Dec."""
        for text in ("05h 35m 17.3s -05\u00b0 23' 28\"", "5h35m17.30s/-5\u00b023'28.0\"", "05 35 17.30 -05 23 28.0",
                     "05:35:17.3, \u221205:23:28", "RA 05h 35m 17.3s Dec -05\u00b0 23' 28\" (J2000)",
                     "83.82208 -5.39111", "5.588139h -5.39111"):
            ra, dec = om5astro.read_place(text)
            self.assertAlmostEqual(ra, 83.82208, delta=0.0001, msg=text)
            self.assertAlmostEqual(dec, -5.39111, delta=0.0001, msg=text)
        self.assertEqual(om5astro.read_place("83.2000 -0.2000"), (83.2, -0.2))
        self.assertAlmostEqual(om5astro.read_place("0h 0m 1s -0\u00b0 30' 0\"")[1], -0.5)
        self.assertEqual(om5astro.show_place(83.82208, -5.39111), "05h 35m 17.3s -05\u00b0 23' 28\"")
        for text in ("", "83.8", "05h 35m -05\u00b0", "25h 0m 0s 5\u00b0 0' 0\"", "5h 61m 0s 5\u00b0 0' 0\"", "83.8 -95", "q"):
            self.assertIsNone(om5astro.read_place(text), text)

    def turned(self, angle, centre=(simcam.RA, simcam.DEC)):
        """A matched picture, taken with the camera turned by this many degrees."""
        def pixel(place):
            x, y = simcam.place(place[0] - centre[0] + simcam.RA, place[1] - centre[1] + simcam.DEC, BIG)
            x, y, c, s = x - w / 2, y - h / 2, math.cos(math.radians(angle)), math.sin(math.radians(angle))
            return (w - 1) / 2 + x * c - y * s, (h - 1) / 2 + x * s + y * c
        w, h = BIG
        solved = unittest.mock.Mock(width=w, height=h, near=(*centre, simcam.WIDTH), pixel=pixel)
        solved.shows = lambda place: 0 <= pixel(place)[0] < w and 0 <= pixel(place)[1] < h
        return solved

    def test_distance_to_a_target(self):
        def move(angle, target):
            return om5astro.how_far(self.turned(angle), target)[-1]

        # 0.5 degrees up and 0.6 left with north up, in a picture that is 3.3 x 2.475 degrees.
        target = simcam.RA + 0.6 / math.cos(math.radians(simcam.DEC + 0.25)), simcam.DEC + 0.5
        for angle, seen in (0, "up 20%, left 18%"), (90, "up 24%, right 15%"), (180, "down 20%, right 18%"), (270, "down 24%, left 15%"):
            self.assertEqual(move(angle, target), "Move:     {} of the picture's height and {} of its width".format(*seen.split(", ")))
        self.assertIn("at the centre", move(0, (simcam.RA, simcam.DEC)))
        self.assertRegex(move(0, (simcam.RA, simcam.DEC - 2)), r"down 81% .* 0% .*\(it's outside the picture\)")
        self.assertRegex(move(90, (simcam.RA + 3, simcam.DEC)), r"up 12[01]% .* [0-3]% .*\(it's outside the picture\)")
        self.assertIn("go by the RA and Dec", move(0, (10.68, 41.27)))

        # Degrees of RA are smaller here, so the distance isn't what the two of them would suggest.
        cygnus = om5astro.how_far(self.turned(0, (313.7823, 47.1358)), (314.825, 44.5167))[:3]
        self.assertEqual(cygnus, ["RA:       +1.04\u00b0", "Dec:      -2.62\u00b0", "Distance: 2.72\u00b0 in all"])
        across = om5astro.how_far(self.turned(0, (359.5, 0)), (0.5, 0))
        self.assertEqual(across[:3], ["RA:       +1.00\u00b0", "Dec:      +0.00\u00b0", "Distance: 1.00\u00b0 in all"])
        self.assertAlmostEqual(om5astro.between((0, 89), (180, 89)), 2)
        for a, b in zip(om5astro.part_way((359.5, 0), (0.5, 0), 0.75), (0.25, 0)):
            self.assertAlmostEqual(a, b)

    def test_turns_of_the_dials(self):
        measure, moved = om5astro.measure_dials, lambda *v: [round(x, 6) for x in v]
        self.assertEqual(moved(*measure((313.8, 47.1), (318.3, 47.1), (318.3, 42.6))), [4.5, -4.5])
        self.assertEqual(moved(*measure((358, 10), (2.5, 10.1), (2.4, 14.6))), [4.5, 4.5])
        for places, why in ((((80, 10), (80, 14.5), (84.5, 14.5)), "pan dial should change the RA"),       # the wrong dials
                            (((80, 10), (84.5, 10), (84.5, 10)), "tilt dial should change the Dec"),       # not turned
                            (((80, 10), (84.5, 10), (85, 14.5)), "tilt dial should only change the Dec"),  # not tracking
                            (((80, 10), (84.5, 10.5), (84.5, 15)), "pan dial should only change the RA")): # at an angle
            with self.assertRaisesRegex(om5astro.CameraError, why):
                measure(*places)

        cygnus, nebula = (313.7823, 47.1358), (314.825, 44.5167)
        for saved, said in (("pan = +4.500\ntilt = +4.500", ["Dials:    pan 0.23 turns clockwise, tilt 0.58 turns anticlockwise"]),
                            ("pan = -4.500\ntilt = -4.500", ["Dials:    pan 0.23 turns anticlockwise, tilt 0.58 turns clockwise"]),
                            ("", []), ("pan = 4.5", []), ("pan = 0.0\ntilt = 4.5", []), ("pan = x\ntilt = y", [])):
            with unittest.mock.patch.object(om5astro, "recall", return_value=saved):
                self.assertEqual(om5astro.dial_turns(cygnus, nebula), said, saved)
        with unittest.mock.patch.object(om5astro, "recall", return_value="pan = +4.500\ntilt = +4.500"):
            self.assertEqual(om5astro.dial_turns((359, 0), (1, 0)), ["Dials:    pan 0.44 turns clockwise, tilt 0.00 turns"])
            self.assertEqual(om5astro.dial_turns(cygnus, cygnus), [])
            self.assertIn("by hand", om5astro.dial_turns((0, 0), (20, 0))[0])

    def test_how_much_brighter_to_make_flats(self):
        def picked(offered, current="0.0"):
            cam = om5astro.Camera("127.0.0.1:9")
            asked = []
            with unittest.mock.patch.object(cam, "properties", return_value={"expcomp": (True, current, offered.split())}), \
                    unittest.mock.patch.object(cam, "ensure", side_effect=lambda prop, wanted, *_: asked.append(wanted)):
                cam.brighten(2.0, quiet=True)
            return asked, cam.usual_brightness

        self.assertEqual(picked("-2.0 -1.0 0.0 +1.0 +2.0 +3.0"), (["+2.0"], "0.0"))
        self.assertEqual(picked("-3 -2 -1 0 1 2 3", "-1"), (["2"], "-1"))
        self.assertEqual(picked("-1.0 -0.5 0.0 0.5 1.0"), (["1.0"], "0.0"))        # as near as it goes
        self.assertEqual(picked("0.0"), ([], None))
        self.assertEqual(picked("-1.0 0.0"), ([], None))
        self.assertEqual(picked("dark bright"), ([], None))

    def test_picture_when_the_sky_cannot_be_evened_out(self):
        ran = []

        def siril(out, work, script, steps, log):
            ran.append(steps)
            if fails(steps):
                raise om5astro.CameraError("Siril failed")
        fails = lambda steps: "rmgreen" in steps
        with unittest.mock.patch.object(om5astro, "siril_steps", siril), unittest.mock.patch("builtins.print") as said:
            om5astro.make_picture(self.tmp, self.tmp, "result", "preview")
            self.assertEqual(ran[1], ["requires 1.2.0", "set16bits", "load result", "autostretch", "savejpg preview 95", "close"])
            self.assertIn("couldn't even out the sky", said.call_args[0][0])
            fails = lambda steps: True
            self.assertRaises(om5astro.CameraError, om5astro.make_picture, self.tmp, self.tmp, "result", "preview")

    def test_gaps_in_a_drizzle(self):
        def gaps(*shifts):
            return om5astro.gaps([[1, 0, x, 0, 1, y, 0, 0, 1] for x, y in shifts], (5240, 3912))

        self.assertEqual(gaps((0, 0)), 0.75)                   # 1 pixel in 4 is red
        self.assertEqual(gaps(*[(6, -4)] * 30), 0.75)          # whole mosaics apart, so no help
        self.assertEqual(gaps((0, 0), (1, 0)), 0.5)
        self.assertEqual(gaps((0, 0), (1, 0), (0, 1), (1, 1)), 0)
        self.assertEqual(gaps((8, 2), (3, -4), (-6, 5), (1, 7)), 0)
        self.assertGreater(gaps(*[(n / 10, n / 60) for n in range(24)]), 0.2)      # drifting one way isn't enough
        still = [1, 0, 0, 0, 1, 0, 0, 0, 1]
        self.assertEqual(om5astro.gaps([still, [0] * 9], (5240, 3912)), 0.75)      # one that couldn't be lined up
        turned = [math.cos(0.001), -math.sin(0.001), 0, math.sin(0.001), math.cos(0.001), 0, 0, 0, 1]
        self.assertLess(om5astro.gaps([still, turned], (5240, 3912)), 0.75)        # the shift differs across the picture

    def test_when_drizzle_is_refused(self):
        lights, darks = [self.tmp / "big.ORF"], [None] * 3
        with open(lights[0], "wb") as f:
            f.truncate(18_000_000)

        def refused(version, free, darks=darks):
            with unittest.mock.patch.object(om5astro, "output", return_value=version), \
                    unittest.mock.patch.object(om5astro, "siril_command", return_value=["siril-cli"]), \
                    unittest.mock.patch.object(Path, "read_text", return_value=f"MemFree: 1 kB\nMemAvailable:  {free} kB\n"):
                try:
                    om5astro.check_drizzle(lights, darks)
                except om5astro.CameraError as e:
                    return str(e)
            return ""

        self.assertEqual(refused("siril 1.4.6", 1_900_000), "")
        self.assertEqual(refused("siril 2.0.0", 1_900_000), "")
        self.assertIn("this is 1.2.1", refused("siril 1.2.1", 1_900_000))
        self.assertIn("needs Siril 1.4", refused("", 1_900_000))
        self.assertIn("there is 0.4 GB", refused("siril 1.4.6", 400_000))
        self.assertIn("found 2", refused("siril 1.4.6", 1_900_000, darks[:2]))

    def test_names_of_objects(self):
        new = "name,ra,dec,diameter,mag,alias\nM42,83.81817,-5.390222,66,4,Orion nebula/NGC1976/Sh2-281\nSh2-50,276.37668,-14.711743,"
        old = "Code;RA;N/S;DEC;Diameter;mag;Name;Alias;\nM42;5.587878;-;5.390222;66;4;Orion nebula;NGC1976/Sh2-281;\n" \
              "Sh2-50;18.425112;-;14.711743;;;;;"
        for lists in (new, old, "cat: messier.csv: No such file or directory\n" + old):
            with unittest.mock.patch.object(om5astro, "output", return_value=lists):
                for text in ("M42", "m 42", "Messier 42", "NGC 1976", "orion nebula", "sh2-281"):
                    name, (ra, dec) = om5astro.find_target(text)
                    self.assertEqual(name, "M42, Orion nebula")
                    self.assertAlmostEqual(ra, 83.81817, delta=0.0001)
                    self.assertAlmostEqual(dec, -5.390222)
                self.assertAlmostEqual(om5astro.find_target("Sh2-50")[1][0], 276.37668, delta=0.0001)
                for text in ("M43", "M4", "hello"):
                    self.assertIsNone(om5astro.find_target(text), text)
                self.assertEqual(om5astro.find_target("83.5 -5.25"), ("", (83.5, -5.25)))

    def test_newest_picture(self):
        """A light taken since the preview shows where the camera points now."""
        (self.tmp / "lights").mkdir()
        self.assertEqual(om5astro.newest_pictures(self.tmp), [])
        for age, name in enumerate(("lights/P1010002.ORF", "live.jpg", "lights/P1010001.ORF")):
            (self.tmp / name).write_text("")
            os.utime(self.tmp / name, (10 ** 9 - age, 10 ** 9 - age))
        self.assertEqual([p.name for p in om5astro.newest_pictures(self.tmp)], ["P1010002.ORF"])
        os.utime(self.tmp / "live.jpg")
        self.assertEqual([p.name for p in om5astro.newest_pictures(self.tmp)], ["live.jpg"])

    def test_next_file_name(self):
        courier = om5astro.Courier(None, None, 1)
        courier.last = "/DCIM/100OMSYS/P1010041.ORF"
        self.assertEqual(courier.next_name(), "/DCIM/100OMSYS/P1010042.ORF")
        courier.last = "/DCIM/100OMSYS/P1019999.ORF"
        self.assertIsNone(courier.next_name())
        for day, after in ("PC31", "P101"), ("P131", "P201"), ("P930", "PA01"), ("PA09", "PA10"):
            self.assertEqual(om5astro.next_day(f"/DCIM/100OMSYS/{day}0042.ORF"), f"/DCIM/100OMSYS/{after}0042.ORF")
        self.assertEqual(om5astro.next_day("/DCIM/100OMSYS/ASTR0042.ORF"), "")


# ---- Siril -----------------------------------------------------------------

def read_fits(path, layer=1):
    """(width, height, the pixels of one colour) of an 8 or 16-bit colour FITS file. 0 is red, 1 green and 2 blue."""
    data = path.read_bytes()
    head, at = {}, 0
    while "END" not in head:
        for i in range(at, at + 2880, 80):
            line = data[i:i + 80].decode("latin-1")
            head[line[:8].strip()] = line[10:].split("/")[0].strip()
        at += 2880
    if head["BITPIX"] not in ("8", "16") or head["NAXIS"] != "3":
        raise ValueError(f"unexpected FITS: BITPIX {head['BITPIX']}, NAXIS {head['NAXIS']}")
    w, h = int(head["NAXIS1"]), int(head["NAXIS2"])
    size = w * h * int(head["BITPIX"]) // 8
    start = at + size * layer
    return w, h, struct.unpack(f">{w * h}{'B' if head['BITPIX'] == '8' else 'h'}", data[start:start + size])


@unittest.skipUnless(om5astro.siril_command(), "Siril isn't installed")
class Siril(Case):
    def siril_settings(self):
        return {p.name: p.read_text() for p in (self.home / ".config" / "siril").glob("*.ini")}

    def own_settings(self):
        """Give this test's home folder a Siril set to 32 bits, as yours may be."""
        if not shutil.which("siril-cli"):
            return {}                          # on a phone it lives in Ubuntu, out of reach
        script = self.tmp / "own.ssf"
        script.write_text("requires 1.2.0\nset32bits\nclose\n")
        subprocess.run(["siril-cli", "-d", str(self.tmp), "-s", str(script)], check=True, timeout=60,
                       env={**os.environ, "HOME": str(self.home), "XDG_CONFIG_HOME": ""},
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        found = self.siril_settings()
        self.assertTrue(any("force_16bit=false" in text for text in found.values()), found)
        return found

    def fill(self, **counts):
        """A session that has already been shot."""
        folder, n = self.photos / "2026-01-02_2200_test", 0
        for kind in ("lights", "darks", "flats", "bias"):
            (folder / kind).mkdir(parents=True)
            for _ in range(counts.get(kind, 0)):
                n += 1
                (folder / kind / f"TEST{n:04d}.ORF").write_bytes(simcam.picture(kind, n, BIG))
        return folder

    def test_stack(self):
        before = self.own_settings()
        folder = self.fill(lights=6, darks=4, flats=4, bias=4)
        said = self.astro("stack")
        self.assertIn("6 lights with 4 darks, 4 flats, 4 bias", said)
        self.assertIn("6 registered", said)
        self.assertFalse((folder / "process").exists(), "temporary files were left behind")
        self.assertEqual(self.siril_settings(), before, "Siril's own settings were changed")

        w, h, green = read_fits(folder / "result.fit")
        self.assertEqual((w, h), BIG)

        def patch(x, y):
            """The brightness of the sky around here. FITS rows start at the bottom."""
            return statistics.median(v for row in range(y - 20, y + 20)
                                     for v in green[(h - 1 - row) * w + x - 20:(h - 1 - row) * w + x + 20])
        sky = statistics.median(green)
        grain = 1.48 * statistics.median(abs(v - sky) for v in green)
        corners = max(abs(patch(x, y) - patch(w // 2, h // 2))
                      for x, y in ((40, 40), (w - 40, 40), (40, h - 40), (w - 40, h - 40)))
        self.assertLess(corners, 2 * grain, "the corners are still dark")

        trail = max(statistics.median(green[(h - 1 - y) * w + x] for x in range(20, w - 20)
                                      if 0 <= (y := simcam.trail_at(x) + off) < h)
                    for off in range(-12, 13)) - sky       # the tracker slips, so it could be a little way off
        self.assertLess(trail, 2 * grain, "the satellite trail is still there")

        near = bytearray(w * h)
        for x, y, _ in simcam.star_places(BIG):
            for row in range(max(0, int(y) - 14), min(h, int(y) + 26)):
                left, right = max(0, int(x) - 14), min(w, int(x) + 30)
                if left < right:
                    near[row * w + left:row * w + right] = b"\1" * (right - left)
        # The edges aren't covered by every light, so they are left out.
        hot = sum(1 for y in range(20, h - 20) for x in range(20, w - 20)
                  if green[(h - 1 - y) * w + x] > sky + 10 * grain and not near[y * w + x])
        self.assertLess(hot, 100, "there are still hot pixels")

    def test_sky_glow(self):
        """It is taken out of the picture to look at, but left in the stack to edit."""
        folder = self.fill(flats=3, bias=3)
        for n in range(3):
            (folder / "lights" / f"P101{n:04d}.ORF").write_bytes(simcam.picture("lights", n, BIG, glow=60))
        self.assertNotIn("couldn't even out", self.astro("stack"))
        script = self.tmp / "look.ssf"
        script.write_text("requires 1.2.0\nload preview.jpg\nsave look\nclose\n")
        subprocess.run(om5astro.siril_run(folder, self.tmp, script), stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

        def corners(name):
            """[red, green, blue] at the top left, and at the bottom right."""
            found = [], []
            for layer in range(3):
                w, h, light = read_fits(folder / name, layer)
                for spot, x, y in zip(found, (60, w - 60), (h - 60, 60)):              # rows start at the bottom
                    spot.append(statistics.mean(sorted(light[r * w + c] for r in range(y - 30, y + 30)
                                                       for c in range(x - 30, x + 30))[600:-600]))
            return found
        dark, bright = corners("result.fit")
        self.assertGreater(bright[1] - dark[1], 30, "the stack should be left as it is")
        dark, bright = corners("look.fit")
        for a, b in zip(dark, bright):
            self.assertLess(abs(a - b), 0.08 * a, f"the glow is still there: {dark}, {bright}")
        for red, green, blue in (dark, bright):
            self.assertLess(green, 1.04 * (red + blue) / 2, "it is still green")

    def test_drizzle(self):
        """Twelve lights, shifted so that between them the red and blue pixels cover everything."""
        version = re.search(r"(\d+)\.(\d+)", om5astro.output([*om5astro.siril_command(), "--version"]))
        if not version or (int(version[1]), int(version[2])) < (1, 4):
            self.skipTest("this Siril is too old to drizzle")
        before = self.own_settings()
        folder = self.fill(darks=4)
        shifts = [(n % 4 * 2.5, n // 4 * 2.67) for n in range(12)]

        def add(some):
            for n in some:
                (folder / "lights" / f"P101{n:04d}.ORF").write_bytes(
                    simcam.picture("lights", 10 + n, BIG, slip=shifts[n], blur=0.8))
        (folder / "result.fit").write_text("the ordinary stack")
        add(range(3))
        said = self.astro("stack", "--drizzle", code=1)
        self.assertRegex(said, r"can't be drizzled, as about \d\d% of the colours would have gaps")
        self.assertFalse((folder / "process").exists(), "temporary files were left behind")
        add(range(3, 12))
        said = self.astro("stack", "--drizzle")
        self.assertIn("with drizzle: 12 lights with 4 darks", said)
        self.assertIn("12 registered", said)
        self.assertEqual((folder / "result.fit").read_text(), "the ordinary stack")
        self.assertEqual(sorted(p.name for p in folder.iterdir()), [
            "bias", "darks", "drizzle.fit", "drizzle.jpg", "flats", "lights", "result.fit", "siril.log"])
        self.assertEqual(self.siril_settings(), before, "Siril's own settings were changed")

        edge = 30
        for layer, colour in enumerate(("red", "green", "blue")):
            w, h, light = read_fits(folder / "drizzle.fit", layer)
            self.assertEqual((w, h), (1500, 1125))
            sky = statistics.median(light)
            grain = 1.48 * statistics.median(abs(v - sky) for v in light)
            inside = [v for row in range(edge, h - edge) for v in light[row * w + edge:(row + 1) * w - edge]]
            self.assertEqual(inside.count(-32768), 0, f"there are gaps in the {colour}")
            # Every star is there and in its place, whichever light the others were lined up with.
            stars = [(x, y) for x, y, bright in simcam.star_places(BIG)
                     if bright > 500 and 50 < x < BIG[0] - 50 and 50 < y < BIG[1] - 50]

            def seen(x, y):
                column, row = round(x * 1.5 + 0.25), h - 1 - round(y * 1.5 + 0.25)
                return max(light[r * w + c] for r in range(row - 1, row + 2) for c in range(column - 1, column + 2)) > sky + 8 * grain
            self.assertTrue(any(all(seen(x + a, y + b) for x, y in stars) for a, b in shifts), f"{colour} stars are missing")

    @unittest.skipUnless(om5astro.has_solver(), "solve-field isn't installed")
    def test_comet(self):
        """Uneven gaps, and cloud at the start and in the middle. The comet should still be sharp."""
        folder = self.fill(darks=4)
        minutes = 0, 3, 6, 15, 18, 21, 24, 32, 40
        times = [simcam.COMET[0] + timedelta(minutes=m) for m in minutes]
        for n, when in enumerate(times, 1):
            (folder / "lights" / f"P101{n:04d}.ORF").write_bytes(
                simcam.picture("lights", n, BIG, when, comet=True, cloud=n in (1, 5)))
        (folder / "result.fit").write_text("the ordinary stack")
        first, last = simcam.comet_at(times[0]), simcam.comet_at(times[-1])
        typed = f"what?\n10h 0m 0s +20 0 0\n{om5astro.show_place(*first)}\n{last[0]:.5f} {last[1]:.5f}\n"
        with SOLVER:
            said = self.astro("stack", "--comet", typed=typed)
        self.assertIn("P1010001.ORF: 2 January 2026, 22:00:00 UTC", said)
        self.assertIn("That needs an RA and a Dec", said)
        self.assertIn("10h 00m 00.0s +20\u00b0 00' 00\" isn't in the picture", said)
        self.assertIn("7 registered", said)
        self.assertEqual((folder / "result.fit").read_text(), "the ordinary stack")
        self.assertEqual(sorted(p.name for p in folder.iterdir()), [
            "bias", "comet.fit", "comet.jpg", "comet.txt", "darks", "flats", "lights", "result.fit", "siril.log"])

        w, h, green = read_fits(folder / "comet.fit")
        sky = statistics.median(green)
        grain = 1.48 * statistics.median(abs(v - sky) for v in green)
        # It stays where it was in whichever light Siril lined the others up with.
        spots = [[a + s * (n // 5) for a, s in zip(simcam.place(*simcam.comet_at(when), BIG), simcam.SLIP)]
                 for n, when in enumerate(times, 1)]

        def light(x, y):
            return green[(h - 1 - y) * w + x] - sky
        peak, x, y = max((light(x, y), x, y) for x in range(20, w - 20) for y in range(20, h - 20))
        self.assertLess(min(math.dist((x, y), spot) for spot in spots), 2, "that isn't the comet")
        self.assertGreater(peak, 20 * grain)
        across = sum(light(x + n, y) > peak / 2 for n in range(-20, 21))
        down = sum(light(x, y + n) > peak / 2 for n in range(-20, 21))
        self.assertLessEqual(max(across, down), 5, "the comet is smeared")
        stars = sum(light(x, y) > peak / 2 for x in range(20, w - 20) for y in range(20, h - 20)) - across * down
        self.assertLess(stars, 30, "the stars are still there")

        with SOLVER:                           # the answers are kept, for Enter to use again
            said = self.astro("stack", "--comet", typed="\n", code=1)
        self.assertIn(f"(Enter for {om5astro.show_place(*first)})", said)
        self.assertIn(f"(Enter for {om5astro.show_place(*last)})", said)
        self.assertIn("nobody there to answer", said)

    @unittest.skipUnless(om5astro.has_solver(), "solve-field isn't installed")
    def test_where_and_distance(self):
        before = self.own_settings()
        self.fill()
        self.assertIn("no pictures in it yet", self.astro("distance", "05:35:17.3", "-05:23:28", code=1))
        (self.photos / "2026-01-02_2200_test" / "lights" / "TEST0001.ORF").write_bytes(simcam.picture("lights", 1, BIG))
        with SOLVER:
            said = self.astro("distance", typed="hello\n84.5 -4.6\n")
        self.assertIn("That isn't an RA and a Dec, or an object", said)
        self.assertRegex(said, r"RA: +\+0\.6[789]\u00b0\nDec: +\+0\.(78|79|80)\u00b0\n")
        self.assertRegex(said, r"Move: +up 3[123]% of the picture's height and left 2[01]% of its width\n")
        with SOLVER:
            said = self.astro("where")
        at = re.search(r"RA (\d+)h (\d+)m (\d+)s, Dec ([+-]?\d+)\D+(\d+)' (\d+)", said)
        self.assertTrue(at, said)
        ra = 15 * (int(at[1]) + int(at[2]) / 60 + int(at[3]) / 3600)
        dec = abs(int(at[4])) + int(at[5]) / 60 + int(at[6]) / 3600
        self.assertAlmostEqual(ra, simcam.RA, delta=0.03)
        self.assertAlmostEqual(-dec, simcam.DEC, delta=0.03)
        self.assertEqual(self.siril_settings(), before, "Siril's own settings were changed")

    def test_dials(self):
        """A geared head whose dials move the view by -0.6 degrees of RA and +0.5 of Dec. It's cloudy at first."""
        before = self.own_settings()
        aim = [(simcam.RA, simcam.DEC), (simcam.RA - 0.6, simcam.DEC), (simcam.RA - 0.6, simcam.DEC + 0.5)]
        self.camera(size=BIG, aims=[(200, 60), *aim])          # there are no stars at the first
        said = self.astro("dials", "--seconds", 1, *QUICK, typed="\n" * 4)
        self.assertIn("Couldn't match the stars", said)
        found = re.search(r"pan +([+-][\d.]+)\u00b0 in RA\n +tilt +([+-][\d.]+)\u00b0 in Dec\n", said)
        self.assertTrue(found, said)
        self.assertAlmostEqual(float(found[1]), -0.6, delta=0.02)
        self.assertAlmostEqual(float(found[2]), 0.5, delta=0.02)
        self.assertEqual(self.cam.kinds(), ["lights"] * 4)
        self.check_files(self.session())
        said = self.astro("distance", simcam.RA, simcam.DEC)
        self.assertRegex(said, r"\nDials: +pan (0\.9[789]|1\.0[0123]) turns anticlockwise, tilt (0\.9[789]|1\.0[0123]) turns anticlockwise\n")
        self.assertEqual(self.siril_settings(), before, "Siril's own settings were changed")

    def test_preview_while_shooting(self):
        before = self.own_settings()
        self.camera(size=BIG)
        said, stacked = [], None
        with SOLVER:
            job = self.start("shoot", "--seconds", 3, "--frames", 25, "--wait", "--preview", *QUICK)
            for line in job.stdout:            # stop as soon as it has stacked some, however slow this computer is
                said.append(line)
                if not stacked:
                    stacked = re.search(r"Preview: ([2-9]|\d\d) of \1 lights in live.jpg, stars about \d", line)
                    if stacked:
                        job.send_signal(signal.SIGINT)
            code = job.wait(60)
            job.stdin.close()
            job.stdout.close()
        said = "".join(said)
        self.assertNotIn("Traceback", said)
        self.assertTrue(stacked, said)
        self.assertEqual(code, 0, said)
        folder = self.session()
        self.assertTrue((folder / "live.jpg").exists())
        self.assertFalse((folder / "quick").exists(), "temporary files were left behind")
        self.assertEqual(self.siril_settings(), before, "Siril's own settings were changed")
        self.check_files(folder)


# ---- running several at once -----------------------------------------------

def each(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from each(item)
        else:
            yield item


def main():
    words = [w.lower() for w in sys.argv[1:]]
    if any(w.startswith("-") for w in words):
        sys.exit(__doc__.strip())
    tests = [t for t in each(unittest.defaultTestLoader.loadTestsFromModule(sys.modules["__main__"]))
             if not words or any(w in t.id().lower() for w in words)]
    if not tests:
        sys.exit("No test has that in its name")
    # Most of the time goes on waiting for the camera, so several can share a small computer.
    # The slowest go first, so that none is left running alone at the end.
    slow = ("test_run", "test_preview", "test_resume", "test_autofocus_noticed", "test_autofocus_left", "test_comet", "test_stack", "test_dials", "test_drizzle")
    tests.sort(key=lambda t: next((i for i, s in enumerate(slow) if s in t.id()), len(slow)))
    began, problems, skipped = time.monotonic(), 0, 0

    def go(test):
        start, result = time.monotonic(), unittest.TestResult()
        test.run(result)
        return test, result, time.monotonic() - start

    with ThreadPoolExecutor(8) as pool:
        for test, result, took in pool.map(go, tests):
            name = test.id().split(".", 1)[1]
            bad = result.failures + result.errors
            word = "FAILED" if bad else "skipped" if result.skipped else "ok"
            print(f"{word:8}{name} ({result.skipped[0][1] if result.skipped else f'{took:.0f}s'})", flush=True)
            for _, why in bad:
                print("    " + why.strip().replace("\n", "\n    "), flush=True)
            problems, skipped = problems + bool(bad), skipped + bool(result.skipped)
    print(f"\n{len(tests) - problems - skipped} passed, {problems} failed, {skipped} skipped, "
          f"in {time.monotonic() - began:.0f}s")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
