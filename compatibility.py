# SPDX-License-Identifier: GPL-3.0-only
"""Rules for explicitly requested checks of ZIPs without a personal baseline."""

from functools import lru_cache
from pathlib import Path
import re
import struct

from engine import DATA, RSZ, digest, load_json, rsz


@lru_cache(maxsize=1)
def rules():
    return load_json(DATA / "compatibility.json")["rules"]


def verify_transition(rule, current, edits):
    """Prove the old/new official pair by changing only the declared RSZ fields."""
    if digest(current) != rule["after"]:
        raise ValueError("本机原版与已验证更新不一致，请等待新规则")
    expected = {tuple(change) for change in rule["transitions"]}
    reverse = {(kind, new): old for kind, old, new in expected}
    if len(reverse) != len(expected) or not expected:
        raise ValueError("更新规则冲突")
    previous = bytearray(current)
    seen = set()
    for offset, kind, value in rsz(current)[1]:
        key = (int(kind), value)
        if key in reverse:
            old = reverse[key]
            struct.pack_into("<I", previous, offset, old)
            seen.add((key[0], old, value))
    if seen != expected or digest(previous) != rule["before"]:
        raise ValueError("无法复原已验证的旧版参照")
    if not all(tuple(edit[1:]) in expected for edit in edits):
        raise ValueError("发现未经核实的旧签名，保留原包")


def check_other(game, entries, structured):
    if any(re.search(r"\.(scn|pfb|user)\.\d+$", n) and not n.endswith(RSZ) for n in entries):
        raise ValueError("含尚未支持的资源版本")
    for name in structured:
        source = game.db["aliases"].get(name, name)
        if source not in game.db["references"] or source in game.changed:
            raise ValueError(f"{Path(name).name} 没有匹配的原版基线，暂不自动修复")


def check_edits(game, name, edits):
    source = game.db["aliases"].get(name, name)
    rule = rules().get(source)
    if not rule:
        raise ValueError(f"{Path(name).name} 缺少经过验证的版本变化记录")
    verify_transition(rule, game.read(source), edits)
