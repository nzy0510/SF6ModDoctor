# SPDX-License-Identifier: GPL-3.0-only
"""SF6 Mod Doctor: signed-field-only repair for the local project library."""

import copy
import validate_sf6_release as gate
import os
import shutil
import subprocess
import tempfile
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path
import json
import re

from engine import Game, digest, file_hash, key, norm, resources, shapes, validator
from finals import RELEASE_DIR, library, package_id
from engine import member_fingerprint
from compatibility import check_other, check_edits
from paths import GAME as GAME, MANAGER as MANAGER

REVIEW = "需复核"
SKIP = "范围外"
GOOD = "无需修改"
NEED = "可修复"
FIXED = "已替换"
COPY = "已另存"
FAIL = "检查失败"


def running():
    try:
        tasklist = Path(os.environ["SystemRoot"]) / "System32" / "tasklist.exe"
        result = subprocess.run(
            [str(tasklist), "/FO", "CSV", "/NH"],
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=15,
            check=True,
        )
        output = result.stdout.lower()
        if b'","' not in output:
            return ["unknown"]
        return [
            name
            for name in (
                "StreetFighter6.exe",
                "Modmanager.exe",
                "FluffyModManager.exe",
                "Fluffy Mod Manager.exe",
            )
            if b'"' + name.lower().encode() + b'"' in output
        ]
    except (KeyError, OSError, subprocess.SubprocessError, AttributeError):
        return ["unknown"]


def ini_bytes(raw, build):
    nl = b"\r\n" if b"\r\n" in raw else b"\n"
    if not re.search(rb"(?im)^author\s*=", raw):
        raw = raw.rstrip(b"\r\n") + nl + b"author=nzy333" + nl
    elif not re.search(rb"(?im)^author\s*=\s*nzy333[ \t]*\r?$", raw):
        raise ValueError("包内作者信息已变化，保留原署名和原包")
    if build != "unknown":
        raw = re.sub(
            rb"(?im)^(version\s*=\s*)([^\r\n]*)",
            lambda m: m[1] + re.sub(rb"-b\d+$", b"", m[2]) + b"-b" + build.encode(),
            raw,
            count=1,
        )
    return raw


def validate(path, game, entries, report, independent=False):
    # For a fixed ZIP the final separate files and ZIP members must both pass.
    checks = gate.check_release(path, validator)
    report["archive_gate"] = checks
    if not checks["passed"] or checks["mesh_count"] != sum(".mesh." in x for x in entries):
        raise ValueError("ZIP、网格布局或材质表检查失败，见本次报告")
    report["paired"] = []
    with zipfile.ZipFile(path) as z, tempfile.TemporaryDirectory() as tmp:
        for member, original in entries.items():
            if ".mesh." not in member:
                continue
            stem = member.split(".mesh.")[0]
            linked = [y for y in entries if re.fullmatch(re.escape(stem) + r"(?:_v\d\d)?\.mdf2\.31", y)]
            if not linked:
                linked = [
                    stem + s for s in [".mdf2.31", "_v00.mdf2.31"] if key(stem + s) in game.entries
                ]
            if not linked:
                raise ValueError(f"{Path(member).name} 无配套 MDF")

            def read(p):
                return z.read(entries[p]) if p in entries else game.read(p)

            raw = z.read(original)
            item = gate.check_mesh(raw, member, validator, linked, read)
            report["paired"].append(item)
            if not item["passed"] or len(item["material_checks"]) != len(linked):
                raise ValueError(f"{Path(member).name} 材质配对未通过")
            if independent:
                d = Path(tmp) / str(len(report["paired"]))
                d.mkdir()
                mesh = d / "part.mesh.230110883"
                mesh.write_bytes(raw)
                for k in linked:
                    (d / ("part" + k[len(stem) :])).write_bytes(read(k))
                solo = gate.check_release(mesh, validator)
                item["independent"] = solo
                if (
                    not solo["passed"]
                    or solo["sha256"] != item["sha256"]
                    or solo["material_pair_count"] != len(linked)
                ):
                    raise ValueError("独立 MESH 回读未通过")


def rewrite(src, dst, changes, game, report):
    hashes = {}
    with zipfile.ZipFile(src) as z, zipfile.ZipFile(dst, "x") as out:
        ini = [x for x in z.namelist() if norm(x).split("/")[-1] == "modinfo.ini"]
        if len(ini) != 1:
            raise ValueError("多包或缺少 modinfo.ini，需要单独处理")
        if not report.get("preserve_metadata"):
            changes[ini[0]] = ini_bytes(z.read(ini[0]), game.build)
        out.comment = z.comment
        for item in z.infolist():
            name = item.filename
            data = changes[name] if name in changes else z.read(item)
            hashes[name] = digest(data)
            out.writestr(
                copy.copy(item),
                data,
                compresslevel=2 if item.compress_type == zipfile.ZIP_DEFLATED else None,
            )
    with zipfile.ZipFile(dst) as z:
        entries = resources(z)
        if list(hashes) != z.namelist() or any(digest(z.read(n)) != want for n, want in hashes.items()):
            raise ValueError("新 ZIP 成员或内容与预期不符")
        profile, rs = shapes(z, entries)
        if profile != report["profile"] or any(game.patch(k, *pair)[1] for k, pair in rs.items()):
            raise ValueError("修复后仍存在签名差异")
    report["members_verified"] = len(hashes)
    validate(dst, game, entries, report, True)
    report["after"] = report["archive_gate"]["sha256"]


def commit(src, result, session, record):
    backup = session / "原包备份" / src.name
    backup.parent.mkdir(exist_ok=True)
    if backup.exists() or backup.is_symlink():
        raise ValueError("备份目标已存在，未写入")
    shutil.copy2(src, backup)
    if file_hash(backup) != record["before"] or file_hash(src) != record["before"]:
        raise ValueError("扫描后原包发生变化，已停止替换")
    record["backup"] = str(backup)
    # Single-file replacement on the same volume. Other drives use a verified local copy.
    with tempfile.TemporaryDirectory(prefix=".sf6-repair-", dir=src.parent) as work:
        staged = Path(work) / "new.tmp"
        shutil.copyfile(result, staged)
        if file_hash(staged) != record["after"] or file_hash(src) != record["before"]:
            raise ValueError("写入前复核失败，未替换")
        os.replace(staged, src)
        try:
            if file_hash(src) != record["after"]:
                raise OSError("替换后哈希不一致")
        except OSError as exc:
            shutil.copyfile(backup, staged)
            if file_hash(staged) != record["before"]:
                raise OSError("备份复核失败，请手动检查原包备份") from exc
            os.replace(staged, src)
            if file_hash(src) != record["before"]:
                raise OSError("无法确认回退结果，请检查原包备份") from exc
            raise ValueError("写入后复核失败，已恢复原包") from exc


def inspect(path, game, session, mode, record, busy, *, include_others=False):
    target = game.db["targets"].get(package_id(path.name))
    other = target is None
    if other and not include_others:
        return SKIP, "不在定版清单内"
    target = target or {}
    personal = target.get("personal", False)
    record["source"] = "other" if other else "personal" if personal else "release"
    record["preserve_metadata"] = other or personal
    if other and mode == "repair":
        mode = "copy"
    game = game.for_release(target)
    with zipfile.ZipFile(path) as z:
        entries = resources(z)
        if not entries:
            return REVIEW, "同名文件无 SF6 游戏资源"
        info = [obj for obj in z.infolist() if norm(obj.filename).split("/")[-1] == "modinfo.ini"]
        if len(info) != 1 or info[0].file_size > 65536:
            return REVIEW, "需要单个 MOD 和一份 modinfo.ini"
        profile, rs = shapes(z, entries)
        record["profile"] = profile
        if other:
            check_other(game, entries, rs)
            if not rs:
                return SKIP, "没有支持的 SCN、PFB 或 USER 资源"
        elif profile != target["profile"]:
            return REVIEW, "同名文件与定版资源不同，未修改"
        if personal and member_fingerprint(z, entries, rs) != target["members"]:
            return REVIEW, "登记后包内其他内容有变，请确认版本"
        record["before"] = file_hash(path)
        record["installed_overlap"] = len(set(entries) & game.active)
        missing = [p for p in entries if p in game.expected and key(p) not in game.entries]
        if missing:
            record["missing"] = missing
            return REVIEW, f"{len(missing)} 个原版路径未找到，可能已改名或更换格式"
        if not game.ready:
            return REVIEW, "游戏归档状态待确认，未写入"
        changes = {}
        record["changes"] = {}
        for member, (raw, fields) in rs.items():
            fixed, edits = game.patch(member, raw, fields)
            if edits:
                if other:
                    check_edits(game, member, edits)
                changes[entries[member]] = fixed
                record["changes"][member] = dict(before=digest(raw), after=digest(fixed), edits=edits)
        if not other and not personal and changes:
            ini_bytes(z.read(info[0]), game.build)
        if other or record["before"] != target["sha256"]:
            validate(path, game, entries, record)
        else:
            record["baseline_verified"] = True
            # Unchanged meshes may rely on a game-provided material changed by the update.
            for x, n in entries.items():
                if ".mesh." not in x:
                    continue
                stem = x.split(".mesh.")[0]
                if any(re.fullmatch(re.escape(stem) + r"(?:_v\d\d)?\.mdf2\.31", p) for p in entries):
                    continue
                linked = [
                    stem + s for s in [".mdf2.31", "_v00.mdf2.31"] if key(stem + s) in game.entries
                ]
                pair = gate.check_mesh(z.read(n), x, validator, linked, game.read)
                if not linked or not pair["passed"] or not pair["material_checks"]:
                    return REVIEW, "本次原版材质与模型不匹配"
        if not changes:
            return GOOD, f"{len(rs)} 份结构化资源签名一致" if rs else "未发现受支持类型的冲突"
        detail = (
            f"{len(changes)} 个资源，{sum(len(r['edits']) for r in record['changes'].values())} 处签名"
        )
        if mode == "check":
            return NEED, detail
    out = session / "修复包" / path.name
    out.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=session) as temp:
        candidate = Path(temp) / path.name
        rewrite(path, candidate, changes, game, record)
        if file_hash(path) != record["before"] or not game.unchanged():
            raise ValueError("扫描期间游戏或压缩包已发生变化，请重试")
        if out.exists():
            raise ValueError("修复副本已存在，停止写入")
        candidate.rename(out)
    record["output"] = str(out)
    record["archive_gate"]["file"] = str(out.resolve())
    if mode == "copy":
        return COPY, detail
    if not game.allow_replace or path.parent.resolve() != (game.manager / "Mods").resolve():
        return COPY, "目录、归档索引或安装状态未确认，已保留原包"
    if busy or running():
        return COPY, "游戏或 Fluffy 正在运行，或进程状态未知，已保留原包。"
    if not game.unchanged():
        return COPY, "游戏或索引发生变化，保留原包"
    commit(path, out, session, record)
    return FIXED, detail + ("，需在 Fluffy 重新启用" if record["installed_overlap"] else "")


def run(
    mods,
    game_root,
    manager,
    home,
    mode="check",
    notify=lambda *args: None,
    release_dir=RELEASE_DIR,
    *,
    include_others=False,
):
    if mode not in ("check", "copy", "repair"):
        raise ValueError("未知操作")
    if not mods.is_dir():
        raise ValueError(f"找不到 MOD 文件夹 {mods}")
    if home.resolve().is_relative_to(mods.resolve()) or home.resolve().is_relative_to(
        (manager / "Mods").resolve()
    ):
        raise ValueError("备份和报告不能放进 Mods 文件夹")
    session = home / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    session.mkdir(exist_ok=False, parents=True)
    db = library(release_dir)
    notify("正在核对游戏归档与加载器", 0, 1, None)
    game = Game(game_root, manager, db)
    if mode == "repair" and mods.resolve() != (manager / "Mods").resolve():
        mode = "copy"
    busy = running() if mode == "repair" else []
    report = dict(
        build=game.build,
        mode=mode,
        mods=str(mods),
        directory=str(session),
        active_files=len(game.active),
        registered=len(db["targets"]),
        manager_index_ok=game.index_ok,
        warnings=game.warnings,
        include_others=include_others,
        checks_at_baseline=db["checks_at_baseline"],
        packages=[],
    )
    # Never open an unregistered archive unless the user explicitly opts in.
    paths = []
    found = set()
    for p in sorted(mods.iterdir(), key=lambda p: p.name.casefold()):
        if p.suffix.lower() != ".zip":
            continue
        try:
            uid = package_id(p.name)
        except ValueError:
            continue
        if uid in db["targets"]:
            found.add(uid)
        elif not include_others:
            continue
        paths.append(p)
    report["not_present"] = [
        target.get("name", uid) for uid, target in db["targets"].items() if uid not in found
    ]
    report["matched"] = len(found)
    if not paths:
        game.warnings.append("未匹配到 ZIP。检查目录和文件名，或勾选“同时检查未登记的 ZIP”。")
    for i, p in enumerate(paths):
        notify(p.name, i, len(paths), None)
        row = dict(name=p.name)
        try:
            if p.is_symlink() or not p.resolve().is_relative_to(mods.resolve()) or not p.is_file():
                status, detail = SKIP, "跳过链接或非文件"
            else:
                status, detail = inspect(
                    p, game, session, mode, row, busy, include_others=include_others
                )
        except PermissionError:
            status, detail = FAIL, "文件访问被拒，请检查 ZIP 和输出目录权限及占用状态"
        except ValueError as exc:
            status, detail = REVIEW, str(exc)
        except Exception as exc:
            status, detail = FAIL, str(exc)
        row.update(status=status, detail=detail)
        report["packages"].append(row)
        notify(p.name, i + 1, len(paths), row)
    summary = Counter(row["status"] for row in report["packages"])
    report["counts"] = dict(summary)
    report["processed"] = len(paths) - summary[SKIP]
    gate_path = Path(__file__).resolve().parent
    report["tool_version"] = "1.2.0"
    report["catalog_sha256"] = file_hash(gate_path / "data" / "sf6.json")
    report["compatibility_sha256"] = file_hash(gate_path / "data" / "compatibility.json")
    (session / "校验记录.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8"
    )
    lines = [
        f"街霸 6    Build {game.build}",
        str(mods),
        "  ".join(f"{k} {v}" for k, v in summary.items()),
        *game.warnings,
        "",
        "原版路径和类型检查不能替代游戏内选人及动作测试。",
        "",
    ]
    for r in report["packages"]:
        lines.append(f"【{r['status']}】 {r['name']}    {r['detail']}")
        for f in r.get("changes", {}):
            lines.append("    " + f)
    if report["not_present"]:
        lines.extend(
            ["", f"当前目录匹配 {len(found)} 个已登记包。未找到的内置包在 JSON 中按文件名指纹列出。"]
        )
    (session / "检测报告.txt").write_text("\n".join(lines), encoding="utf-8-sig")
    return report
