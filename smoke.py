# SPDX-License-Identifier: GPL-3.0-only
"""Run the packaged program with a generated PAK, a new ZIP and an isolated catalog."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile

from engine import file_hash

sys.path.insert(0, str(Path(__file__).resolve().parent / "tests"))
from test_public import archives, package, META, SCENE, scene  # noqa: E402


def smoke(executable):
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        exe = home / executable.name
        shutil.copyfile(executable, exe)
        game = home / "steamapps" / "common" / "game"
        manager = home / "Fluffy" / "Games" / "SF6"
        mods = manager / "Mods"
        game.mkdir(parents=True)
        mods.mkdir(parents=True)
        (game / "StreetFighter6.exe").touch()
        (home / "steamapps" / "appmanifest_1364780.acf").write_text('"buildid" "777" "StateFlags" "4"')
        archives(game, manager)
        path = mods / "Demo coat.zip"
        package(path)
        before = file_hash(path)

        def run(*args):
            subprocess.run(
                [str(exe), "--game", str(game), "--manager", str(manager), *map(str, args)],
                check=True,
                timeout=120,
                cwd=home,
            )

        run("--add-zip", path)
        archives(game, manager, 20)
        run("--mode", "copy", "--reports", home / "scan")
        report = json.loads(next((home / "scan").glob("*/校验记录.json")).read_text("utf8"))
        if report["counts"] != {"已另存": 1} or before != file_hash(path):
            raise RuntimeError("Copy mode changed the source or failed to produce a copy")
        output = Path(report["packages"][0]["output"])
        with ZipFile(output) as z:
            if z.read("modinfo.ini") != META or z.read(SCENE) != scene(20):
                raise RuntimeError("Unexpected change to package contents")
        run("--mode", "check", "--mods", output.parent, "--reports", home / "recheck")
        result = json.loads(next((home / "recheck").glob("*/校验记录.json")).read_text("utf8"))
        if result["counts"] != {"无需修改": 1}:
            raise RuntimeError("Repaired package did not pass a fresh check")
        print("Packaged application passed registration, copy, metadata and recheck.")


if __name__ == "__main__":
    smoke(Path(sys.argv[1]).resolve())
