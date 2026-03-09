from pathlib import Path
import argparse
import math
import xml.etree.ElementTree as ET
from typing import Optional, List, Tuple

import cv2
import numpy as np
import torch
from detectron2.config import get_cfg
from detectron2.engine import DefaultPredictor


# Defaults – edit as needed
ALLIN_CONFIG = Path(__file__).resolve().parents[1] / "allin" / "config.yaml"
ALLIN_WEIGHTS = Path(__file__).resolve().parents[1] / "allin" / "model_final.pth"
DEFAULT_IMAGE = Path(__file__).resolve().parents[1] / "test images" / "test images" / "IMG_0461 2.jpg"
DEFAULT_WALL_SVG = Path(__file__).resolve().parents[1] / "OWN" / "snapped_walls.svg"
DEFAULT_OUT_SVG = Path(__file__).resolve().parents[1] / "OWN" / "combined_snapped.svg"

# Class ids used by the all-in model
CLS_DOOR = 1
CLS_WINDOW = 2


def build_allin_predictor(score_thresh: float = 0.4, device: Optional[str] = None) -> DefaultPredictor:
    cfg = get_cfg()
    cfg.merge_from_file(str(ALLIN_CONFIG))
    cfg.MODEL.WEIGHTS = str(ALLIN_WEIGHTS)
    if device:
        cfg.MODEL.DEVICE = device
    try:
        cfg.MODEL.ROI_HEADS.SCORE_THRESH_TEST = float(score_thresh)
    except Exception:
        pass
    # Keep test sizes reasonable
    cfg.INPUT.MIN_SIZE_TEST = min(1280, cfg.INPUT.MIN_SIZE_TEST)
    cfg.INPUT.MAX_SIZE_TEST = min(2200, cfg.INPUT.MAX_SIZE_TEST)
    if cfg.MODEL.DEVICE == "cuda" and not torch.cuda.is_available():
        cfg.MODEL.DEVICE = "cpu"
    return DefaultPredictor(cfg)


def read_image(img_path: Path) -> np.ndarray:
    img = cv2.imread(str(img_path))
    if img is None:
        raise FileNotFoundError(f"Failed to read image: {img_path}")
    return img


def detect_openings(predictor: DefaultPredictor, img_bgr: np.ndarray,
                    keep_classes=(CLS_DOOR, CLS_WINDOW)):
    outputs = predictor(img_bgr)
    inst = outputs.get("instances")
    if inst is None or len(inst) == 0:
        return np.zeros((0, 4), dtype=np.float32), np.zeros((0,), dtype=np.float32), np.zeros((0,), dtype=np.int64)
    cl = inst.pred_classes.cpu().numpy()
    keep = np.isin(cl, list(keep_classes))
    if not np.any(keep):
        return np.zeros((0, 4), dtype=np.float32), np.zeros((0,), dtype=np.float32), np.zeros((0,), dtype=np.int64)
    boxes = inst.pred_boxes.tensor.cpu().numpy()[keep]
    scores = inst.scores.cpu().numpy()[keep]
    classes = cl[keep]
    return boxes, scores, classes


def parse_wall_rects(svg_path: Path) -> List[Tuple[float, float, float, float]]:
    """Return list of walls as axis-aligned rectangles: (x, y, w, h).
    Expects walls inside a <g id="wall"> group as <rect> elements.
    """
    tree = ET.parse(str(svg_path))
    root = tree.getroot()
    ns = {"svg": "http://www.w3.org/2000/svg"}
    rects = []
    # any namespace handling: iterate all rects and accept those under wall group or all if unspecified
    for g in root.findall(".//{*}g"):
        gid = g.attrib.get("id", "")
        if gid and gid != "wall":
            continue
        for r in g.findall(".//{*}rect"):
            try:
                x = float(r.attrib.get("x", 0))
                y = float(r.attrib.get("y", 0))
                w = float(r.attrib.get("width", 0))
                h = float(r.attrib.get("height", 0))
                if w > 0 and h > 0:
                    rects.append((x, y, w, h))
            except Exception:
                continue
    # Fallback: search all rects if none found in group
    if not rects:
        for r in root.findall(".//{*}rect"):
            try:
                x = float(r.attrib.get("x", 0))
                y = float(r.attrib.get("y", 0))
                w = float(r.attrib.get("width", 0))
                h = float(r.attrib.get("height", 0))
                if w > 0 and h > 0:
                    rects.append((x, y, w, h))
            except Exception:
                continue
    return rects


def wall_centerlines(walls: List[Tuple[float, float, float, float]]):
    """Convert wall rectangles to centerlines with thickness.
    Returns list of dicts: {orient:'H'|'V', t, p1(x,y), p2(x,y)}
    """
    lines = []
    for (x, y, w, h) in walls:
        if w >= h:
            # horizontal wall
            cy = y + h / 2.0
            lines.append({"orient": "H", "t": h, "p1": (x, cy), "p2": (x + w, cy)})
        else:
            # vertical wall
            cx = x + w / 2.0
            lines.append({"orient": "V", "t": w, "p1": (cx, y), "p2": (cx, y + h)})
    return lines


def project_point_to_segment(px, py, ax, ay, bx, by):
    vx, vy = bx - ax, by - ay
    wx, wy = px - ax, py - ay
    vv = vx * vx + vy * vy
    if vv <= 1e-9:
        return ax, ay, 0.0
    t = max(0.0, min(1.0, (wx * vx + wy * vy) / vv))
    qx, qy = ax + t * vx, ay + t * vy
    return qx, qy, t


def snap_opening_to_wall(box, lines, max_dist=20.0):
    """Snap a detection box center to the nearest wall centerline.
    Returns: (wall_idx, snapped_center(x,y), orient)
    """
    x1, y1, x2, y2 = box
    cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    best = None
    for i, w in enumerate(lines):
        (ax, ay) = w["p1"]; (bx, by) = w["p2"]
        qx, qy, _ = project_point_to_segment(cx, cy, ax, ay, bx, by)
        d = math.hypot(qx - cx, qy - cy)
        if d <= max_dist and (best is None or d < best[0]):
            best = (d, i, (qx, qy), w["orient"]) 
    if best is None:
        return None, (cx, cy), None
    return best[1], best[2], best[3]


def clamp_opening_to_wall_span(center_xy, desired_length, wall_line):
    (cx, cy) = center_xy
    (ax, ay) = wall_line["p1"]; (bx, by) = wall_line["p2"]
    # Along axis depending on orientation
    if wall_line["orient"] == "H":
        half = min(desired_length / 2.0, (bx - ax) / 2.0)
        x1 = max(ax, cx - half); x2 = min(bx, cx + half)
        return (x1, x2), (wall_line["t"])  # returns x-limits and thickness
    else:
        half = min(desired_length / 2.0, (by - ay) / 2.0)
        y1 = max(ay, cy - half); y2 = min(by, cy + half)
        return (y1, y2), (wall_line["t"])  # returns y-limits and thickness


def place_openings_on_walls(boxes, classes, lines, shrink_margin=3.0, snap_dist=22.0):
    """Return door/window rects aligned to walls with thickness.
    Output: list of dicts: {role:'door'|'window', x,y,w,h}
    """
    out = []
    for k in range(len(boxes)):
        box = boxes[k]
        cls = int(classes[k])
        role = 'door' if cls == CLS_DOOR else ('window' if cls == CLS_WINDOW else 'other')
        if role == 'other':
            continue
        widx, (sx, sy), orient = snap_opening_to_wall(box, lines, max_dist=snap_dist)
        if widx is None:
            continue  # skip openings not near any wall
        wall = lines[widx]
        # Desired opening length based on detection longer side minus small margin
        x1, y1, x2, y2 = box
        det_len = max(x2 - x1, y2 - y1) - 2 * shrink_margin
        det_len = max(6.0, det_len)
        span, t = clamp_opening_to_wall_span((sx, sy), det_len, wall)
        if wall["orient"] == "H":
            x_left, x_right = span
            x_left, x_right = float(x_left), float(x_right)
            width = max(1.0, x_right - x_left)
            y_top = sy - t / 2.0
            out.append({"role": role, "x": x_left, "y": y_top, "w": width, "h": t})
        else:
            y_top, y_bot = span
            y_top, y_bot = float(y_top), float(y_bot)
            height = max(1.0, y_bot - y_top)
            x_left = sx - t / 2.0
            out.append({"role": role, "x": x_left, "y": y_top, "w": t, "h": height})
    return out


def remove_door_overlaps_with_windows(openings):
    """Remove doors that overlap windows strongly (window priority)."""
    wins = [o for o in openings if o["role"] == "window"]
    kept = []
    for o in openings:
        if o["role"] != "door":
            kept.append(o)
            continue
        ox1, oy1, ow, oh = o["x"], o["y"], o["w"], o["h"]
        ox2, oy2 = ox1 + ow, oy1 + oh
        drop = False
        for w in wins:
            wx1, wy1, ww, wh = w["x"], w["y"], w["w"], w["h"]
            wx2, wy2 = wx1 + ww, wy1 + wh
            ix1, iy1 = max(ox1, wx1), max(oy1, wy1)
            ix2, iy2 = min(ox2, wx2), min(oy2, wy2)
            iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
            inter = iw * ih
            if inter > 0.35 * (ow * oh):
                drop = True
                break
        if not drop:
            kept.append(o)
    return kept


def write_combined_svg(out_svg: Path, walls: List[Tuple[float, float, float, float]], openings):
    # Simple, blender-friendly: axis-aligned rects with groups by role
    if not out_svg.parent.exists():
        out_svg.parent.mkdir(parents=True, exist_ok=True)
    max_w = 0; max_h = 0
    for (x, y, w, h) in walls:
        max_w = max(max_w, x + w)
        max_h = max(max_h, y + h)
    for o in openings:
        max_w = max(max_w, o["x"] + o["w"])
        max_h = max(max_h, o["y"] + o["h"])
    lines = [f"<svg xmlns='http://www.w3.org/2000/svg' width='{int(max_w)+2}' height='{int(max_h)+2}' viewBox='0 0 {int(max_w)+2} {int(max_h)+2}'>"]
    # Walls (non-interactive to ease selecting doors/windows in editors)
    lines.append("  <g id='wall' fill='rgb(180,180,180)' stroke='none' style='pointer-events:none'>")
    for idx, (x, y, w, h) in enumerate(walls, start=1):
        lines.append(f"    <rect id='wall-{idx:04d}' x='{x:.2f}' y='{y:.2f}' width='{w:.2f}' height='{h:.2f}'/>")
    lines.append("  </g>")
    # Doors (interactive, add thin stroke for easier selection)
    lines.append("  <g id='door' fill='rgb(220,120,70)' stroke='rgb(120,60,30)' stroke-width='0.8' style='pointer-events:all'>")
    door_idx = 1
    for o in openings:
        if o["role"] == "door":
            lines.append(f"    <rect id='door-{door_idx:04d}' x='{o['x']:.2f}' y='{o['y']:.2f}' width='{o['w']:.2f}' height='{o['h']:.2f}'/>")
            door_idx += 1
    lines.append("  </g>")
    # Windows (interactive, add thin stroke for easier selection)
    lines.append("  <g id='window' fill='rgb(120,170,240)' stroke='rgb(60,85,120)' stroke-width='0.8' style='pointer-events:all'>")
    win_idx = 1
    for o in openings:
        if o["role"] == "window":
            lines.append(f"    <rect id='window-{win_idx:04d}' x='{o['x']:.2f}' y='{o['y']:.2f}' width='{o['w']:.2f}' height='{o['h']:.2f}'/>")
            win_idx += 1
    lines.append("  </g>")
    lines.append("</svg>")
    out_svg.write_text("\n".join(lines), encoding="utf-8")
    return str(out_svg)


def main():
    ap = argparse.ArgumentParser(description="Place doors/windows onto snapped walls SVG and write a Blender-friendly combined SVG")
    ap.add_argument("--image", type=str, default=str(DEFAULT_IMAGE))
    ap.add_argument("--walls_svg", type=str, default=str(DEFAULT_WALL_SVG))
    ap.add_argument("--out_svg", type=str, default=str(DEFAULT_OUT_SVG))
    ap.add_argument("--score_thresh", type=float, default=0.4)
    ap.add_argument("--device", type=str, default=None, choices=[None, "cpu", "cuda"])
    ap.add_argument("--snap_dist", type=float, default=22.0, help="Max px distance from wall to snap")
    ap.add_argument("--shrink_margin", type=float, default=3.0, help="Reduce opening length to avoid touching corners")
    args = ap.parse_args()

    predictor = build_allin_predictor(score_thresh=args.score_thresh, device=args.device)
    img_path = Path(args.image)
    img_bgr = read_image(img_path)

    boxes, scores, classes = detect_openings(predictor, img_bgr)
    print(f"[info] openings (raw): {len(boxes)}")

    walls = parse_wall_rects(Path(args.walls_svg))
    if not walls:
        raise RuntimeError(f"No wall rectangles found in: {args.walls_svg}")
    lines = wall_centerlines(walls)

    openings = place_openings_on_walls(boxes, classes, lines, shrink_margin=float(args.shrink_margin), snap_dist=float(args.snap_dist))
    openings = remove_door_overlaps_with_windows(openings)
    print(f"[info] openings (placed): {len(openings)}")

    out_file = write_combined_svg(Path(args.out_svg), walls, openings)
    print(f"[info] Wrote combined SVG: {out_file}")


if __name__ == "__main__":
    main()