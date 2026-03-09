import math
from dataclasses import dataclass
from typing import Optional, Tuple


@dataclass(frozen=True)
class SvgDimensions:
    width_px: float
    height_px: float


def svg_rect_to_world(
    *,
    x_px: float,
    y_px: float,
    w_px: float,
    h_px: float,
    svg_dims: SvgDimensions,
    px_to_m: float,
    xy_scale: float = 1.0,
    flip_y: bool = True,
    center_scene: bool = False,
) -> Tuple[float, float, float, float]:
    # Guard inputs
    try:
        scale = float(px_to_m)
    except Exception:
        scale = 0.01

    w_m = max(1e-6, float(w_px) * scale)
    h_m = max(1e-6, float(h_px) * scale)

    center_x_svg = float(x_px) + float(w_px) / 2.0
    center_y_svg = float(y_px) + float(h_px) / 2.0

    svg_w_val = float(svg_dims.width_px)
    svg_h_val = float(svg_dims.height_px)

    if center_scene:
        center_x = (center_x_svg - svg_w_val * 0.5) * scale
        if flip_y:
            center_y = (svg_h_val * 0.5 - center_y_svg) * scale
        else:
            center_y = (center_y_svg - svg_h_val * 0.5) * scale
    else:
        center_x = center_x_svg * scale
        if flip_y:
            center_y = (svg_h_val - center_y_svg) * scale
        else:
            center_y = center_y_svg * scale

    try:
        _xy = float(xy_scale)
    except Exception:
        _xy = 1.0
    if (not math.isfinite(_xy)) or _xy <= 0.0:
        _xy = 1.0

    center_x *= _xy
    center_y *= _xy

    return center_x, center_y, w_m, h_m
