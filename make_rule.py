# SPDX-License-Identifier: GPL-3.0-only
"""Generate one reviewable compatibility rule from two local official references."""

import argparse
import json
from pathlib import Path

from compatibility import verify_transition
from engine import DATA, RSZ, digest, load_json, norm, rsz


def make_rule(name, before, after, references):
    name = norm(name)
    if name not in references or not name.endswith(RSZ):
        raise ValueError("Resource is not in the catalog. Review its reference layout first.")
    old_layout, old = rsz(before)
    new_layout, new = rsz(after)
    if old_layout != new_layout or old_layout != references[name]["layout"]:
        raise ValueError("Layout has changed or is unknown. Do not create a signature rule.")
    edits = []
    for (pos, t, a), (new_pos, new_t, b) in zip(old, new, strict=True):
        if (pos, t) != (new_pos, new_t) or t not in references[name]["types"]:
            raise ValueError("Inconsistent type or offset")
        if a != b:
            edits.append([pos, int(t), a, b])
    if not edits:
        raise ValueError("No changes")
    changes = sorted({tuple(item[1:]) for item in edits})
    if len({kind for kind, _, _ in changes}) != len(changes):
        raise ValueError("Ambiguous type")
    result = dict(
        before=digest(before), after=digest(after), transitions=[list(item) for item in changes]
    )
    verify_transition(result, after, edits)
    return {name: result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("resource", help="Canonical natives/... resource path")
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    try:
        entry = make_rule(
            args.resource,
            args.before.read_bytes(),
            args.after.read_bytes(),
            load_json(DATA / "sf6.json")["references"],
        )
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(entry, indent=2))


if __name__ == "__main__":
    main()
