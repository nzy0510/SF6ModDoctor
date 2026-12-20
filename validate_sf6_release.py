# SPDX-License-Identifier: GPL-3.0-only
"""Check SF6 MESH layout and paired MDF material slots in final files or candidate ZIPs."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
import zipfile


import sf6_morph_validate as builtin_validator


def mesh_materials(data):
    """Read the declared SF6 slots, including those unused by any visible part."""

    def ptr(at):
        (offset,) = struct.unpack_from("<Q", data, at)
        if not 0 < offset < len(data):
            raise ValueError(f"invalid MESH offset at {at}")
        return offset

    header, remap, names = ptr(32), ptr(112), ptr(144)
    (name_count,) = struct.unpack_from("<H", data, 20)
    lod_count, count = struct.unpack_from("<BB", data, header)
    if not count or not lod_count:
        raise ValueError("empty MESH slot or LOD table")
    slots = []
    for index in struct.unpack_from(f"<{count}H", data, remap):
        if index >= name_count:
            raise ValueError(f"MESH material name index {index} >= {name_count}")
        start = ptr(names + 8 * index)
        slots.append(data[start : data.index(b"\0", start)].decode("utf-8"))

    lods = ptr(header + 56)
    for li in range(lod_count):
        lod = ptr(lods + 8 * li)
        groups = ptr(lod + 8)
        for gi in range(data[lod]):
            group = ptr(groups + 8 * gi)
            # SF6 MeshGroup has a 16-byte header and 24 bytes per subdivision.
            for si in range(data[group + 1]):
                index = data[group + 16 + 24 * si]
                if index >= count:
                    raise ValueError(f"LOD {li} group {gi} part {si}: material index {index} >= {count}")
    return slots


def mdf_materials(data, hash_name):
    if data[:4] != b"MDF\0":
        raise ValueError("invalid MDF header")
    (count,) = struct.unpack_from("<H", data, 6)
    if not count or 16 + 100 * count > len(data):
        raise ValueError("empty or truncated MDF2.31 table")
    slots = []
    for i in range(count):
        start, stored = struct.unpack_from("<QI", data, 16 + 100 * i)
        if not 16 + 100 * count <= start < len(data):
            raise ValueError(f"invalid MDF name offset in slot {i}")
        end = start
        while end + 2 <= len(data) and data[end : end + 2] != b"\0\0":
            end += 2
        if end + 2 > len(data):
            raise ValueError(f"unterminated MDF name in slot {i}")
        name = data[start:end].decode("utf-16-le")
        if hash_name(name) != stored:
            raise ValueError(f"MDF slot {i}: incorrect name hash for {name!r}")
        slots.append(name)
    return slots


def check_mesh(data, name, validator, entries, read):
    result = validator.validate_sf6_mesh(data, str(name))
    pairs = result["material_checks"] = []
    if not result["passed"]:
        return result
    stem = str(name).replace("\\", "/").lower().rsplit(".mesh.", 1)[0]
    pattern = re.compile(re.escape(stem) + r"(?:_v\d{2})?\.mdf2\.\d+")
    for entry in entries:
        if not pattern.fullmatch(str(entry).replace("\\", "/").lower()):
            continue
        raw = read(entry)
        pair = dict(mdf=str(entry), mdf_sha256=hashlib.sha256(raw).hexdigest(), passed=False)
        pairs.append(pair)
        try:
            if not str(entry).lower().endswith(".mdf2.31"):
                raise ValueError("unsupported MDF version")
            mesh = mesh_materials(data)
            mdf = mdf_materials(raw, validator.hashUTF16)
            pair.update(
                mesh_count=len(mesh),
                mdf_count=len(mdf),
                missing_from_mesh=sorted(set(mdf) - set(mesh)),
                missing_from_mdf=sorted(set(mesh) - set(mdf)),
            )
            for kind, slots in [("MESH", mesh), ("MDF", mdf)]:
                duplicates = [n for n, count in Counter(slots).items() if count > 1]
                if duplicates or not all(slots):
                    raise ValueError(f"{kind} has empty or duplicate material names: {duplicates}")
            # Native SF6 pairs can store identical names in different orders.
            if pair["missing_from_mesh"] or pair["missing_from_mdf"]:
                raise ValueError(
                    f"MESH/MDF slots {len(mesh)}/{len(mdf)}, "
                    f"missing from MESH {pair['missing_from_mesh']}, "
                    f"missing from MDF {pair['missing_from_mdf']}"
                )
            pair["passed"] = True
        except (ValueError, IndexError, struct.error) as exc:
            result["errors"].append(dict(kind="material_binding", mdf=str(entry), detail=str(exc)))
            result["passed"] = False
    return result


def check_release(path, validator):
    path = Path(path)
    with path.open("rb") as stream:
        sha = hashlib.file_digest(stream, "sha256").hexdigest()
    checks, errors = [], []
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            bad = archive.testzip()
            if bad:
                errors.append("ZIP CRC failure: " + bad)
            names = archive.namelist()
            if len(names) != len(set(n.replace("\\", "/").lower() for n in names)):
                errors.append("duplicate ZIP member paths")
            for name in names:
                if ".mesh." in name.lower():
                    if not name.lower().endswith(".mesh.230110883"):
                        errors.append("unsupported MESH version: " + name)
                    else:
                        checks.append(
                            check_mesh(archive.read(name), name, validator, names, archive.read)
                        )
    else:
        checks.append(
            check_mesh(path.read_bytes(), path, validator, path.parent.iterdir(), Path.read_bytes)
        )
    return dict(
        file=str(path.resolve()),
        sha256=sha,
        passed=not errors and all(c["passed"] for c in checks),
        errors=errors,
        mesh_checks=checks,
        mesh_count=len(checks),
        material_pair_count=sum(len(c["material_checks"]) for c in checks),
        unpaired_meshes=[c["file"] for c in checks if c["passed"] and not c["material_checks"]],
        mesh_scope="checked"
        if checks
        else "no MESH in this package; verify unchanged baseline separately",
        game_acceptance="not performed",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    validator, source = builtin_validator, Path(builtin_validator.__file__)
    results = []
    for path in args.paths:
        try:
            result = check_release(path, validator)
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            result = dict(file=str(path), passed=False, errors=[str(exc)], mesh_checks=[])
        results.append(result)
        issues = len(result["errors"]) + sum(len(c["errors"]) for c in result["mesh_checks"])
        print(
            ("PASS" if result["passed"] else "FAIL"),
            path.name,
            "issues=" + str(issues),
            "material_pairs=" + str(result.get("material_pair_count", 0)),
        )
        for name in result.get("unpaired_meshes", []):
            print("  MDF NOT CHECKED (no matching file):", name)
        for check in result["mesh_checks"]:
            for error in check["errors"]:
                if error["kind"] == "material_binding":
                    print(" ", check["file"], error["mdf"], error["detail"])
    report = dict(
        validator=str(source),
        validator_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        release_checker_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        results=results,
        passed=all(r["passed"] for r in results),
    )
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
