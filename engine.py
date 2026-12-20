# SPDX-License-Identifier: GPL-3.0-only
"""Read SF6 resources and the Fluffy list without opening either for writing."""

from collections import defaultdict
from copy import copy
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import re
import struct
import zlib

import zstandard
import sf6_morph_validate as validator

DATA = Path(__file__).resolve().parent / "data"
RSZ = (".scn.20", ".pfb.17", ".user.2")
MAX_RSZ = 16 * 1024 * 1024


def load_json(p):
    return json.loads(p.read_text("utf-8-sig"))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    with path.open("rb") as fp:
        return hashlib.file_digest(fp, "sha256").hexdigest()


def norm(path):
    return str(path).replace("\\", "/").lower()


@lru_cache(maxsize=30000)
def key(path):
    return validator.hashUTF16(path.lower()), validator.hashUTF16(path.upper())


def rsz(data):
    """Return the content fingerprint excluding only CRC words, plus each field location."""
    pos = data.find(b"RSZ\0")
    if pos < 0 or len(data) > MAX_RSZ or pos + 48 > len(data):
        raise ValueError("RSZ 文件头不完整")
    _, version, roots, count, _, _, rel, end, _ = struct.unpack_from("<6I3Q", data, pos)
    if version != 16 or not (
        0 < count <= 150000 and 48 + 4 * roots <= rel <= rel + 8 * count <= end <= len(data) - pos
    ):
        raise ValueError("未知 RSZ 结构或偏移超出文件范围")
    masked = bytearray(data)
    fields = []
    for i in range(pos + rel, pos + rel + 8 * count, 8):
        t, crc = struct.unpack_from("<II", data, i)
        if t:
            fields.append((i + 4, str(t), crc))
            masked[i + 4 : i + 8] = bytes(4)
        elif crc:
            raise ValueError("空类型记录异常")
    if not fields:
        raise ValueError("没有可核对的 RSZ 字段")
    return digest(masked), fields


def resources(z):
    entries = {}
    seen = set()
    items = z.infolist()
    if len(items) > 50000 or sum(i.file_size for i in items) > 2 * 1024**3:
        raise ValueError("ZIP 解压总量或成员数量超出限制")
    for obj in items:
        if obj.flag_bits & 1 or obj.file_size > 512 * 1024**2 or obj.external_attr >> 28 == 10:
            raise ValueError("ZIP 包含加密成员、链接或过大的文件")
        name = norm(obj.filename)
        if norm(obj.orig_filename) != name or any(
            not piece or piece != piece.rstrip(" .") for piece in name.removesuffix("/").split("/")
        ):
            raise ValueError("ZIP 内有空路径或不规范的文件名")
        if name in seen or name.startswith("/") or ":" in name or ".." in name.split("/"):
            raise ValueError("ZIP 中存在重复或不安全的成员路径")
        seen.add(name)
        if obj.is_dir():
            continue
        m = re.search(r"(?:^|/)(natives/.*|reframework/autorun/.*\.lua)$", name)
        if m:
            if m[1] in entries:
                raise ValueError("含多套同路径资源，需拆分核对")
            entries[m[1]] = obj.filename
    return entries


def shapes(z, entries):
    """Fingerprint the game resources independently of RSZ signature updates."""
    result, structured = [], {}
    for path, name in sorted(entries.items()):
        info = z.getinfo(name)
        ident = info.CRC
        if path.endswith(RSZ):
            if info.file_size > MAX_RSZ:
                raise ValueError("RSZ 文件过大")
            data = z.read(name)
            ident, fields = rsz(data)
            structured[path] = data, fields
        result.append((path, info.file_size, ident))
    return digest(json.dumps(result).encode()), structured


def member_fingerprint(archive, entries, structured):
    """Cover all members, including metadata and scripts. Allow only RSZ type CRC drift."""
    masked = {entries[name]: rsz(raw)[0] for name, (raw, _) in structured.items()}
    manifest = []
    for info in archive.infolist():
        value = masked.get(info.filename)
        if value is None:
            with archive.open(info) as stream:
                value = hashlib.file_digest(stream, "sha256").hexdigest()
        manifest.append((info.filename, info.file_size, value))
    return digest(json.dumps(sorted(manifest)).encode())


def fluffy_tables(cache):
    raw = cache.read_bytes()
    magic, ver, count, namesize, words, kind = struct.unpack_from("<4s5I", raw)
    offset = len(raw) - 4 * words
    if (magic, ver, kind) != (b"ARCH", 7, 2) or not (
        0 < count < 512 and 24 + namesize <= offset <= len(raw)
    ):
        raise ValueError("未知 Fluffy 归档索引版本")
    result = {}
    for _ in range(count):
        nameoff, n = struct.unpack_from("<II", raw, offset)
        name = norm(raw[24 + nameoff : 24 + namesize].split(b"\0")[0].decode("utf8"))
        offset += 8
        if name in result or n > 2000000 or offset + 24 * n > len(raw):
            raise ValueError("Fluffy 索引记录无效")
        result[name] = memoryview(raw)[offset : offset + 24 * n]
        offset += 24 * n
    if offset != len(raw):
        raise ValueError("Fluffy 索引长度不符")
    return result


def active_paths(folder):
    ini = folder / "installed.ini"
    return (
        {
            norm(line[5:].strip())
            for line in ini.read_text("utf-8-sig", errors="replace").splitlines()
            if line.startswith("file=")
        }
        if ini.exists()
        else set()
    )


def scan_table(pak, cache, active, wanted):
    # Restore only the *in-memory* identities of entries hidden by Fluffy, and
    # only if the cache matches the unmodified portion of the entire table.
    with pak.open("rb") as f:
        magic, ver, count, _ = struct.unpack("<4sIII", f.read(16))
        if magic != b"KPKA" or ver != 4 or not 0 < count <= 2000000:
            raise ValueError(f"{pak.name} 为未知 PAK 格式")
        raw = f.read(48 * count)
    if len(raw) != count * 48:
        raise ValueError(f"{pak.name} 的文件表不完整")
    ok = cache is not None and len(cache) == 24 * count
    visible, hidden = {}, {}
    zeroes = 0
    for i in range(count):
        k = struct.unpack_from("<II", raw, 48 * i)
        if ok:
            pos, a, b = struct.unpack_from("<QII", cache, i * 24 + 8)
            if pos != 16 + 48 * i or (k != (0, 0) and k != (a, b)):
                ok = False
        if k == (0, 0):
            zeroes += 1
            if ok and (a, b) in active:
                hidden[a, b] = (pak, struct.unpack_from("<5Q", raw, i * 48 + 8))
        elif k in wanted:
            visible[k] = (pak, struct.unpack_from("<5Q", raw, i * 48 + 8))
    if not ok:
        hidden.clear()
    return visible, hidden, ok, zeroes


def read_record(record):
    pak, (offset, size, rawsize, flags, _) = record
    if rawsize > MAX_RSZ or size > MAX_RSZ or offset + size > pak.stat().st_size or flags & 0xFF0000:
        raise ValueError("资源大小、压缩或加密方式不支持")
    with pak.open("rb") as f:
        f.seek(offset)
        data = f.read(size)
    codec = flags & 15
    if codec == 1:
        dec = zlib.decompressobj(-15)
        data = dec.decompress(data, rawsize + 1)
        if not dec.eof or dec.unused_data:
            raise ValueError("压缩数据与声明长度不符")
    elif codec == 2:
        size_hint = zstandard.frame_content_size(data)
        if size_hint >= 0 and size_hint != rawsize:
            raise ValueError("Zstandard 资源长度不一致")
        data = zstandard.ZstdDecompressor(max_window_size=MAX_RSZ // 1024).decompress(
            data, max_output_size=max(rawsize, 1)
        )
    elif codec != 0:
        raise ValueError("不支持的 PAK 压缩格式")
    if len(data) != rawsize:
        raise ValueError("原版资源长度不符")
    return data


class Game:
    def __init__(self, root, manager, db):
        self.root, self.db, self.warnings = root, db, []
        exe = root / "StreetFighter6.exe"
        if not exe.is_file():
            raise ValueError(f"未找到游戏程序，请检查路径 {root}")
        acf = root.parent.parent / "appmanifest_1364780.acf"
        text = acf.read_text("utf8", errors="ignore") if acf.is_file() else ""
        match = re.search(r'"buildid"\s+"(\d+)"', text)
        self.build = match[1] if match else "unknown"
        self.ready = True
        if text and not re.search(r'"StateFlags"\s+"4"', text):
            self.warnings.append("Steam 未报告完整安装。等游戏更新结束后再修复。")
            self.ready = False
        self.active = active_paths(manager)
        active = {key(x) for x in self.active}
        wanted = {key(x) for x in db["paths"]} | active
        try:
            cache = fluffy_tables(manager / "ArchiveList.bin")
        except (OSError, ValueError, struct.error):
            cache = {}
        slots = root / "reframework/data/SF6_Costumes_Data/outfits.json"
        marker = load_json(slots) if slots.is_file() else {}
        generated = {norm(marker.get("pak", ""))}
        stage = root / "reframework/data/SF6_StageSlots_Data/registry.json"
        if stage.is_file():
            generated.add(norm(load_json(stage).get("pak", "")))
        numbered = [
            p
            for p in root.glob("re_chunk_*.pak")
            if p.name != "re_chunk_000.pak" and norm(p.name) not in generated
        ]
        if numbered:
            self.warnings.append("发现未识别的分卷或补丁。为防误读当前游戏资源，暂停自动写入。")
            self.ready = False
        paks = [
            root / "re_chunk_000.pak",
            *sorted((root / "dlc").glob("*.pak")),
            *sorted((root / "pdlc").glob("*.pak")),
        ]
        if any(name in cache for name in generated if name):
            self.warnings.append(
                "Fluffy 把服装槽生成包记成了原版。退出游戏后先用 SF6_SlotsClean，再重读归档。"
            )
        ok = set(cache) == {norm(p.relative_to(root)) for p in paks}
        self.entries, disabled = {}, set()
        self.table_errors = 0
        self.pak_stats = {}
        self.discovered_paks = self.pak_names()
        self.manager = manager
        self.catalog_files = [acf, manager / "ArchiveList.bin", manager / "installed.ini", slots, stage]
        self.initial_state = self.catalog_state()
        for p in paks:
            self.pak_stats[p] = p.stat().st_mtime_ns, p.stat().st_size
            rel = norm(p.relative_to(root))
            vis, hid, same, zeroes = scan_table(p, cache.get(rel), active, wanted)
            ok &= same
            self.table_errors += zeroes - len(hid)
            self.entries.update(vis)
            self.entries.update(hid)
            disabled.update(hid)
        if not ok:
            self.warnings.append("Fluffy 索引与官方归档不一致或尚未建立。停用 MOD 后重读游戏归档。")
        if self.table_errors:
            self.warnings.append(
                f"{self.table_errors} 条隐藏的游戏记录无法核对。先重读归档，必要时用 Steam 验证文件完整性。"
            )
            self.ready = False
        self.unmasked = (active & self.entries.keys()) - disabled
        if self.unmasked:
            self.warnings.append(
                f"有 {len(self.unmasked)} 个已安装路径仍命中原版。请卸下后重读归档并重新启用。"
            )
        self.index_ok = ok
        self.allow_replace = self.ready and ok and not self.unmasked and self.build != "unknown"
        if (root / "SF6_SlotsClean.exe").exists():
            proxy, real = root / "amd_ags_x64.dll", root / "amd_ags_x64_real.dll"
            if not proxy.exists() or not real.exists() or file_hash(proxy) == file_hash(real):
                self.warnings.append("额外服装槽入口缺失或被覆盖，请重新安装匹配的 Slots Loader。")
            fingerprint = root / "reframework/data/SF6_Costumes_Data/pak_sources.tsv"
            if fingerprint.is_file():
                with fingerprint.open(encoding="utf-8-sig", errors="replace") as stream:
                    base = re.search(r";base:(\d+):", stream.readline())
                if base and int(base[1]) != paks[0].stat().st_size:
                    self.warnings.append("额外服装槽仍引用旧主包。关闭游戏后先运行 SF6_SlotsClean.exe。")
        self.expected = set(db["paths"])
        self._load_references(db["references"])

    def for_release(self, target):
        # A future release may use a different generation of the same native asset.
        # Share the read-only TOC, never overwrite another package's reference layout.
        if "native" not in target:
            return self
        local = copy(self)
        native = target["native"]
        local.db = {**self.db, "aliases": native["aliases"]}
        local.expected = set(native["paths"])
        local.warnings = []
        local._load_references(native["references"])
        return local

    def _load_references(self, references):
        self.crcs = defaultdict(set)
        self.changed = set()
        self.unsure = set()
        for name, ref in references.items():
            try:
                raw = self.read(name)
                layout, fields = rsz(raw)
                if layout != ref["layout"]:
                    self.changed.add(name)
                    self.unsure.update(ref["types"])
                    continue
                for _, t, v in fields:
                    self.crcs[t].add(v)
            except (KeyError, ValueError, struct.error, zstandard.ZstdError, zlib.error):
                self.changed.add(name)
                self.unsure.update(ref["types"])
        if self.changed:
            self.warnings.append(
                f"{len(self.changed)} 个原版结构样本已变化或无法读取，关联包会单独标注。"
            )

    def read(self, name):
        return read_record(self.entries[key(name)])

    def pak_names(self):
        return {
            p
            for folder, pattern in (
                (self.root, "re_chunk_*.pak"),
                (self.root / "dlc", "*.pak"),
                (self.root / "pdlc", "*.pak"),
            )
            for p in folder.glob(pattern)
        }

    def catalog_state(self):
        return [
            (p.stat().st_mtime_ns, p.stat().st_size) if p.exists() else None for p in self.catalog_files
        ]

    def unchanged(self):
        return (
            self.discovered_paks == self.pak_names()
            and self.initial_state == self.catalog_state()
            and all(
                (p.stat().st_mtime_ns, p.stat().st_size) == values
                for p, values in self.pak_stats.items()
            )
        )

    def patch(self, name, raw, fields):
        native = self.db["aliases"].get(name, name)
        if native in self.changed:
            raise ValueError(f"{Path(name).name} 的原版布局已变化，需重新适配")
        out = bytearray(raw)
        edits = []
        for at, t, previous in fields:
            values = self.crcs[t]
            if len(values) != 1:
                raise ValueError(f"{Path(name).name} 缺少一致的原版类型样本")
            now = next(iter(values))
            if previous != now:
                if t in self.unsure:
                    raise ValueError(f"{Path(name).name} 关联样本已变化，保留原件")
                struct.pack_into("<I", out, at, now)
                edits.append([at, int(t), previous, now])
        if edits and rsz(out)[0] != rsz(raw)[0]:
            raise ValueError("非签名字段发生了变化")
        return bytes(out), edits
