# SPDX-License-Identifier: GPL-3.0-only
"""Synthetic fixtures only. Never open a real game, Fluffy profile or user ZIP."""

import copy
import json
from pathlib import Path
import shutil
import struct
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

import app
import compatibility
import doctor as d
import engine
import finals
import paths

SCENE = "natives/stm/demo/coat.scn.20"
META = b"name=Coat\r\nversion=2.3\r\nauthor=Another Artist\r\n"
KIND = 4321


def scene(crc, tail=b"demo"):
    return struct.pack("<4s5I3Q2I", b"RSZ\0", 16, 0, 1, 0, 0, 48, 56, 56, KIND, crc) + tail


def package(path, crc=10, ini=META, tail=b"demo", name=SCENE):
    with ZipFile(path, "w") as z:
        z.writestr("modinfo.ini", ini)
        z.writestr(name, scene(crc, tail))
        z.writestr("note.txt", b"keep me")


def archives(game, manager, crc=10, tail=b"demo"):
    raw = scene(crc, tail)
    a, b = engine.key(SCENE)
    pak = game / "re_chunk_000.pak"
    pak.write_bytes(
        struct.pack("<4sIII2I5Q", b"KPKA", 4, 1, 0, a, b, 64, len(raw), len(raw), 0, 0) + raw
    )
    name = pak.name.encode() + b"\0"
    index = struct.pack("<4s5I", b"ARCH", 7, 1, len(name), 8, 2) + name
    (manager / "ArchiveList.bin").write_bytes(index + struct.pack("<IIQQII", 0, 1, 0, 16, a, b))


def rule():
    return {
        "before": engine.digest(scene(10)),
        "after": engine.digest(scene(20)),
        "transitions": [[KIND, 10, 20]],
    }


class Community(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.manager = self.home / "Fluffy" / "Games" / "SF6"
        self.mods = self.manager / "Mods"
        self.game = self.home / "steamapps" / "common" / "game"
        for path in (self.mods, self.game):
            path.mkdir(parents=True)
        (self.game / "StreetFighter6.exe").touch()
        (self.home / "steamapps" / "appmanifest_1364780.acf").write_text(
            '"buildid" "777" "StateFlags" "4"'
        )
        archives(self.game, self.manager)
        self.zip = self.mods / "别人的衣服.zip"
        package(self.zip)
        self.initial = engine.file_hash(self.zip)
        self.db = dict(
            build="777",
            targets={},
            aliases={},
            paths=[SCENE],
            checks_at_baseline={},
            references={SCENE: dict(layout=engine.rsz(scene(10))[0], types=[str(KIND)])},
        )
        self.enterContext(
            patch(
                "finals.load_json",
                side_effect=lambda p: (
                    copy.deepcopy(self.db) if p.name == "sf6.json" else engine.load_json(p)
                ),
            )
        )
        self.enterContext(patch("compatibility.rules", return_value={SCENE: rule()}))
        self.processes = self.enterContext(patch("doctor.running", return_value=[]))

    def scan(self, mode="check", more=False, mods=None):
        return d.run(
            mods or self.mods,
            self.game,
            self.manager,
            self.home / "runs",
            mode,
            release_dir=self.home,
            include_others=more,
        )

    def register(self):
        return finals.register(
            self.zip, engine.file_hash(self.zip), self.game, self.manager, self.home, personal=True
        )

    def test_personal_registration_and_round_trip(self):
        self.assertTrue(self.register()["changed"])
        self.assertFalse(self.register()["changed"])
        self.assertEqual(self.scan()["counts"], {d.GOOD: 1})
        archives(self.game, self.manager, 20)
        self.assertEqual(self.scan()["counts"], {d.NEED: 1})
        self.assertEqual(engine.file_hash(self.zip), self.initial)
        row = self.scan("repair")["packages"][0]
        self.assertEqual(row["status"], d.FIXED)
        self.assertEqual(engine.file_hash(Path(row["backup"])), self.initial)
        self.assertEqual(engine.file_hash(self.zip), row["after"])
        self.assertEqual(self.scan()["counts"], {d.GOOD: 1})
        with ZipFile(self.zip) as z:
            self.assertEqual(z.read("modinfo.ini"), META)
            self.assertEqual(z.read("note.txt"), b"keep me")
            self.assertEqual(z.read(SCENE), scene(20))

    def test_unregistered_is_opt_in_and_always_copy(self):
        archives(self.game, self.manager, 20)
        self.assertEqual(self.scan()["packages"], [])
        self.assertEqual(self.scan(more=True)["counts"], {d.NEED: 1})
        row = self.scan("repair", True)["packages"][0]
        self.assertEqual(row["status"], d.COPY)
        self.assertEqual(engine.file_hash(self.zip), self.initial)
        with ZipFile(row["output"]) as z:
            self.assertEqual(z.read("modinfo.ini"), META)
            self.assertEqual(z.read(SCENE), scene(20))

    def test_unregistered_rejects_unknown_or_inconsistent_proof(self):
        archives(self.game, self.manager, 20)
        for bad in ({}, {SCENE: {**rule(), "before": "0" * 64}}, {SCENE: {**rule(), "after": "0" * 64}}):
            with patch("compatibility.rules", return_value=bad):
                self.assertEqual(self.scan("repair", True)["counts"], {d.REVIEW: 1})
        package(self.zip, crc=22)
        self.assertEqual(self.scan("repair", True)["counts"], {d.REVIEW: 1})

    def test_changed_layout_and_unmapped_scene_stop(self):
        self.register()
        archives(self.game, self.manager, 20, b"drift")
        self.assertEqual(self.scan("repair")["counts"], {d.REVIEW: 1})
        self.assertEqual(engine.file_hash(self.zip), self.initial)
        package(self.zip, name="natives/stm/demo/unknown.scn.20")
        with self.assertRaises(ValueError):
            self.register()

    def test_different_metadata_and_custom_scene_stop(self):
        self.register()
        archives(self.game, self.manager, 20)
        for ini, tail in ((b"author=changed", b"demo"), (META, b"custom")):
            package(self.zip, ini=ini, tail=tail)
            self.assertEqual(self.scan("repair")["counts"], {d.REVIEW: 1})

    def test_missing_cache_busy_and_custom_directory_only_copy(self):
        self.register()
        archives(self.game, self.manager, 20)
        self.processes.return_value = ["Modmanager.exe"]
        self.assertEqual(self.scan("repair")["counts"], {d.COPY: 1})
        self.processes.return_value = []
        custom = self.home / "other"
        custom.mkdir()
        shutil.copy2(self.zip, custom / self.zip.name)
        self.assertEqual(self.scan("repair", mods=custom)["counts"], {d.COPY: 1})
        (self.manager / "ArchiveList.bin").unlink()
        self.assertEqual(self.scan("repair")["counts"], {d.COPY: 1})
        self.assertEqual(engine.file_hash(self.zip), self.initial)

    def test_readback_error_rolls_back(self):
        self.register()
        archives(self.game, self.manager, 20)

        def fail_once(path):
            value = engine.file_hash(path)
            if path == self.zip and value != self.initial:
                raise OSError("readback")
            return value

        with patch("doctor.file_hash", side_effect=fail_once):
            row = self.scan("repair")["packages"][0]
        self.assertEqual(row["status"], d.REVIEW)
        self.assertIn("已恢复", row["detail"])
        self.assertEqual(engine.file_hash(self.zip), self.initial)

    def test_registration_failure_does_not_create_local_index(self):
        original = finals.atomic

        def save(path, content):
            if path.name == finals.LIST:
                raise OSError("disk")
            original(path, content)

        with patch("finals.atomic", side_effect=save), self.assertRaises(OSError):
            self.register()
        self.assertFalse((self.home / finals.INDEX).exists())

    def test_unsupported_version_and_corrupt_zip_isolated(self):
        bad = self.mods / "bad.zip"
        bad.write_bytes(b"bad")
        package(self.mods / "future.zip", name="natives/stm/demo/coat.scn.21")
        self.assertEqual(self.scan(more=True)["counts"], {d.GOOD: 1, d.REVIEW: 1, d.FAIL: 1})

    def test_untrusted_zip_paths_rejected_before_registration(self):
        for name in ("../escape", "note.txt.", "/root", "a//b", "NOTE.TXT", "symlink"):
            package(self.zip)
            with ZipFile(self.zip, "a") as z:
                item = ZipInfo(name)
                if name == "symlink":
                    item.external_attr = 0o120777 << 16
                z.writestr(item, b"file")
            with self.assertRaises(ValueError):
                self.register()

    def test_registration_needs_current_signatures(self):
        archives(self.game, self.manager, 20)
        with self.assertRaises(ValueError):
            self.register()
        self.assertFalse((self.home / finals.INDEX).exists())

    def test_cli_exit_codes_and_fluffy_path(self):
        args = [
            "--mode",
            "check",
            "--game",
            str(self.game),
            "--manager",
            str(self.home / "Fluffy"),
            "--reports",
            str(self.home / "runs"),
        ]
        self.assertEqual(paths.manager_folder(self.mods), self.manager)
        with patch("doctor.library", return_value=copy.deepcopy(self.db)):
            self.assertEqual(app.main(args), 2)
            self.assertEqual(app.main(args + ["--include-others"]), 0)
            self.zip.write_bytes(b"bad")
            self.assertEqual(app.main(args + ["--include-others"]), 1)

    def test_registration_with_project_author_guard(self):
        with self.assertRaises(ValueError):
            finals.register(self.zip, self.initial, self.game, self.manager, self.home)
        package(self.zip, ini=b"name=Test\nauthor=nzy333\n")
        ok = finals.register(self.zip, engine.file_hash(self.zip), self.game, self.manager, self.home)
        self.assertTrue(ok["changed"])
        with self.assertRaises(ValueError):
            self.register()

    def test_reports_must_be_outside_mods(self):
        with self.assertRaises(ValueError):
            d.run(self.mods, self.game, self.manager, self.mods / "reports")

    def test_local_settings_and_extra_steam_library(self):
        path = self.home / "settings.json"
        paths.save_settings(self.game, self.manager, path)
        self.assertEqual(
            paths.read_settings(path), {"game": self.game.resolve(), "manager": self.manager.resolve()}
        )
        path.write_text("{")
        self.assertEqual(paths.read_settings(path), {})
        lib = self.home / "steamapps" / "libraryfolders.vdf"
        lib.write_text('"path" ' + json.dumps(str(self.manager)))
        self.assertEqual(list(paths.libraries(self.home)), [self.home, self.manager])


class PublicCatalog(unittest.TestCase):
    def test_anonymous_distribution(self):
        db = finals.library(index={"version": 1, "added": {}, "retired": []})
        self.assertTrue(db["targets"])
        for uid, target in db["targets"].items():
            self.assertRegex(uid, r"^[0-9a-f]{64}$")
            self.assertEqual(set(target), {"profile", "sha256"})
        for name, rule_data in compatibility.rules().items():
            self.assertIn(name, db["references"])
            for kind, old, new in rule_data["transitions"]:
                self.assertIn(str(kind), db["references"][name]["types"])
                self.assertNotEqual(old, new)

    def test_bad_rsz_and_unavailable_process_list(self):
        for raw in (b"", scene(20)[:45], b"RSZ\0" + bytes(60)):
            with self.assertRaises(ValueError):
                engine.rsz(raw)
        with patch("doctor.subprocess.run", side_effect=OSError):
            self.assertTrue(d.running())
