# SPDX-License-Identifier: GPL-3.0-only
"""Build a self-contained Windows ZIP with its source and license notices."""

from importlib.metadata import distribution
from pathlib import Path
import hashlib
import os
import subprocess
import sys
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
NAME = "SF6ModDoctor"
EXE = DIST / (NAME + ".exe")
ZIP = DIST / (NAME + "-v1.2.0-windows-x64.zip")


def build():
    if sys.platform != "win32" or sys.maxsize <= 2**32:
        raise SystemExit("Build this package with 64-bit Python for Windows.")
    subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"], check=True)
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--onefile",
            "--windowed",
            "--noupx",
            "--name",
            NAME,
            "--specpath",
            "build",
            "--distpath",
            "dist",
            "--workpath",
            "build/work",
            "--hidden-import",
            "zstandard.backend_c",
            "--add-data",
            str(ROOT / "data" / "sf6.json") + ":data",
            "--add-data",
            str(ROOT / "data" / "compatibility.json") + ":data",
            str(ROOT / "app.py"),
        ],
        check=True,
    )


def package():
    # Ship the exact program sources. Never glob the user's settings, reports or registrations.
    files = [
        "app.py",
        "build.py",
        "compatibility.py",
        "doctor.py",
        "engine.py",
        "finals.py",
        "paths.py",
        "sf6_morph_validate.py",
        "validate_sf6_release.py",
        "make_rule.py",
        "smoke.py",
        "requirements.txt",
        "requirements-build.txt",
        "data/sf6.json",
        "data/compatibility.json",
        "tests/test_public.py",
        "tests/test_validate_sf6_release.py",
        "tests/test_rules.py",
        "README.md",
        "CONTRIBUTING.md",
        "LICENSE",
        "licenses/Tcl.txt",
        "licenses/Zstandard.txt",
    ]
    with ZipFile(ZIP, "w", compression=ZIP_DEFLATED, compresslevel=6) as z:
        z.write(EXE, EXE.name)
        z.write("README.md")
        z.write("LICENSE")
        for name in files:
            z.write(name, "source/" + name)
        prefix = Path(sys.base_prefix)
        z.write(prefix / "LICENSE.txt", "licenses/Python.txt")
        z.write(next((prefix / "tcl").glob("tk*/license.terms")), "licenses/Tk.txt")
        for name in ("Tcl.txt", "Zstandard.txt"):
            z.write("licenses/" + name)
        for name in ("mmh3", "zstandard", "pyinstaller"):
            dist = distribution(name)
            license_file = next(
                p
                for p in dist.files
                if p.name.lower() in ("license", "copying.txt") and ".dist-info" in str(p)
            )
            z.write(dist.locate_file(license_file), "licenses/" + name + "-distribution.txt")
    with ZipFile(ZIP) as z:
        if z.testzip() or z.read(EXE.name) != EXE.read_bytes():
            raise RuntimeError("ZIP verification failed")
    checksum = hashlib.sha256(ZIP.read_bytes()).hexdigest()
    ZIP.with_suffix(".zip.sha256").write_text(f"{checksum}  {ZIP.name}\n", encoding="ascii")
    print(ZIP.name, checksum)


if __name__ == "__main__":
    os.chdir(ROOT)
    build()
    subprocess.run([sys.executable, "smoke.py", str(EXE)], check=True)
    package()
