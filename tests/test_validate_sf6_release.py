# SPDX-License-Identifier: GPL-3.0-only
"""Regression tests for SF6 MESH/MDF slot matching, without copying game assets."""

from pathlib import Path
import struct
import tempfile
import unittest
import zipfile

import validate_sf6_release as gate


def mesh():
    # Minimal SF6 header, two material slots in reversed name-table order.
    # Both LODs use only slot 0. Slot 1 must still participate in matching.
    data = bytearray(768)

    def put(fmt, pos, *values):
        struct.pack_into("<" + fmt, data, pos, *values)

    put("3I", 0, 0x4853454D, 230403828, len(data))
    put("H", 20, 2)
    put("Q", 32, 160)
    put("Q", 72, 480)
    put("Q", 112, 400)
    put("Q", 144, 416)
    put("2B", 160, 2, 2)
    put("3Q", 216, 224, 240, 320)
    for lod in (240, 320):
        put("B", lod, 1)
        put("2Q", lod + 8, lod + 16, lod + 32)
        put("B", lod + 33, 1)
    put("2H", 400, 1, 0)
    put("2Q", 416, 440, 448)
    put("5s", 440, b"Skin")
    put("5s", 448, b"Boot")
    put("2Q", 480, 544, 576)
    put("I", 508, 60)
    put("H", 514, 2)
    put("HHIHHI", 544, 0, 12, 0, 1, 8, 36)
    return data


class MaterialGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.validator = gate.builtin_validator

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.file = self.root / "body.mesh.230110883"
        self.file.write_bytes(mesh())
        self.mdf = self.root / "body_v00.mdf2.31"

    def material(self, *names):
        hashes = {"Skin": 0x6624FD04, "Boot": 0x8621364C, "Cuff": 0x83AE143B}
        data = bytearray(16 + 100 * len(names))
        struct.pack_into("<4sHH", data, 0, b"MDF\0", 1, len(names))
        for i, name in enumerate(names):
            struct.pack_into("<QI", data, 16 + i * 100, len(data), hashes[name])
            data.extend((name + "\0").encode("utf-16-le"))
        return data

    def check(self):
        return gate.check_release(self.file, self.validator)

    def test_extra_mdf_slot_rejected_even_when_all_used_names_exist(self):
        self.mdf.write_bytes(self.material("Skin", "Boot", "Cuff"))
        result = self.check()
        self.assertFalse(result["passed"])
        self.assertEqual(result["mesh_checks"][0]["material_checks"][0]["missing_from_mesh"], ["Cuff"])

    def test_different_order_and_unused_slot_are_valid(self):
        self.mdf.write_bytes(self.material("Skin", "Boot"))
        self.assertTrue(self.check()["passed"])

    def test_equal_counts_do_not_prove_matching_or_unique_names(self):
        for names in [("Boot", "Cuff"), ("Boot", "Boot"), ("Boot",)]:
            with self.subTest(names=names):
                self.mdf.write_bytes(self.material(*names))
                self.assertFalse(self.check()["passed"])

    def test_invalid_hash_or_truncated_record(self):
        data = self.material("Skin", "Boot")
        data[24] ^= 1
        for invalid in (data, data[:70]):
            self.mdf.write_bytes(invalid)
            self.assertFalse(self.check()["passed"])

    def test_remap_and_last_lod_use_real_indices(self):
        self.mdf.write_bytes(self.material("Skin", "Boot"))
        for pos, value in [(400, 0), (400, 2), (320 + 48, 2)]:
            data = mesh()
            data[pos] = value
            self.file.write_bytes(data)
            self.assertFalse(self.check()["passed"])

    def test_zip_checks_actual_same_directory_members(self):
        self.mdf.write_bytes(self.material("Skin", "Boot"))
        package = self.root / "candidate.zip"
        with zipfile.ZipFile(package, "w") as z:
            z.write(self.file, "one/body.mesh.230110883")
            z.write(self.mdf, "one/body_v00.mdf2.31")
            z.write(self.file, "two/body.mesh.230110883")
            z.writestr("TWO/BODY.MDF2.31", self.material("Skin", "Boot", "Cuff"))
        result = gate.check_release(package, self.validator)
        self.assertFalse(result["passed"])
        self.assertEqual([m["passed"] for m in result["mesh_checks"]], [True, False])

    def test_mesh_only_zip_does_not_borrow_loose_mdf(self):
        self.mdf.write_bytes(self.material("Cuff"))
        package = self.root / "mesh_only.zip"
        with zipfile.ZipFile(package, "w") as z:
            z.write(self.file, self.file.name)
        result = gate.check_release(package, self.validator)
        self.assertTrue(result["passed"])
        self.assertEqual(result["unpaired_meshes"], [self.file.name])


if __name__ == "__main__":
    unittest.main()
