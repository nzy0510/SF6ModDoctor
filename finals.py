# SPDX-License-Identifier: GPL-3.0-only
"""Explicit acceptance is the only event that can extend the built-in release list."""

import json
import hashlib
import os
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile

from engine import DATA, RSZ, Game, file_hash, key, load_json, norm, resources, rsz, shapes

RELEASE_DIR = (
    Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
)
INDEX = "定版登记.json"
LIST = "定版清单.txt"


def filename(name):
    if (
        not name.lower().endswith(".zip")
        or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
        or Path(name).is_reserved()
    ):
        raise ValueError("定版名称必须是单个 ZIP 文件名")
    return name.lower()


def package_id(name):
    # Keep local filenames out of the distributed catalog. Names still match exactly.
    return hashlib.sha256(filename(name).encode("utf-8")).hexdigest()


def read_index(folder):
    path = folder / INDEX
    if not path.exists():
        return {"version": 1, "added": {}, "retired": []}
    index = load_json(path)
    if index["version"] != 1:
        raise ValueError("定版登记格式不支持")
    return index


def library(folder=RELEASE_DIR, index=None):
    if index is None:
        index = read_index(folder)
    db = load_json(DATA / "sf6.json")
    paths = set(db["paths"])
    for name in index["retired"]:
        db["targets"].pop(package_id(name), None)
    for name, target in index["added"].items():
        if name != filename(target["name"]) or not all(
            re.fullmatch("[0-9a-f]{64}", target[k]) for k in ("sha256", "profile")
        ):
            raise ValueError("定版登记文件损坏，请恢复上一份登记备份")
        paths.update(target["native"]["paths"])
        db["targets"][package_id(name)] = target
    db["paths"] = sorted(paths)
    return db


def listing(db):
    names = sorted((r["name"] for r in db["targets"].values() if "name" in r), key=str.casefold)
    intro = f"街霸 6  |  已登记 {len(db['targets'])} 款，其中本机登记 {len(names)} 款。\n\n以下仅列出本机登记项。内置清单按文件名指纹识别。\n\n"
    return intro + "".join(f"{i:02}   {n}\n" for i, n in enumerate(names, 1))


def atomic(path, text):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(text)
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def reference_game(game_root, manager, db, entries, structured, bindings):
    paths = set(entries)
    for name in entries:
        if name.endswith(".mesh.230110883"):
            paths.update(name.split(".mesh.")[0] + s for s in (".mdf2.31", "_v00.mdf2.31"))
        if re.search(r"\.(scn|pfb|user)\.\d+$", name) and not name.endswith(RSZ):
            raise ValueError("未支持的结构化资源版本 " + name)
    aliases = {k: v for k, v in db["aliases"].items() if k in structured}
    for spec in bindings:
        source, _, native = norm(spec).partition("=")
        if (
            source not in structured
            or not native.startswith("natives/")
            or not any(source.endswith(ext) and native.endswith(ext) for ext in RSZ)
        ):
            raise ValueError("资源映射应为 包内资源路径=原版资源路径")
        aliases[source] = native
    paths.update(aliases.values())
    game = Game(game_root, manager, {**db, "paths": set(db["paths"]) | paths})
    if not game.ready:
        raise ValueError("归档状态待核实，请先完成游戏更新和归档检查")
    official = {p for p in paths if key(p) in game.entries}
    if set(aliases.values()) - official:
        raise ValueError("未找到指定的原版资源")
    # Retain only current native layouts that actually witness the new package's types.
    required = {t for _, fields in structured.values() for _, t, _ in fields}
    direct = {aliases.get(p, p) for p in structured} & official
    refs = {}
    for p in sorted(direct) + sorted(set(db["references"]) - direct):
        if p not in direct and not required:
            break
        if key(p) not in game.entries:
            continue
        layout, fields = rsz(game.read(p))
        ids = {t for _, t, _ in fields}
        if p in direct or required & ids:
            refs[p] = dict(layout=layout, types=sorted(ids))
            required.difference_update(ids)
    if required:
        raise ValueError("新类型缺少原版参照，请用 --reference 指定真实供体")
    return game, dict(paths=sorted(official | refs.keys()), aliases=aliases, references=refs)


def register(
    path, expected, game_root, manager, folder=RELEASE_DIR, replaces=None, bindings=(), *, personal=False
):
    from doctor import GOOD, inspect, validate

    name = filename(path.name)
    if (
        not re.fullmatch(r"[0-9a-fA-F]{64}", expected)
        or path.is_symlink()
        or file_hash(path) != expected.lower()
    ):
        raise ValueError("定版 ZIP 与指定 SHA-256 不一致")
    expected = expected.lower()
    index = read_index(folder)
    previous = json.dumps(index, ensure_ascii=False, indent=2)
    saved_files = {p: p.read_bytes() if p.exists() else None for p in (folder / INDEX, folder / LIST)}
    db = library(folder, index)
    targets = db["targets"]
    old = filename(replaces) if replaces else name
    old_id, name_id = package_id(old), package_id(name)
    if personal and (replaces or (name_id in targets and not targets[name_id].get("personal"))):
        raise ValueError("请保留原有定版登记，另选自己的 ZIP 文件名")
    if replaces and old != name and (old_id not in targets or name_id in targets):
        raise ValueError("请核对被取代的旧包名称及新名称是否已被使用")
    installed = manager / "Mods" / path.name
    if installed.is_file() and not installed.samefile(path) and file_hash(installed) != expected:
        raise ValueError("Fluffy 同名 ZIP 与定版包不一致，请先确认分发版本")
    with ZipFile(path) as z:
        entries = resources(z)
        metadata = [i for i in z.infolist() if norm(i.filename).split("/")[-1] == "modinfo.ini"]
        if not entries or len(metadata) != 1 or metadata[0].file_size > 65536:
            raise ValueError("请选择只含一款 MOD 和一份 modinfo.ini 的正式包")
        raw_ini = z.read(metadata[0])
        if not personal and not re.search(
            rb"(?m)^author=nzy333[ \t]*\r?$", raw_ini.removeprefix(b"\xef\xbb\xbf")
        ):
            raise ValueError("新定版包应包含 author=nzy333")
        profile, structured = shapes(z, entries)
        if personal and not structured:
            raise ValueError("未发现支持的 SCN、PFB 或 USER 资源，无需建立签名基线")
        if personal:
            from engine import member_fingerprint

            members = member_fingerprint(z, entries, structured)
    duplicate = (
        next(
            (
                t.get("name", "内置包")
                for k, t in targets.items()
                if k != old_id and t["profile"] == profile
            ),
            None,
        )
        if not personal
        else None
    )
    if duplicate:
        raise ValueError("相同资源已登记为 " + duplicate + "，改名定版请指定 --replaces")
    game, native = reference_game(game_root, manager, db, entries, structured, bindings)
    target = dict(name=path.name, sha256=expected, profile=profile, build=game.build, native=native)
    if personal:
        # A personal baseline must be traceable to an actual official resource.
        if any(native["aliases"].get(n, n) not in native["references"] for n in structured):
            raise ValueError("存在独立路径，请用 --reference 指定真实原版参照后再登记")
        target.update(personal=True, members=members)
    receipt = dict(
        name=path.name,
        sha256=expected,
        build=game.build,
        replaces=replaces,
        previous=targets.get(old_id, {}).get("sha256"),
    )
    validate(path, game, entries, receipt, True)
    if receipt["archive_gate"]["sha256"] != expected:
        raise ValueError("校验时 ZIP 已变化")
    if old != name:
        index["added"].pop(old, None)
        if old not in index["retired"]:
            index["retired"].append(old)
    if name in index["retired"]:
        index["retired"].remove(name)
    if targets.get(name_id, {}).get("sha256") != expected or (
        personal and targets.get(name_id) != target
    ):
        index["added"][name] = target
    final = library(folder, index)
    game.db = final
    status, reason = inspect(path, game, folder, "check", {}, [])
    if status != GOOD or not game.unchanged() or file_hash(path) != expected:
        raise ValueError("定版回读未通过 " + reason)
    record = folder / "登记记录" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    record.mkdir(parents=True)
    before = previous.encode("utf8")
    current = json.dumps(index, ensure_ascii=False, indent=2).encode("utf8")
    receipt.update(count=len(final["targets"]), status=status, changed=before != current)
    (record / "登记前.json").write_bytes(before)
    if read_index(folder) != json.loads(previous):
        raise ValueError("登记表已变化，请重试")
    if before != current:
        atomic(folder / INDEX, current)
    try:
        saved = library(folder)
        if saved["targets"] != final["targets"]:
            raise ValueError("登记落盘复查失败")
        atomic(folder / LIST, listing(saved).encode("utf-8-sig"))
        (record / "登记结果.json").write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf8"
        )
    except Exception:
        for p, original in saved_files.items():
            if original is None:
                p.unlink(missing_ok=True)
            elif not p.exists() or p.read_bytes() != original:
                atomic(p, original)
        raise
    return receipt
