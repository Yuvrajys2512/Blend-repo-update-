from typing import Any, Dict, Optional


def add_opening(
    *,
    rect: Dict[str, Any],
    role_prefix: str,
    z_bottom: float,
    z_top: float,
    plane_margin_x: float,
    plane_margin_y: float,
    z_margin: float,
    # Scene / transform params
    px_to_m: float,
    xy_scale: float,
    svg_height: float,
    wall_thickness_m: float,
    open_thickness_margin: float,
    door_default_len: float,
    window_default_len: float,
    # Blender dependencies
    wall_objs: list,
    make_box,
    coll_openings,
    opening_objs: list,
    Vector,
    logger,
):
    try:
        rx = float(rect.get('x', 0.0))
        ry = float(rect.get('y', 0.0))
        rw = float(rect.get('w', rect.get('width', 0.0)))
        rh = float(rect.get('h', rect.get('height', 0.0)))
        rid = str(rect.get('id', f"{role_prefix}_unknown"))

        if rw <= 0.0 or rh <= 0.0:
            return None

        # World center (match wall/door/window formula)
        x_world = (rx + rw * 0.5) * px_to_m * xy_scale
        y_world = (svg_height - (ry + rh * 0.5)) * px_to_m * xy_scale

        # Length axis is taken from the larger SVG dimension (same as visuals)
        plan_len_m = max(rw, rh) * px_to_m * xy_scale
        if role_prefix.startswith('door'):
            base_len_m = max(plan_len_m, door_default_len)
        else:
            base_len_m = max(plan_len_m, window_default_len)

        open_is_horizontal = bool(rw >= rh)
        z0 = float(z_bottom)
        z1 = float(z_top)
        # FIX: Use EXACT height for opening (no large z_margin being added)
        z_h = max(0.01, (z1 - z0))
        z_tolerance = 0.001
        z_h = z_h + z_tolerance * 2
        z_c = z0 + (z1 - z0) * 0.5

        thk = float(wall_thickness_m)
        # FIX: Cap margins at 5mm max to prevent oversizing
        margin_len = max(0.001, min(0.005, float(plane_margin_x)))
        margin_thk_extra = max(0.001, min(0.005, float(open_thickness_margin)))
        margin_plane_y = max(0.001, min(0.005, float(plane_margin_y)))
        
        len_m = max(0.05, base_len_m + 2.0 * margin_len)
        thk_m = max(0.01, thk + 2.0 * margin_thk_extra + 2.0 * margin_plane_y)

        if open_is_horizontal:
            dim_x = len_m
            dim_y = thk_m
        else:
            dim_x = thk_m
            dim_y = len_m

        assigned_wall = None
        try:
            def _cs_xy(obj_):
                xs_, ys_ = [], []
                for vv in obj_.bound_box:
                    co_ = obj_.matrix_world @ Vector((vv[0], vv[1], vv[2]))
                    xs_.append(co_.x)
                    ys_.append(co_.y)
                return ((min(xs_) + max(xs_)) * 0.5, (min(ys_) + max(ys_)) * 0.5, max(xs_) - min(xs_), max(ys_) - min(ys_))

            wall_infos_ = []
            for _w in wall_objs:
                wcx_, wcy_, wsx_, wsy_ = _cs_xy(_w)
                wall_infos_.append({
                    'obj': _w,
                    'is_horizontal': bool(_w.get('is_horizontal', True)),
                    'cx': wcx_,
                    'cy': wcy_,
                    'sx': wsx_,
                    'sy': wsy_,
                })

            best_ = None
            best_dist_ = 1e9
            if open_is_horizontal:
                oa_s, oa_e = x_world - len_m * 0.5, x_world + len_m * 0.5
            else:
                oa_s, oa_e = y_world - len_m * 0.5, y_world + len_m * 0.5

            for wi_ in wall_infos_:
                if wi_['is_horizontal'] != open_is_horizontal:
                    continue
                if open_is_horizontal:
                    wa_s, wa_e = wi_['cx'] - wi_['sx'] * 0.5, wi_['cx'] + wi_['sx'] * 0.5
                    if oa_e < wa_s or oa_s > wa_e:
                        continue
                    dist_ = abs(y_world - wi_['cy'])
                    thresh_ = wi_['sy'] * 0.75 + 0.05
                else:
                    wa_s, wa_e = wi_['cy'] - wi_['sy'] * 0.5, wi_['cy'] + wi_['sy'] * 0.5
                    if oa_e < wa_s or oa_s > wa_e:
                        continue
                    dist_ = abs(x_world - wi_['cx'])
                    thresh_ = wi_['sx'] * 0.75 + 0.05
                if dist_ <= thresh_ and dist_ < best_dist_:
                    best_ = wi_
                    best_dist_ = dist_

            if best_ is None:
                for wi_ in wall_infos_:
                    if wi_['is_horizontal'] != open_is_horizontal:
                        continue
                    dist_ = abs(y_world - wi_['cy']) if open_is_horizontal else abs(x_world - wi_['cx'])
                    if dist_ < best_dist_:
                        best_ = wi_
                        best_dist_ = dist_

            if best_ is not None:
                assigned_wall = best_['obj']
                if open_is_horizontal:
                    y_world = best_['cy']
                    lo_ = best_['cx'] - best_['sx'] * 0.5 + 0.02 + len_m * 0.5
                    hi_ = best_['cx'] + best_['sx'] * 0.5 - 0.02 - len_m * 0.5
                    if lo_ <= hi_:
                        x_world = max(lo_, min(hi_, x_world))
                else:
                    x_world = best_['cx']
                    lo_ = best_['cy'] - best_['sy'] * 0.5 + 0.02 + len_m * 0.5
                    hi_ = best_['cy'] + best_['sy'] * 0.5 - 0.02 - len_m * 0.5
                    if lo_ <= hi_:
                        y_world = max(lo_, min(hi_, y_world))
        except Exception:
            assigned_wall = None

        obj_name = f"{role_prefix}_{rid}"
        op = make_box(obj_name, x_world, y_world, dim_x, dim_y, z_h)
        op.location.z = z_c
        try:
            op.display_type = 'WIRE'
        except Exception:
            pass
        try:
            op.hide_render = True
            op.hide_set(True)
            op.hide_viewport = True
        except Exception:
            pass

        try:
            op["open_id"] = rid
            op["z_bottom"] = float(z0)
            op["z_top"] = float(z1)
            op["open_is_horizontal"] = bool(open_is_horizontal)
            op["open_len_m"] = float(base_len_m)
            if assigned_wall is not None:
                op["assigned_wall"] = str(assigned_wall.name)
        except Exception:
            pass

        try:
            coll_openings.objects.link(op)
        except Exception:
            pass

        opening_objs.append(op)
        return op
    except Exception as e:
        try:
            logger.debug(f"add_opening failed: {e}")
        except Exception:
            pass
        return None
