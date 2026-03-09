from __future__ import annotations


def recenter_and_create_floor(
    *,
    bpy,
    Vector,
    wall_objs,
    coll_doors,
    coll_windows,
    coll_lights,
    coll_openings,
    debug_coll,
    wall_thickness_m: float,
    FLOOR_MODE: str,
    FLOOR_EXTRA_SCALE: float,
    materials_root,
    create_floor_material,
    cinematic: bool,
    floor_color: str,
    debug_data: dict,
):
    xs = []
    ys = []
    for _wall in wall_objs:
        mw = _wall.matrix_world
        for v in _wall.data.vertices:
            co = mw @ v.co
            xs.append(co.x)
            ys.append(co.y)
    if xs and ys:
        min_x = min(xs)
        max_x = max(xs)
        min_y = min(ys)
        max_y = max(ys)
        cx = 0.5 * (min_x + max_x)
        cy = 0.5 * (min_y + max_y)
        size_x = max_x - min_x
        size_y = max_y - min_y
        pad = max(size_x, size_y) * 0.1 + 0.5
    else:
        min_x = -5.0
        max_x = 5.0
        min_y = -5.0
        max_y = 5.0
        cx = 0.0
        cy = 0.0
        size_x = 10.0
        size_y = 10.0
        pad = 1.0

    try:
        debug_data['recentering_offset'] = {'x': float(cx), 'y': float(cy)}
        debug_data['scene_bounds'] = {
            'min_x': float(min_x),
            'min_y': float(min_y),
            'max_x': float(max_x),
            'max_y': float(max_y),
        }
    except Exception:
        pass

    for _wall in wall_objs:
        _wall.location.x -= cx
        _wall.location.y -= cy
    for coll in (coll_doors, coll_windows, coll_lights):
        for obj in list(coll.objects):
            obj.location.x -= cx
            obj.location.y -= cy
    for coll in (coll_openings, debug_coll):
        try:
            for obj in list(coll.objects):
                obj.location.x -= cx
                obj.location.y -= cy
        except Exception:
            pass

    try:
        for obj in list(bpy.data.objects):
            if obj.type == 'MESH' and (
                obj.name == 'Ground'
                or obj.name.startswith('Ground.')
                or obj.name == 'FloorInner'
                or obj.name.startswith('FloorInner.')
            ):
                for coll in list(obj.users_collection):
                    coll.objects.unlink(obj)
                bpy.data.objects.remove(obj, do_unlink=True)
    except Exception:
        pass

    def _center_size_xy(obj):
        xs_, ys_ = [], []
        for v in obj.bound_box:
            co = obj.matrix_world @ Vector((v[0], v[1], v[2]))
            xs_.append(co.x)
            ys_.append(co.y)
        min_x_, max_x_ = min(xs_), max(xs_)
        min_y_, max_y_ = min(ys_), max(ys_)
        return (
            0.5 * (min_x_ + max_x_),
            0.5 * (min_y_ + max_y_),
            max_x_ - min_x_,
            max_y_ - min_y_,
        )

    min_horiz_y = float('inf')
    min_horiz_thick = None
    max_horiz_y = -float('inf')
    max_horiz_thick = None
    min_vert_x = float('inf')
    min_vert_thick = None
    max_vert_x = -float('inf')
    max_vert_thick = None

    rec_min_x = float('inf')
    rec_max_x = -float('inf')
    rec_min_y = float('inf')
    rec_max_y = -float('inf')

    for _w in wall_objs:
        cxw, cyw, sxw, syw = _center_size_xy(_w)
        rec_min_x = min(rec_min_x, cxw - sxw * 0.5)
        rec_max_x = max(rec_max_x, cxw + sxw * 0.5)
        rec_min_y = min(rec_min_y, cyw - syw * 0.5)
        rec_max_y = max(rec_max_y, cyw + syw * 0.5)
        if sxw >= syw:
            if cyw < min_horiz_y:
                min_horiz_y = cyw
                min_horiz_thick = syw
            if cyw > max_horiz_y:
                max_horiz_y = cyw
                max_horiz_thick = syw
        else:
            if cxw < min_vert_x:
                min_vert_x = cxw
                min_vert_thick = sxw
            if cxw > max_vert_x:
                max_vert_x = cxw
                max_vert_thick = sxw

    wt = wall_thickness_m
    inner_min_x = (
        (min_vert_x + (min_vert_thick if min_vert_thick is not None else wt) * 0.5)
        if min_vert_x < float('inf')
        else (rec_min_x + wt * 0.5)
    )
    inner_max_x = (
        (max_vert_x - (max_vert_thick if max_vert_thick is not None else wt) * 0.5)
        if max_vert_x > -float('inf')
        else (rec_max_x - wt * 0.5)
    )
    inner_min_y = (
        (min_horiz_y + (min_horiz_thick if min_horiz_thick is not None else wt) * 0.5)
        if min_horiz_y < float('inf')
        else (rec_min_y + wt * 0.5)
    )
    inner_max_y = (
        (max_horiz_y - (max_horiz_thick if max_horiz_thick is not None else wt) * 0.5)
        if max_horiz_y > -float('inf')
        else (rec_max_y - wt * 0.5)
    )

    inside_size_x = max(0.1, inner_max_x - inner_min_x)
    inside_size_y = max(0.1, inner_max_y - inner_min_y)
    inside_cx = 0.5 * (inner_min_x + inner_max_x)
    inside_cy = 0.5 * (inner_min_y + inner_max_y)

    outer_size_x = max(0.1, rec_max_x - rec_min_x)
    outer_size_y = max(0.1, rec_max_y - rec_min_y)
    outer_cx = 0.5 * (rec_min_x + rec_max_x)
    outer_cy = 0.5 * (rec_min_y + rec_max_y)

    try:
        expected_inside_x = max(0.1, outer_size_x - 2.0 * float(wt))
        expected_inside_y = max(0.1, outer_size_y - 2.0 * float(wt))
        if inside_size_x < expected_inside_x * 0.60:
            inside_size_x = expected_inside_x
            inside_cx = outer_cx
        if inside_size_y < expected_inside_y * 0.60:
            inside_size_y = expected_inside_y
            inside_cy = outer_cy
    except Exception:
        pass

    if FLOOR_MODE == 'inside':
        sel_cx, sel_cy = inside_cx, inside_cy
        sel_sx, sel_sy = inside_size_x, inside_size_y
    elif FLOOR_MODE == 'outer':
        sel_cx, sel_cy = outer_cx, outer_cy
        sel_sx, sel_sy = outer_size_x, outer_size_y
    else:
        area_inside = inside_size_x * inside_size_y
        area_outer = outer_size_x * outer_size_y
        if area_inside <= area_outer:
            sel_cx, sel_cy = outer_cx, outer_cy
            sel_sx, sel_sy = outer_size_x, outer_size_y
        else:
            sel_cx, sel_cy = inside_cx, inside_cy
            sel_sx, sel_sy = inside_size_x, inside_size_y

    try:
        floor_margin = float(pad)
    except Exception:
        floor_margin = 0.5
    sel_sx = max(0.1, sel_sx + 2.0 * floor_margin)
    sel_sy = max(0.1, sel_sy + 2.0 * floor_margin)

    try:
        view_span = max(size_x, size_y) + 2.0 * pad
    except Exception:
        view_span = max(sel_sx, sel_sy)

    cam_required_width = size_x + 2.0 * pad
    cam_required_height = size_y + 2.0 * pad

    sel_sx = max(sel_sx, view_span)
    sel_sy = max(sel_sy, view_span)
    try:
        sel_sx *= float(FLOOR_EXTRA_SCALE)
        sel_sy *= float(FLOOR_EXTRA_SCALE)
    except Exception:
        pass

    inner_margin = 0.1
    inner_sx = max(0.1, inside_size_x + 2.0 * inner_margin)
    inner_sy = max(0.1, inside_size_y + 2.0 * inner_margin)

    # Inner floor that corresponds to the house footprint. This uses the
    # neutral FloorMaterial so it can be re-textured later if needed.
    bpy.ops.mesh.primitive_plane_add(size=1.0, location=(0.0, 0.0, 0.0))
    floor_inner = bpy.context.active_object
    floor_inner.name = "FloorInner"
    floor_inner.scale = (0.5 * inner_sx, 0.5 * inner_sy, 1.0)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

    # Larger ground plane under the house. This acts as an environment base and
    # is intentionally a bit larger than the house footprint (about +30%).
    bpy.ops.mesh.primitive_plane_add(size=1.0, location=(0.0, 0.0, -0.001))
    ground = bpy.context.active_object
    ground.name = "Ground"

    env_scale = 1.3
    try:
        ground_sx = max(0.1, sel_sx * env_scale)
        ground_sy = max(0.1, sel_sy * env_scale)
    except Exception:
        ground_sx = max(0.1, size_x * env_scale)
        ground_sy = max(0.1, size_y * env_scale)
    ground.scale = (0.5 * ground_sx, 0.5 * ground_sy, 1.0)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

    floor_mat = create_floor_material(
        bpy=bpy,
        materials_root=materials_root,
        cinematic=bool(cinematic),
        floor_color=str(floor_color or ''),
    )

    # Apply the neutral floor material only to the inner house floor.
    if floor_inner.data.materials:
        floor_inner.data.materials[0] = floor_mat
    else:
        floor_inner.data.materials.append(floor_mat)

    # Create a dedicated always-dark ground material so the environment base
    # is not affected by floor texture choices.
    try:
        if "GroundMaterial" in bpy.data.materials:
            ground_mat = bpy.data.materials["GroundMaterial"]
        else:
            ground_mat = bpy.data.materials.new("GroundMaterial")
            ground_mat.use_nodes = True
            nodes = ground_mat.node_tree.nodes
            links = ground_mat.node_tree.links
            nodes.clear()
            out = nodes.new('ShaderNodeOutputMaterial')
            bsdf = nodes.new('ShaderNodeBsdfPrincipled')
            links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
            # Very dark, almost-black base for the environment floor.
            bsdf.inputs['Base Color'].default_value = (0.02, 0.02, 0.02, 1.0)
            bsdf.inputs['Roughness'].default_value = 0.95

        if ground.data.materials:
            ground.data.materials[0] = ground_mat
        else:
            ground.data.materials.append(ground_mat)
    except Exception:
        # If anything goes wrong, fall back to the same material as the inner floor.
        if ground.data.materials:
            ground.data.materials[0] = floor_mat
        else:
            ground.data.materials.append(floor_mat)

    try:
        debug_data['floor'] = {
            'mode': FLOOR_MODE,
            'chosen_center': [float(sel_cx), float(sel_cy)],
            'anchored_center': [0.0, 0.0],
            'size': [float(sel_sx), float(sel_sy)],
            'cam_fill_size': [float(cam_required_width), float(cam_required_height)],
            'view_span': float(view_span) if 'view_span' in locals() else None,
            'pad': float(pad) if 'pad' in locals() else None,
            'extra_scale': float(FLOOR_EXTRA_SCALE),
        }
    except Exception:
        pass

    return {
        'cx': cx,
        'cy': cy,
        'size_x': size_x,
        'size_y': size_y,
        'pad': pad,
        'sel_cx': sel_cx,
        'sel_cy': sel_cy,
        'sel_sx': sel_sx,
        'sel_sy': sel_sy,
        'inside_size_x': inside_size_x,
        'inside_size_y': inside_size_y,
        'cam_required_width': cam_required_width,
        'cam_required_height': cam_required_height,
    }
