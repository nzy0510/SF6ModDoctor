# SPDX-License-Identifier: GPL-3.0-only
"""Read-only SF6 runtime layout checks, independent of the Blender importer.

These checks detect known unsafe morph layouts; they do not execute the game.
This module deliberately has no bpy or numpy dependency so packaging can use it.
"""

import hashlib
import struct
import mmh3


def hashUTF16(name):
    """SF6 stores MurmurHash3 x86-32 of UTF-16LE names with an all-ones seed."""
    return mmh3.hash(name.encode("utf-16le"), 0xFFFFFFFF, signed=False)


def validate_sf6_mesh(data, label="<memory>"):
    errors, groups, channels, vertices = [], [], 0, 0
    lod_count = 0

    def read(fmt, offset):
        size = struct.calcsize("<" + fmt)
        if offset < 0 or offset + size > len(data):
            raise ValueError(f"out-of-file record at {offset}, size {size}")
        return struct.unpack_from("<" + fmt, data, offset)

    def issue(kind, **fields):
        errors.append(dict(kind=kind, **fields))

    try:
        magic, version, declared_size = read("3I", 0)
        # Native files and this retained exporter use these two header values.
        if magic != 0x4853454D or version not in (220705151, 230403828):
            raise ValueError("requires a supported SF6 MESH 230110883 header")
        if declared_size != len(data):
            raise ValueError("header file size does not match the final file")
        morph, mesh = read("2Q", 64)
        if not mesh:
            raise ValueError("missing mesh buffer header")
        elements, vertex_buffer = read("2Q", mesh)
        vertex_bytes = read("I", mesh + 28)[0]
        morph_tail = read("I", mesh + 44)[0]
        element_count = read("H", mesh + 34)[0]
        if not vertex_buffer or vertex_buffer + vertex_bytes > len(data):
            raise ValueError("vertex buffer extends beyond the file")
        streams = [read("HHI", elements + i * 8) for i in range(element_count)]
        position = next(e for e in streams if e[0] == 0)
        end = min(e[2] for e in streams if e[2] > position[2])
        if position[1] != 12 or (end - position[2]) % position[1]:
            raise ValueError("unrecognized position stream layout")
        vertices = (end - position[2]) // position[1]
        if any(offset + vertices * stride > vertex_bytes for _, stride, offset in streams):
            raise ValueError("geometry stream extends beyond the vertex buffer")
        if morph:
            if not morph_tail or morph_tail > vertex_bytes:
                raise ValueError("invalid morph buffer start")
            lod_count, table = read("2Q", morph)
            if not 0 < lod_count <= 255:
                raise ValueError("invalid morph LOD count")
            for li in range(lod_count):
                lod = read("Q", table + li * 8)[0]
                count = read("H", lod)[0]
                targets, boxes, _, _ = read("4Q", lod + 16)
                if count:
                    read("B", targets + count * 16 - 1)
                    read("B", boxes + count * 32 - 1)
                previous, first, sequential, next_row = None, None, 0, None
                starts = []
                for ti in range(count):
                    ni, shapes, group, parts, _, ranges_at = read("3H2BQ", targets + ti * 16)
                    if not shapes or not parts:
                        raise ValueError(f"LOD {li} target {ti}: empty morph target")
                    ranges = [read("4I", ranges_at + j * 16) for j in range(parts)]
                    signature = tuple((r[0], r[2]) for r in ranges)
                    if signature != previous:
                        first, previous = ti, signature
                        starts.append(ti)
                        next_row = ranges[0][1]
                    if ni != sequential:
                        issue("channel_order", lod=li, target=ti, stored=ni, expected=sequential)
                    if group != first:
                        issue(
                            "group_reference",
                            lod=li,
                            target=ti,
                            stored=group,
                            expected=first,
                            offset=targets + ti * 16 + 4,
                        )
                    sequential += shapes
                    span = sum(r[2] for r in ranges)
                    if ranges[0][1] != next_row:
                        issue("group_payload_stride", lod=li, target=ti)
                    next_row = ranges[0][1] + span * shapes
                    cursor = ranges[0][1]
                    for start, offset, length, _ in ranges:
                        if not 0 <= start < start + length <= vertices or offset != cursor:
                            issue("vertex_range", lod=li, target=ti)
                        cursor += length
                    if morph_tail + next_row * 8 > vertex_bytes:
                        issue("delta_buffer_overrun", lod=li, target=ti)
                channels += sequential
                groups.append(starts)
    except (ValueError, struct.error, StopIteration) as exc:
        issue("invalid_structure", detail=str(exc) or "required stream is missing")
    return dict(
        file=str(label),
        sha256=hashlib.sha256(data).hexdigest(),
        passed=not errors,
        errors=errors,
        lods=lod_count,
        channels=channels,
        vertices=vertices,
        group_starts=groups,
        renderer_executed=False,
    )


def require_valid_sf6_mesh(data, label="<memory>"):
    result = validate_sf6_mesh(data, label)
    if not result["passed"]:
        kinds = ", ".join(sorted({e["kind"] for e in result["errors"]}))
        raise ValueError(f"{label}: unsafe SF6 layout ({len(result['errors'])} issues: {kinds})")
    return result
