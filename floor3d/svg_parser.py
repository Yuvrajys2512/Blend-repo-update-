import math
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Tuple


def parse_svg_rects(
    svg_path: Path,
    logger=None,
    *,
    wall_postproc_dedupe: bool = False,
    wall_postproc_merge: bool = False,
    wall_center_tol_px: float = 1.5,
    wall_merge_gap_px: float = 1.5,
) -> Tuple[
    float,
    float,
    List[Dict[str, Any]],
    List[Dict[str, Any]],
    List[Dict[str, Any]],
    List[Dict[str, Any]],
]:
    if logger is None:
        import logging
        logger = logging.getLogger(__name__)

    logger.info(f"Parsing SVG: {svg_path}")
    try:
        logger.info(f"SVG file size: {svg_path.stat().st_size / 1024:.1f} KB")
    except Exception:
        pass

    try:
        tree = ET.parse(str(svg_path))
        root = tree.getroot()
    except ET.ParseError as e:
        print(f"[error] Failed to parse SVG: {e}")
        return 0, [], [], [], []
    except Exception as e:
        print(f"[error] Unexpected error reading SVG: {e}")
        return 0, [], [], [], []

    def _apply_transform_to_rect(x: float, y: float, w: float, h: float, transform: str):
        try:
            t = transform.strip()
            if not t:
                return x, y, w, h
            if 'rotate' in t:
                import re
                m = re.search(r"rotate\(([^\)]+)\)", t)
                if m:
                    parts = [p for p in re.split(r"[\s,]+", m.group(1).strip()) if p]
                    if len(parts) >= 1:
                        ang = float(parts[0])
                        cx = float(parts[1]) if len(parts) >= 3 else 0.0
                        cy = float(parts[2]) if len(parts) >= 3 else 0.0
                        pts = [
                            (x, y),
                            (x + w, y),
                            (x, y + h),
                            (x + w, y + h),
                        ]
                        rad = math.radians(ang)
                        ca, sa = math.cos(rad), math.sin(rad)
                        rpts = []
                        for (px, py) in pts:
                            tx, ty = (px - cx), (py - cy)
                            rx = tx * ca - ty * sa
                            ry = tx * sa + ty * ca
                            rpts.append((rx + cx, ry + cy))
                        xs = [p[0] for p in rpts]
                        ys = [p[1] for p in rpts]
                        nx, ny = min(xs), min(ys)
                        nw, nh = max(1e-6, max(xs) - nx), max(1e-6, max(ys) - ny)
                        return nx, ny, nw, nh
        except Exception:
            pass
        return x, y, w, h

    def get_rects_in_group(group_id: str) -> list:
        groups = list(root.findall(f".//{{*}}g[@id='{group_id}']"))
        if not groups:
            for elem in root.iter():
                if elem.tag.endswith('}g') or elem.tag == 'g':
                    elem_id = elem.get('id', '').lower()
                    if group_id.lower() in elem_id:
                        groups.append(elem)

        if not groups:
            logger.warning(f"No group found with id containing '{group_id}'. Available groups:")
            for g in root.findall(".//{*}g"):
                if 'id' in g.attrib:
                    logger.warning(f"  - {g.attrib['id']}")
            return []

        rects = []
        rect_count = 0
        logger.info(f"\nSearching for group: {group_id} - Found {len(groups)} matching groups")

        for g in groups:
            for i, r in enumerate(g.findall(".//{*}rect")):
                rect_id = r.attrib.get("id", f"{group_id}_{i}")
                try:
                    x = float(r.attrib.get("x", 0.0))
                    y = float(r.attrib.get("y", 0.0))
                    w = abs(float(r.attrib.get("width", 0.0)))
                    h = abs(float(r.attrib.get("height", 0.0)))
                    tfm = r.attrib.get("transform")
                    if tfm:
                        x, y, w, h = _apply_transform_to_rect(x, y, w, h, tfm)

                    if w <= 0 or h <= 0:
                        print(f"[debug] Skipping {rect_id}: Invalid dimensions {w:.2f}x{h:.2f}")
                        continue

                    if w > 5000 or h > 5000:
                        print(f"[debug] Large rectangle {rect_id}: {w:.2f}x{h:.2f} at ({x:.2f}, {y:.2f})")
                    if abs(x) > 10000 or abs(y) > 10000:
                        print(f"[debug] Far rectangle {rect_id}: at ({x:.2f}, {y:.2f}) size {w:.2f}x{h:.2f}")

                    max_reasonable_size = 20000
                    if w > max_reasonable_size or h > max_reasonable_size:
                        print(f"[debug] Skipping {rect_id}: Extreme dimensions {w:.2f}x{h:.2f}")
                        continue

                    aspect = max(w, h) / (min(w, h) or 1)
                    is_horizontal = w > h
                    if group_id.lower().startswith('wall'):
                        min_wall_thickness = 5.0
                        if is_horizontal and h < min_wall_thickness:
                            h = min_wall_thickness
                        elif (not is_horizontal) and w < min_wall_thickness:
                            w = min_wall_thickness

                    rects.append({
                        "id": rect_id,
                        "x": x,
                        "y": y,
                        "w": w,
                        "h": h,
                        "aspect": aspect,
                        "is_horizontal": is_horizontal,
                        "original_w": float(r.attrib.get("width", 0.0)),
                        "original_h": float(r.attrib.get("height", 0.0)),
                        "data-type": r.attrib.get("data-type", ""),
                        "data-score": r.attrib.get("data-score", ""),
                    })
                    rect_count += 1
                except (ValueError, TypeError) as e:
                    print(f"[warn] Invalid rect {rect_id}: {e}")
                    continue

        print(f"[debug] Found {rect_count} rectangles in {group_id} group")
        if group_id.lower().startswith('wall') and rect_count > 0:
            print(f"[debug] Wall rects found:")
            for i, rr in enumerate(rects[:10]):
                print(f"  {i}: {rr['id']} at ({rr['x']:.1f},{rr['y']:.1f}) {rr['w']:.1f}x{rr['h']:.1f}px")
            if rect_count > 10:
                print(f"  ... and {rect_count-10} more")
        return rects

    svg_w, svg_h = None, None
    try:
        svg_w = float(root.attrib.get("width", 0))
        svg_h = float(root.attrib.get("height", 0))
    except (ValueError, TypeError):
        pass

    if svg_w is None or svg_h is None:
        try:
            viewbox = root.attrib.get("viewBox")
            if viewbox:
                _, _, w, h = map(float, viewbox.split())
                svg_w = svg_w or w
                svg_h = svg_h or h
        except Exception as e:
            logger.warning(f"Could not parse viewBox: {e}")

    if svg_w is None or svg_h is None:
        logger.warning("Could not determine SVG dimensions, calculating from content...")
        all_x, all_y = [], []
        for elem in root.iter():
            if 'x' in elem.attrib:
                all_x.append(float(elem.attrib['x']))
            if 'y' in elem.attrib:
                all_y.append(float(elem.attrib['y']))
            if 'width' in elem.attrib:
                all_x.append(float(elem.attrib.get('x', 0.0)) + float(elem.attrib.get('width', 0.0)))
            if 'height' in elem.attrib:
                all_y.append(float(elem.attrib.get('y', 0.0)) + float(elem.attrib.get('height', 0.0)))
        if all_x and all_y:
            svg_w = max(all_x) - min(all_x)
            svg_h = max(all_y) - min(all_y)
            logger.info(f"Calculated SVG dimensions from content: {svg_w:.1f}x{svg_h:.1f}")

    if svg_w is None or svg_h is None:
        svg_w = svg_w or 1000.0
        svg_h = svg_h or 1000.0
        logger.warning(f"Using default SVG dimensions: {svg_w}x{svg_h}")

    logger.info(f"SVG dimensions: {svg_w:.1f}x{svg_h:.1f} pixels")

    walls = get_rects_in_group("wall")

    try:
        import statistics as _stats

        def _dedupe_rects(rects, iou_thresh=0.995, center_tol_px=0.5):
            def _iou(a, b):
                ax1, ay1, ax2, ay2 = a['x'], a['y'], a['x'] + a['w'], a['y'] + a['h']
                bx1, by1, bx2, by2 = b['x'], b['y'], b['x'] + b['w'], b['y'] + b['h']
                ix1, iy1 = max(ax1, bx1), max(ay1, by1)
                ix2, iy2 = min(ax2, bx2), min(ay2, by2)
                iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
                inter = iw * ih
                if inter <= 0.0:
                    return 0.0
                a_area = (ax2 - ax1) * (ay2 - ay1)
                b_area = (bx2 - bx1) * (by2 - by1)
                union = max(1e-6, a_area + b_area - inter)
                return inter / union

            kept = []
            used = [False] * len(rects)
            dup = 0
            removed_ids = []
            for i, ri in enumerate(rects):
                if used[i]:
                    continue
                used[i] = True
                best = ri
                for j in range(i + 1, len(rects)):
                    if used[j]:
                        continue
                    rj = rects[j]
                    if rj['is_horizontal'] != ri['is_horizontal']:
                        continue
                    if ri['is_horizontal']:
                        cyi = ri['y'] + ri['h'] * 0.5
                        cyj = rj['y'] + rj['h'] * 0.5
                        if abs(cyi - cyj) > center_tol_px:
                            continue
                    else:
                        cxi = ri['x'] + ri['w'] * 0.5
                        cxj = rj['x'] + rj['w'] * 0.5
                        if abs(cxi - cxj) > center_tol_px:
                            continue
                    if _iou(ri, rj) >= iou_thresh:
                        area_i = ri['w'] * ri['h']
                        area_j = rj['w'] * rj['h']
                        if area_j > area_i:
                            best = rj
                            used[j] = True
                            removed_ids.append(ri.get('id'))
                        else:
                            used[j] = True
                            removed_ids.append(rj.get('id'))
                        dup += 1
                kept.append(best)
            if dup:
                print(f"[debug] Wall dedupe (IoU) removed {dup} rects; examples: {removed_ids[:4]}")
            return kept

        def _merge_runs(rects, tol_px=2.0, merge_gap_px=3.0):
            merged = []
            horiz = [r for r in rects if r['is_horizontal']]
            horiz.sort(key=lambda r: (r['y'] + r['h'] * 0.5, r['x']))
            clusters = []
            for r in horiz:
                cy = r['y'] + r['h'] * 0.5
                if not clusters or abs(clusters[-1]['cy'] - cy) > tol_px:
                    clusters.append({'cy': cy, 'items': [r]})
                else:
                    clusters[-1]['items'].append(r)

            for c in clusters:
                items = c['items']
                items.sort(key=lambda r: r['x'])
                if not items:
                    continue
                cur_s = items[0]['x']
                cur_e = items[0]['x'] + items[0]['w']
                thicks = [items[0]['h']]
                cys = [items[0]['y'] + items[0]['h'] * 0.5]
                for r in items[1:]:
                    s = r['x']
                    e = r['x'] + r['w']
                    if s <= cur_e + merge_gap_px:
                        cur_e = max(cur_e, e)
                        thicks.append(r['h'])
                        cys.append(r['y'] + r['h'] * 0.5)
                    else:
                        h_med = max(1e-6, _stats.median(thicks))
                        cy_med = _stats.median(cys)
                        w_new = max(1e-6, cur_e - cur_s)
                        y_new = cy_med - h_med * 0.5
                        merged.append({
                            'id': f'merged_h_{len(merged):03d}',
                            'x': cur_s,
                            'y': y_new,
                            'w': w_new,
                            'h': h_med,
                            'aspect': max(w_new, h_med) / max(1e-6, min(w_new, h_med)),
                            'is_horizontal': True,
                            'original_w': w_new,
                            'original_h': h_med,
                        })
                        cur_s, cur_e = s, e
                        thicks = [r['h']]
                        cys = [r['y'] + r['h'] * 0.5]
                h_med = max(1e-6, _stats.median(thicks))
                cy_med = _stats.median(cys)
                w_new = max(1e-6, cur_e - cur_s)
                y_new = cy_med - h_med * 0.5
                merged.append({
                    'id': f'merged_h_{len(merged):03d}',
                    'x': cur_s,
                    'y': y_new,
                    'w': w_new,
                    'h': h_med,
                    'aspect': max(w_new, h_med) / max(1e-6, min(w_new, h_med)),
                    'is_horizontal': True,
                    'original_w': w_new,
                    'original_h': h_med,
                })

            vert = [r for r in rects if not r['is_horizontal']]
            vert.sort(key=lambda r: (r['x'] + r['w'] * 0.5, r['y']))
            clusters = []
            for r in vert:
                cx = r['x'] + r['w'] * 0.5
                if not clusters or abs(clusters[-1]['cx'] - cx) > tol_px:
                    clusters.append({'cx': cx, 'items': [r]})
                else:
                    clusters[-1]['items'].append(r)

            for c in clusters:
                items = c['items']
                items.sort(key=lambda r: r['y'])
                if not items:
                    continue
                cur_s = items[0]['y']
                cur_e = items[0]['y'] + items[0]['h']
                thicks = [items[0]['w']]
                cxs = [items[0]['x'] + items[0]['w'] * 0.5]
                for r in items[1:]:
                    s = r['y']
                    e = r['y'] + r['h']
                    if s <= cur_e + merge_gap_px:
                        cur_e = max(cur_e, e)
                        thicks.append(r['w'])
                        cxs.append(r['x'] + r['w'] * 0.5)
                    else:
                        w_med = max(1e-6, _stats.median(thicks))
                        cx_med = _stats.median(cxs)
                        h_new = max(1e-6, cur_e - cur_s)
                        x_new = cx_med - w_med * 0.5
                        merged.append({
                            'id': f'merged_v_{len(merged):03d}',
                            'x': x_new,
                            'y': cur_s,
                            'w': w_med,
                            'h': h_new,
                            'aspect': max(w_med, h_new) / max(1e-6, min(w_med, h_new)),
                            'is_horizontal': False,
                            'original_w': w_med,
                            'original_h': h_new,
                        })
                        cur_s, cur_e = s, e
                        thicks = [r['w']]
                        cxs = [r['x'] + r['w'] * 0.5]
                w_med = max(1e-6, _stats.median(thicks))
                cx_med = _stats.median(cxs)
                h_new = max(1e-6, cur_e - cur_s)
                x_new = cx_med - w_med * 0.5
                merged.append({
                    'id': f'merged_v_{len(merged):03d}',
                    'x': x_new,
                    'y': cur_s,
                    'w': w_med,
                    'h': h_new,
                    'aspect': max(w_med, h_new) / max(1e-6, min(w_med, h_new)),
                    'is_horizontal': False,
                    'original_w': w_med,
                    'original_h': h_new,
                })

            return merged

        _pre = len(walls)
        if wall_postproc_dedupe:
            walls = _dedupe_rects(walls, iou_thresh=0.999, center_tol_px=float(wall_center_tol_px))
        _mid = len(walls)
        if wall_postproc_merge:
            walls = _merge_runs(walls, tol_px=float(wall_center_tol_px), merge_gap_px=float(wall_merge_gap_px))
        print(f"[debug] Walls: {_pre} parsed -> {_mid} after dedupe -> {len(walls)} after merge")
    except Exception as _e:
        print(f"[warn] Wall post-process skipped: {_e}")

    doors = get_rects_in_group("door")
    windows = get_rects_in_group("window")
    furniture = get_rects_in_group("furniture")

    logger.info(
        f"Parse complete: {len(walls)} walls, {len(doors)} doors, {len(windows)} windows, {len(furniture)} furniture"
    )

    return float(svg_w), float(svg_h), walls, doors, windows, furniture
