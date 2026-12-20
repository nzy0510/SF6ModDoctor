# SPDX-License-Identifier: GPL-3.0-only
"""Portable path discovery. No directories are created while guessing locations."""

import json
import os
from pathlib import Path
import re
import sys

HERE = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
SETTINGS = HERE / "settings.json"
GAME_NAME = "Street Fighter 6"


def read_settings(path=SETTINGS):
    try:
        config = json.loads(path.read_text("utf-8-sig"))
        return {
            k: Path(v)
            for k, v in config.items()
            if k in ("game", "manager") and isinstance(v, str) and Path(v).is_absolute()
        }
    except (OSError, ValueError, AttributeError):
        return {}


def save_settings(game, manager, path=SETTINGS):
    from finals import atomic

    config = {"game": str(game.resolve()), "manager": str(manager.resolve())}
    atomic(path, json.dumps(config, ensure_ascii=False, indent=2).encode("utf-8"))


def manager_folder(path):
    """Accept the Fluffy root, Games/SF6 or its Mods directory."""
    path = Path(path)
    if path.name.casefold() == "mods" and path.parent.name.casefold() == "sf6":
        return path.parent
    sf6 = path / "Games" / "SF6"
    return sf6 if (sf6 / "Mods").is_dir() else path


def steam_roots():
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                yield Path(winreg.QueryValueEx(key, "SteamPath")[0])
        except OSError:
            pass
    if os.getenv("ProgramFiles(x86)"):
        yield Path(os.environ["ProgramFiles(x86)"]) / "Steam"


def libraries(steam):
    yield steam
    try:
        vdf = (steam / "steamapps" / "libraryfolders.vdf").read_text("utf-8-sig")
    except (OSError, UnicodeError):
        return
    for path in re.findall(r'"path"\s+"([^"]+)"', vdf, re.I):
        yield Path(path.replace("\\\\", "\\"))


def drives():
    if sys.platform == "win32":
        import ctypes

        mask = ctypes.windll.kernel32.GetLogicalDrives()
        for i in range(26):
            if mask & (1 << i):
                drive = chr(65 + i) + ":\\"
                if ctypes.windll.kernel32.GetDriveTypeW(drive) == 3:
                    yield Path(drive)


def discover():
    config = read_settings()
    fixed = list(drives())
    if "game" not in config:
        roots = [lib for steam in steam_roots() for lib in libraries(steam)]
        roots.extend(d / "SteamLibrary" for d in fixed)
        for root in dict.fromkeys(roots):
            game = root / "steamapps" / "common" / GAME_NAME
            if (game / "StreetFighter6.exe").is_file():
                config["game"] = game
                break
    if "manager" not in config:
        roots = [HERE, HERE.parent] + [
            d / name for d in fixed for name in ("mod manager", "Fluffy Mod Manager", "FluffyModManager")
        ]
        for root in roots:
            candidate = root / "Games" / "SF6"
            if (candidate / "Mods").is_dir():
                config["manager"] = candidate
                break
    return config.get("game", HERE / GAME_NAME), config.get("manager", HERE / "Games" / "SF6")


GAME, MANAGER = discover()
