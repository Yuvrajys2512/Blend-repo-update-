"""
SVG Post-Processor for Floorplan Normalization

This script takes a raw floorplan SVG and outputs a normalized SVG that is
robust for downstream import (e.g., Blender). It focuses on the 'wall' group
and performs:

- Transform flattening: resolves rect transforms (including group transforms)
  into axis-aligned rectangles in document coordinates.
- Centerline clustering by orientation (horizontal vs vertical).
- Interval union: merges overlapping/touching co-linear segments into longer
  continuous spans to eliminate fragmentation and overlaps.
- Containment removal: drops rects contained entirely within larger ones on
  the same centerline.
- Conservative thresholds and configurable options via CLI.

Doors and windows are preserved (with transforms flattened) but not merged.

Usage examples:

  python OWN/post.py --in svg-2.svg --out svg-2.normalized.svg
  python OWN/post.py --in svg-2.svg --out svg-2.normalized.svg \
         --center-tol 1.5 --merge-gap 2.0 --viewbox

Notes:
- Only built-in Python libraries are used.
- The output preserves the groups: 'wall', 'door', 'window' (if present).
"""

from __future__ import annotations

import argparse
import math
import re
import sys
from dataclasses import dataclass
from typing import List, Tuple, Dict, Optional
import xml.etree.ElementTree as ET


# -------------- Matrix utilities (2D affine as 3x3) --------------

def mat_identity() -> List[List[float]]:
    return [[1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
            [0.0, 0.0, 1.0]]


def mat_mul(a: List[List[float]], b: List[List[float]]) -> List[List[float]]:
    out = [[0.0, 0.0, 0.0] for _ in range(3)]
    for i in range(3):
        for j in range(3):
            out[i][j] = a[i][0] * b[0][j] + a[i][1] * b[1][j] + a[i][2] * b[2][j]
    return out


def mat_translate(tx: float, ty: float) -> List[List[float]]:
    m = mat_identity()
    m[0][2] = tx
    m[1][2] = ty
    return m


def mat_scale(sx: float, sy: Optional[float] = None) -> List[List[float]]:
    if sy is None:
        sy = sx
    return [[sx, 0.0, 0.0],
            [0.0, sy, 0.0],
            [0.0, 0.0, 1.0]]


def mat_rotate(angle_deg: float, cx: float = 0.0, cy: float = 0.0) -> List[List[float]]:
    rad = math.radians(angle_deg)
    c, s = math.cos(rad), math.sin(rad)
    # Rotation around origin then translate center
    r = [[c, -s, 0.0],
         [s,  c, 0.0],
         [0.0, 0.0, 1.0]]
    if cx != 0.0 or cy != 0.0:
        return mat_mul(mat_mul(mat_translate(cx, cy), r), mat_translate(-cx, -cy))
    return r


def mat_matrix(a: float, b: float, c: float, d: float, e: float, f: float) -> List[List[float]]:
    # SVG matrix maps (x, y, 1) -> (a*x + c*y + e, b*x + d*y + f, 1)
    return [[a, c, e],
            [b, d, f],
            [0.0, 0.0, 1.0]]


def parse_transform_attr(transform_str: str) -> List[List[float]]:
    """Parse an SVG transform attr into a 3x3 matrix. Supports translate, scale,
    rotate(angle [cx cy]), and matrix(a b c d e f). Multiple transforms are
    applied left-to-right.
    """
    if not transform_str:
        return mat_identity()
    # Find e.g. rotate(90 10 20), translate(5,10), matrix(a b c d e f)
    tokens = re.findall(r"(\w+)\(([^)]*)\)", transform_str)
    m = mat_identity()
    for name, args_str in tokens:
        nums = [float(x) for x in re.split(r"[\s,]+", args_str.strip()) if x]
        name_l = name.lower()
        if name_l == "translate":
            tx = nums[0] if nums else 0.0
            ty = nums[1] if len(nums) > 1 else 0.0
            m = mat_mul(m, mat_translate(tx, ty))
        elif name_l == "scale":
            sx = nums[0] if nums else 1.0
            sy = nums[1] if len(nums) > 1 else sx
            m = mat_mul(m, mat_scale(sx, sy))
        elif name_l == "rotate":
            ang = nums[0] if nums else 0.0
            cx = nums[1] if len(nums) > 1 else 0.0
            cy = nums[2] if len(nums) > 2 else 0.0
            m = mat_mul(m, mat_rotate(ang, cx, cy))
        elif name_l == "matrix" and len(nums) == 6:
            m = mat_mul(m, mat_matrix(*nums))
        else:
            # Ignore unsupported transforms (skewX/skewY)
            pass
    return m


def apply_mat_to_point(m: List[List[float]], x: float, y: float) -> Tuple[float, float]:
    nx = m[0][0] * x + m[0][1] * y + m[0][2]
    ny = m[1][0] * x + m[1][1] * y + m[1][2]
    return nx, ny


def aabb_of_rect_corners(m: List[List[float]], x: float, y: float, w: float, h: float) -> Tuple[float, float, float, float]:
    pts = [
        apply_mat_to_point(m, x, y),
        apply_mat_to_point(m, x + w, y),
        apply_mat_to_point(m, x + w, y + h),
        apply_mat_to_point(m, x, y + h),
    ]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    nx = min(xs)
    ny = min(ys)
    nw = max(1e-9, max(xs) - nx)
    nh = max(1e-9, max(ys) - ny)
    return nx, ny, nw, nh


# ---------------------- Data structures ----------------------

@dataclass
class RectInfo:
    id: str
    group: str
    x: float
    y: float
    w: float
    h: float
    orient_h: bool
    centerline: float  # y center for H, x center for V

    @property
    def interval(self) -> Tuple[float, float]:
        if self.orient_h:
            return (self.x, self.x + self.w)
        return (self.y, self.y + self.h)

    @property
    def thickness(self) -> float:
        return self.h if self.orient_h else self.w


# ---------------------- Core processing ----------------------

def build_parent_map(root: ET.Element) -> Dict[ET.Element, Optional[ET.Element]]:
    parent_map: Dict[ET.Element, Optional[ET.Element]] = {root: None}
    stack = [root]
    while stack:
        node = stack.pop()
        for child in list(node):
            parent_map[child] = node
            stack.append(child)
    return parent_map


def combined_transform_for(elem: ET.Element, parent_map: Dict[ET.Element, Optional[ET.Element]]) -> List[List[float]]:
    # Accumulate transforms from root -> elem
    order: List[ET.Element] = []
    cur = elem
    while cur is not None:
        order.append(cur)
        cur = parent_map.get(cur)
    order.reverse()
    m = mat_identity()
    for n in order:
        t = n.attrib.get("transform")
        if t:
            m = mat_mul(m, parse_transform_attr(t))
    return m


def flatten_group_rects(root: ET.Element, group_id: str) -> List[RectInfo]:
    parent_map = build_parent_map(root)
    rects: List[RectInfo] = []
    # match group by id contains group_id (case-insensitive)
    def find_groups(gid: str) -> List[ET.Element]:
        out: List[ET.Element] = []
        for g in root.findall(".//{*}g"):
            gid_attr = g.attrib.get("id", "").lower()
            if gid_attr == gid.lower() or gid in gid_attr:
                out.append(g)
        return out

    groups = find_groups(group_id)
    for g in groups:
        for r in g.findall(".//{*}rect"):
            rid = r.attrib.get("id", f"{group_id}_rect")
            try:
                x = float(r.attrib.get("x", 0.0))
                y = float(r.attrib.get("y", 0.0))
                w = abs(float(r.attrib.get("width", 0.0)))
                h = abs(float(r.attrib.get("height", 0.0)))
            except Exception:
                continue
            if w <= 0.0 or h <= 0.0:
                continue
            m = combined_transform_for(r, parent_map)
            fx, fy, fw, fh = aabb_of_rect_corners(m, x, y, w, h)
            orient_h = (fw >= fh)
            centerline = (fy + fh * 0.5) if orient_h else (fx + fw * 0.5)
            rects.append(RectInfo(rid, group_id, fx, fy, fw, fh, orient_h, centerline))
    return rects


def cluster_by_centerline(rects: List[RectInfo], center_tol: float) -> List[List[RectInfo]]:
    rects_sorted = sorted(rects, key=lambda r: (r.orient_h, r.centerline, r.x, r.y))
    clusters: List[List[RectInfo]] = []
    current: List[RectInfo] = []
    last_key: Optional[Tuple[bool, float]] = None
    for r in rects_sorted:
        key = (r.orient_h, r.centerline)
        if last_key is None:
            current = [r]
            last_key = key
        else:
            if (r.orient_h == last_key[0]) and (abs(r.centerline - last_key[1]) <= center_tol):
                current.append(r)
            else:
                clusters.append(current)
                current = [r]
                last_key = key
    if current:
        clusters.append(current)
    return clusters


def union_intervals(intervals: List[Tuple[float, float]], gap_tol: float) -> List[Tuple[float, float]]:
    if not intervals:
        return []
    ints = sorted(intervals, key=lambda t: (t[0], t[1]))
    merged: List[Tuple[float, float]] = []
    cs, ce = ints[0]
    for s, e in ints[1:]:
        if s <= ce + gap_tol:  # overlap or within tolerance
            ce = max(ce, e)
        else:
            merged.append((cs, ce))
            cs, ce = s, e
    merged.append((cs, ce))
    return merged


def median(values: List[float]) -> float:
    vals = sorted(values)
    n = len(vals)
    if n == 0:
        return 0.0
    mid = n // 2
    if n % 2 == 1:
        return vals[mid]
    return 0.5 * (vals[mid - 1] + vals[mid])


def merge_walls(rects: List[RectInfo], center_tol: float, gap_tol: float) -> List[RectInfo]:
    """Merge co-linear overlapping/touching wall rectangles using 1D interval union.
    Returns a new list of RectInfo representing merged spans.
    """
    merged_rects: List[RectInfo] = []
    # Separate by orientation
    H = [r for r in rects if r.orient_h]
    V = [r for r in rects if not r.orient_h]

    def process_cluster(cluster: List[RectInfo]):
        if not cluster:
            return
        # Intervals and stats
        intervals = [c.interval for c in cluster]
        spans = union_intervals(intervals, gap_tol)
        if not spans:
            return
        # centerline & thickness medians
        cl_vals = [c.centerline for c in cluster]
        th_vals = [c.thickness for c in cluster]
        cl = median(cl_vals)
        th = max(1e-6, median(th_vals))
        is_h = cluster[0].orient_h
        for s, e in spans:
            if is_h:
                x = s
                y = cl - th * 0.5
                w = max(1e-6, e - s)
                h = th
            else:
                x = cl - th * 0.5
                y = s
                w = th
                h = max(1e-6, e - s)
            merged_rects.append(RectInfo("", "wall", x, y, w, h, is_h, (y + h * 0.5) if is_h else (x + w * 0.5)))

    # Cluster and process
    for orient_list in (H, V):
        clusters = cluster_by_centerline(orient_list, center_tol=center_tol)
        for cluster in clusters:
            process_cluster(cluster)
    return merged_rects


def remove_contained(rects: List[RectInfo], tol: float = 0.5) -> List[RectInfo]:
    out: List[RectInfo] = []
    # Simple O(n^2) containment check; ok for typical SVG sizes
    def contains(a: RectInfo, b: RectInfo) -> bool:
        # Same orientation and almost same centerline
        if a.orient_h != b.orient_h:
            return False
        if abs(a.centerline - b.centerline) > tol:
            return False
        if a.orient_h:
            return (a.x - tol <= b.x) and (a.x + a.w + tol >= b.x + b.w) and (a.h + tol >= b.h)
        else:
            return (a.y - tol <= b.y) and (a.y + a.h + tol >= b.y + b.h) and (a.w + tol >= b.w)

    used = [False] * len(rects)
    for i, ri in enumerate(rects):
        if used[i]:
            continue
        drop = False
        for j, rj in enumerate(rects):
            if i == j:
                continue
            if contains(rj, ri):
                drop = True
                break
        if not drop:
            out.append(ri)
        used[i] = True
    return out


# ---------------------- SVG I/O helpers ----------------------

def ensure_viewbox(svg_root: ET.Element):
    if 'viewBox' in svg_root.attrib:
        return
    try:
        w = float(svg_root.attrib.get('width', 0))
        h = float(svg_root.attrib.get('height', 0))
    except Exception:
        w, h = 0.0, 0.0
    svg_root.set('viewBox', f"0 0 {int(w)} {int(h)}")


def indent(elem: ET.Element, level: int = 0):
    i = "\n" + level * "  "
    if len(elem):
        if not elem.text or not elem.text.strip():
            elem.text = i + "  "
        for e in list(elem):
            indent(e, level + 1)
            if not e.tail or not e.tail.strip():
                e.tail = i + "  "
        if not e.tail or not e.tail.strip():  # type: ignore[name-defined]
            e.tail = i
    else:
        if level and (not elem.tail or not elem.tail.strip()):
            elem.tail = i


def build_output_svg(src_root: ET.Element, walls: List[RectInfo], doors: List[RectInfo], windows: List[RectInfo], furniture: List[RectInfo] = None, keep_ids: bool = False, src_furniture_group: ET.Element = None) -> ET.ElementTree:
    # New tree with same width/height/viewBox
    svg_out = ET.Element('svg', attrib={})
    for k in ('xmlns', 'width', 'height', 'viewBox'):
        v = src_root.attrib.get(k)
        if v is not None:
            svg_out.set(k, v)
    if 'xmlns' not in svg_out.attrib:
        svg_out.set('xmlns', 'http://www.w3.org/2000/svg')

    # Create groups
    g_wall = ET.SubElement(svg_out, 'g', attrib={'id': 'wall', 'fill': 'rgb(180,180,180)'})
    g_door = ET.SubElement(svg_out, 'g', attrib={'id': 'door', 'fill': 'rgb(220,120,70)', 'stroke': 'rgb(120,60,30)', 'stroke-width': '0.8'})
    g_window = ET.SubElement(svg_out, 'g', attrib={'id': 'window', 'fill': 'rgb(120,170,240)', 'stroke': 'rgb(60,85,120)', 'stroke-width': '0.8'})

    def add_rect(g: ET.Element, rid: str, x: float, y: float, w: float, h: float):
        attrib = {
            'id': rid,
            'x': f"{x:.5g}",
            'y': f"{y:.5g}",
            'width': f"{w:.5g}",
            'height': f"{h:.5g}",
        }
        ET.SubElement(g, 'rect', attrib=attrib)

    # Assign IDs (renumber unless keep_ids is True and count matches)
    for i, r in enumerate(walls, start=1):
        rid = r.id if (keep_ids and r.id) else f"wall-{i:04d}"
        add_rect(g_wall, rid, r.x, r.y, r.w, r.h)
    for i, r in enumerate(doors, start=1):
        rid = r.id if (keep_ids and r.id) else f"door-{i:04d}"
        add_rect(g_door, rid, r.x, r.y, r.w, r.h)
    for i, r in enumerate(windows, start=1):
        rid = r.id if (keep_ids and r.id) else f"window-{i:04d}"
        add_rect(g_window, rid, r.x, r.y, r.w, r.h)
    
    # Copy original furniture group directly (preserve all attributes)
    if src_furniture_group is not None:
        # Deep copy the entire furniture group to preserve data-type, opacity, etc.
        import copy
        furniture_copy = copy.deepcopy(src_furniture_group)
        svg_out.append(furniture_copy)

    return ET.ElementTree(svg_out)


# ---------------------- Main pipeline ----------------------

def process_svg(in_path: str, out_path: str, *, center_tol: float, merge_gap: float,
                viewbox: bool, ignore_prefixes: List[str], keep_ids: bool,
                no_merge: bool, no_contain: bool) -> None:
    tree = ET.parse(in_path)
    root = tree.getroot()
    if viewbox:
        ensure_viewbox(root)

    # Flatten rects in each group
    raw_walls = flatten_group_rects(root, 'wall')
    raw_doors = flatten_group_rects(root, 'door')
    raw_windows = flatten_group_rects(root, 'window')
    raw_furniture = flatten_group_rects(root, 'furniture')
    
    # Find original furniture group to preserve attributes
    src_furniture_group = None
    for g in root.findall(".//{*}g"):
        gid = g.attrib.get("id", "").lower()
        if gid == 'furniture' or 'furniture' in gid:
            src_furniture_group = g
            break

    def not_ignored(r: RectInfo) -> bool:
        rid = r.id or ''
        return not any(rid.startswith(pfx) for pfx in ignore_prefixes)

    walls_in = [r for r in raw_walls if not_ignored(r)]
    doors_out = raw_doors  # preserve
    windows_out = raw_windows  # preserve
    furniture_out = raw_furniture  # preserve

    print(f"[info] Loaded: walls={len(raw_walls)} doors={len(raw_doors)} windows={len(raw_windows)} furniture={len(raw_furniture)}")
    print(f"[info] Using walls after prefix filter: {len(walls_in)} (ignored prefixes={ignore_prefixes})")

    # Optional merge
    if no_merge:
        if no_contain:
            merged_walls = list(walls_in)
            print(f"[info] Merge disabled: containment removal disabled -> {len(merged_walls)} walls (kept all)")
        else:
            merged_walls = remove_contained(walls_in, tol=center_tol)
            print(f"[info] Merge disabled: contained removal only -> {len(merged_walls)} walls")
    else:
        merged_walls = merge_walls(walls_in, center_tol=center_tol, gap_tol=merge_gap)
        print(f"[info] Merge enabled: {len(walls_in)} -> {len(merged_walls)} walls (center_tol={center_tol}, gap={merge_gap})")

    # Build output tree
    out_tree = build_output_svg(root, merged_walls, doors_out, windows_out, furniture_out, keep_ids=keep_ids, src_furniture_group=src_furniture_group)
    indent(out_tree.getroot())
    out_tree.write(out_path, encoding='utf-8', xml_declaration=True)
    print(f"[ok] Wrote normalized SVG -> {out_path}")


def main(argv=None):
    p = argparse.ArgumentParser(description='Normalize floorplan SVG: flatten transforms, merge co-linear walls, dedupe contained segments.')
    p.add_argument('--in', dest='in_path', required=True, help='Input SVG path')
    p.add_argument('--out', dest='out_path', required=True, help='Output SVG path')
    p.add_argument('--center-tol', type=float, default=1.5, help='Centerline tolerance in px for clustering (default: 1.5)')
    p.add_argument('--merge-gap', type=float, default=1.0, help='Max gap to bridge in union, px (default: 1.0)')
    p.add_argument('--ignore-prefix', action='append', default=[], help='Ignore rects whose id starts with this prefix (can repeat). Example: --ignore-prefix svg_')
    p.add_argument('--keep-ids', action='store_true', help='Preserve original rect IDs when possible')
    p.add_argument('--no-merge', action='store_true', help='Disable merging (only flattens transforms; combine with --no-contain to keep all)')
    p.add_argument('--no-contain', action='store_true', help='Disable containment removal (keeps segments even if inside larger ones)')
    p.add_argument('--viewbox', action='store_true', help='Ensure viewBox="0 0 width height" is set on root')

    args = p.parse_args(argv)
    process_svg(
        in_path=args.in_path,
        out_path=args.out_path,
        center_tol=args.center_tol,
        merge_gap=args.merge_gap,
        viewbox=args.viewbox,
        ignore_prefixes=args.ignore_prefix,
        keep_ids=args.keep_ids,
        no_merge=args.no_merge,
        no_contain=args.no_contain,
    )


if __name__ == '__main__':
    main()

