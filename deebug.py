from pathlib import Path
import argparse
import subprocess
import sys
import cv2
import numpy as np

from detectron2.config import get_cfg
from detectron2.engine import DefaultPredictor


# Defaults – update these if your paths differ
MODEL_PATH = r"C:\Python\Projects\Floor plan\Reconsstructions\wall\model_final-12.pth"
CONFIG_PATH = r"C:\Python\Projects\Floor plan\Reconsstructions\wall\config-6.yaml"
DEFAULT_IMAGE = r"C:\Python\Projects\Floor plan\Reconsstructions\test images\test images\IMG_0461 2.jpg"

# Single place to change the default confidence threshold used by this script
THRESH_DEFAULT = 0.2


def build_predictor(score_thresh: float = 0.9) -> DefaultPredictor:
    cfg = get_cfg()
    cfg.merge_from_file(CONFIG_PATH)
    cfg.MODEL.WEIGHTS = MODEL_PATH
    try:
        cfg.MODEL.ROI_HEADS.SCORE_THRESH_TEST = float(score_thresh)
    except Exception:
        # Some configs may not expose this attribute
        pass
    return DefaultPredictor(cfg)


def run_prediction(predictor: DefaultPredictor, image_path: str):
    p = Path(image_path)
    if not p.exists():
        raise FileNotFoundError(f"Image not found: {p}")
    img_bgr = cv2.imread(str(p))
    if img_bgr is None:
        raise RuntimeError(f"cv2 failed to read image: {p}")
    outputs = predictor(img_bgr)
    return outputs, img_bgr


def _enforce_score_threshold(outputs, min_score: float):
    """Post-filter predictions to guarantee thresholding regardless of model head.
    Works without needing Instances import by slicing the returned Instances.
    """
    inst = outputs["instances"] if isinstance(outputs, dict) else outputs
    # Some heads may not carry scores; in that case, do nothing
    if not hasattr(inst, "scores"):
        return outputs
    keep = inst.scores >= float(min_score)
    inst = inst[keep]
    return {"instances": inst}


def _instances_to_boxes(outputs):
    inst = outputs["instances"] if isinstance(outputs, dict) else outputs
    inst = inst.to("cpu")
    if not hasattr(inst, "pred_boxes"):
        return np.zeros((0,4), dtype=np.float32), np.zeros((0,), dtype=np.float32)
    boxes = inst.pred_boxes.tensor.numpy()
    scores = inst.scores.numpy() if hasattr(inst, "scores") else np.ones((len(boxes),), dtype=np.float32)
    return boxes, scores


def _snap_points(points, tol):
    # points: list of (x,y); snap all close points to their centroid
    pts = np.array(points, dtype=np.float32)
    n = len(pts)
    if n == 0:
        return []
    used = np.zeros(n, dtype=bool)
    snapped = [None]*n
    for i in range(n):
        if used[i]:
            continue
        group = [i]
        for j in range(i+1, n):
            if used[j]:
                continue
            if abs(pts[i,0]-pts[j,0]) <= tol and abs(pts[i,1]-pts[j,1]) <= tol:
                group.append(j)
        gpts = pts[group]
        cx = float(np.mean(gpts[:,0]))
        cy = float(np.mean(gpts[:,1]))
        for idx in group:
            used[idx] = True
            snapped[idx] = (cx, cy)
    return snapped


def export_snapped_svg(outputs, image_shape, svg_path, corner_tol_px=6, draw_corners=True):
    H, W = int(image_shape[0]), int(image_shape[1])
    boxes, scores = _instances_to_boxes(outputs)
    if boxes.shape[0] == 0:
        # write empty SVG
        with open(svg_path, "w", encoding="utf-8") as f:
            f.write(f"<svg xmlns='http://www.w3.org/2000/svg' width='{W}' height='{H}' viewBox='0 0 {W} {H}'></svg>")
        return svg_path

    # Build wall centerlines (snap orientation to 0/90 using box aspect)
    walls = []  # each: dict{orient: 'H'|'V', t: thickness, p1:(x,y), p2:(x,y)}
    for (x1,y1,x2,y2) in boxes:
        x1=float(x1);y1=float(y1);x2=float(x2);y2=float(y2)
        w = max(1.0, x2-x1); h = max(1.0, y2-y1)
        cx = (x1+x2)/2.0; cy = (y1+y2)/2.0
        if w >= h:  # horizontal
            orient = 'H'
            t = h
            p1 = (x1, cy)
            p2 = (x2, cy)
        else:      # vertical
            orient = 'V'
            t = w
            p1 = (cx, y1)
            p2 = (cx, y2)
        walls.append({"orient":orient, "t":t, "p1":p1, "p2":p2})

    # Collect endpoints and snap to shared corners
    endpoints = []
    for wrec in walls:
        endpoints.append(wrec["p1"]) 
        endpoints.append(wrec["p2"]) 
    snapped_pts = _snap_points(endpoints, corner_tol_px)
    # write back snapped endpoints
    for i, wrec in enumerate(walls):
        s1 = snapped_pts[2*i]
        s2 = snapped_pts[2*i+1]
        if s1: wrec["p1"] = s1
        if s2: wrec["p2"] = s2

    # Rebuild rectangles from snapped centerlines
    rects = []  # each: (x,y,w,h) axis-aligned
    corner_marks = set()
    for wrec in walls:
        orient = wrec["orient"]; t = wrec["t"]
        (xA,yA) = wrec["p1"]; (xB,yB) = wrec["p2"]
        if orient == 'H':
            x_left = min(xA,xB); x_right = max(xA,xB)
            y_top = (yA + yB)/2.0 - t/2.0
            rects.append((x_left, y_top, max(1.0, x_right-x_left), t))
            corner_marks.add((x_left, (yA+yB)/2.0))
            corner_marks.add((x_right, (yA+yB)/2.0))
        else:
            y_top = min(yA,yB); y_bot = max(yA,yB)
            x_left = (xA + xB)/2.0 - t/2.0
            rects.append((x_left, y_top, t, max(1.0, y_bot-y_top)))
            corner_marks.add(((xA+xB)/2.0, y_top))
            corner_marks.add(((xA+xB)/2.0, y_bot))

    # Write SVG
    lines = [f"<svg xmlns='http://www.w3.org/2000/svg' width='{W}' height='{H}' viewBox='0 0 {W} {H}'>"]
    lines.append("  <g id='wall' fill='rgb(180,180,180)' stroke='none'>")
    for idx, (x,y,w,h) in enumerate(rects, start=1):
        lines.append(f"    <rect id='wall-{idx:04d}' x='{x:.2f}' y='{y:.2f}' width='{w:.2f}' height='{h:.2f}'/>")
    lines.append("  </g>")
    if draw_corners and len(corner_marks)>0:
        lines.append("  <g id='corners' stroke='rgb(90,90,90)' stroke-width='1' fill='none' style='pointer-events:none'>")
        # small cross at each corner
        s=3.0
        for (cx,cy) in corner_marks:
            lines.append(f"    <line x1='{cx-s:.2f}' y1='{cy:.2f}' x2='{cx+s:.2f}' y2='{cy:.2f}'/>")
            lines.append(f"    <line x1='{cx:.2f}' y1='{cy-s:.2f}' x2='{cx:.2f}' y2='{cy+s:.2f}'/>")
        lines.append("  </g>")
    lines.append("</svg>")
    with open(svg_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return svg_path


def draw_bboxes_on_white(outputs, save_path: str = "bboxes_white.jpg",
                         color=(0, 0, 255), thickness: int = 2, show_labels: bool = True,
                         image_shape=None) -> str:
    """
    Draw bounding boxes on a white canvas.
    image_shape: optional (H, W) from the original image. If not provided, tries Instances.image_size.
    """
    instances = outputs["instances"].to("cpu") if isinstance(outputs, dict) else outputs.to("cpu")
    if image_shape is not None:
        H, W = int(image_shape[0]), int(image_shape[1])
    else:
        # Fallback to Instances metadata if available
        if hasattr(instances, "image_size"):
            H, W = int(instances.image_size[0]), int(instances.image_size[1])
        else:
            # Last resort: infer from box maxima (may clip boxes)
            boxes_tensor = instances.pred_boxes.tensor
            W = int(float(boxes_tensor[:, [0, 2]].max())) + 1
            H = int(float(boxes_tensor[:, [1, 3]].max())) + 1

    white = np.ones((H, W, 3), dtype=np.uint8) * 255

    boxes = instances.pred_boxes.tensor.numpy()
    scores = instances.scores.numpy() if hasattr(instances, "scores") else None
    classes = instances.pred_classes.numpy() if hasattr(instances, "pred_classes") else None

    for i, (x1, y1, x2, y2) in enumerate(boxes):
        pt1 = (int(round(x1)), int(round(y1)))
        pt2 = (int(round(x2)), int(round(y2)))
        cv2.rectangle(white, pt1, pt2, color, thickness)

        if show_labels:
            label_parts = []
            if classes is not None:
                label_parts.append(f"cls:{int(classes[i])}")
            if scores is not None:
                label_parts.append(f"{float(scores[i]):.2f}")
            if label_parts:
                label = " ".join(label_parts)
                (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
                x, y = pt1[0], max(0, pt1[1] - th - 4)
                cv2.rectangle(white, (x, y), (x + tw + 4, y + th + 4), (255, 255, 255), -1)
                cv2.putText(white, label, (x + 2, y + th + 2), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1, cv2.LINE_AA)

    cv2.imwrite(save_path, white)
    return save_path


def main():
    ap = argparse.ArgumentParser(description="Run Detectron2 and draw bounding boxes on a plain white image")
    ap.add_argument("--image", default=DEFAULT_IMAGE, help="Path to input image")
    ap.add_argument("--out", default="bboxes_white.jpg", help="Path to save the output image")
    ap.add_argument("--thresh", type=float, default=THRESH_DEFAULT, help="Score threshold for keeping detections")
    ap.add_argument("--svg_out", default="snapped_walls.svg", help="If set, export orthogonal snapped SVG to this path")
    ap.add_argument("--corner_tol_px", type=float, default=6.0, help="Endpoint snapping tolerance in pixels")
    args = ap.parse_args()

    print(f"[info] Requested score threshold: {args.thresh}")
    predictor = build_predictor(args.thresh)
    outputs, img_bgr = run_prediction(predictor, args.image)
    # Hard-enforce threshold post-hoc to cover all model types
    outputs = _enforce_score_threshold(outputs, args.thresh)
    # Report stats for quick sanity-check
    inst = outputs["instances"] if isinstance(outputs, dict) else outputs
    try:
        n = len(inst)
        smin = float(inst.scores.min()) if n else 0.0
        smax = float(inst.scores.max()) if n else 0.0
        print(f"[info] Detections kept: {n} (min_score={smin:.3f}, max_score={smax:.3f})")
    except Exception:
        pass
    out_path = draw_bboxes_on_white(outputs, save_path=args.out, image_shape=img_bgr.shape[:2])
    print(f"[info] Saved: {out_path}")
    # Also export snapped SVG of walls
    try:
        svg_path = Path(args.svg_out)
        svg_file = export_snapped_svg(outputs, img_bgr.shape[:2], str(svg_path), corner_tol_px=float(args.corner_tol_px))
        print(f"[info] Snapped SVG saved: {svg_file}")
        # After walls SVG, call ownwin.py to place doors/windows and create a combined SVG
        try:
            ownwin = Path(__file__).with_name("ownwin.py")
            if ownwin.exists():
                combined_svg = svg_path.with_name("combined_snapped.svg")
                cmd = [sys.executable, str(ownwin), "--image", str(args.image), "--walls_svg", str(svg_path), "--out_svg", str(combined_svg)]
                print(f"[info] Running openings placement: {' '.join(cmd)}")
                subprocess.run(cmd, check=True)
                print(f"[info] Combined SVG saved: {combined_svg}")
            else:
                print(f"[warn] Skipping openings placement: {ownwin} not found")
        except Exception as e:
            print(f"[warn] Openings placement failed: {e}")
    except Exception as e:
        print(f"[warn] SVG export failed: {e}")


if __name__ == "__main__":
    main()

