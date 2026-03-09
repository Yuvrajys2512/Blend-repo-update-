from __future__ import annotations

from pathlib import Path
from typing import Optional


def run_openings_pipeline(
    *,
    bpy,
    math,
    logger,
    Vector,
    Matrix,
    doors,
    windows,
    px_to_m: float,
    xy_scale: float,
    svg_height: float,
    wall_h: float,
    door_default_len: float,
    window_default_len: float,
    open_length_margin: float,
    open_thickness_margin: float,
    wall_thickness_m: float,
    door_depth: float,
    door_height: float,
    window_depth: float,
    window_sill: float,
    window_head: float,
    fit_gap_window: float,
    seat_sign_window: float,
    cinematic: bool,
    wall_objs,
    make_box,
    make_wall_with_openings,
    walls_coll,
    wall_material,
    coll_openings,
    coll_doors,
    coll_windows,
    coll_lights,
    debug_coll,
    debug_data: dict,
    DOOR_DEBUG: bool,
    ENABLE_DEBUG_GEOMETRY: bool,
    materials_root,
    CUT_OPENINGS: bool,
    APPLY_BOOLEANS: bool,
    LEGACY_MODE: bool,
    USE_ALIGN_VISUALS: bool,
    SAFE_END_MARGIN: float,
    z_cut_margin: float,
    CREATE_PLAN_GAP: bool,
    use_opening_overlays: bool,
    script_dir: Path,
    USE_DIRECT_OPENINGS: bool,
):
    opening_objs = []

    def add_opening(
        rect,
        role_prefix: str,
        z_bottom: float,
        z_top: float,
        plane_margin_x: float = 0.01,
        plane_margin_y: float = 0.0,
        z_margin: float = 0.01,
    ):
        if not isinstance(rect, dict):
            return None
        from .openings_common import add_opening as _add_opening_common

        return _add_opening_common(
            rect=rect,
            role_prefix=role_prefix,
            z_bottom=z_bottom,
            z_top=z_top,
            plane_margin_x=plane_margin_x,
            plane_margin_y=plane_margin_y,
            z_margin=z_margin,
            px_to_m=px_to_m,
            xy_scale=xy_scale,
            svg_height=svg_height,
            wall_thickness_m=wall_thickness_m,
            open_thickness_margin=open_thickness_margin,
            door_default_len=door_default_len,
            window_default_len=window_default_len,
            wall_objs=wall_objs,
            make_box=make_box,
            coll_openings=coll_openings,
            opening_objs=opening_objs,
            Vector=Vector,
            logger=logger,
        )

    _script_dir = Path(script_dir)

    def _place_asset_instance(
        kind: str,
        name: str,
        target_xy: tuple[float, float],
        z_bottom: float,
        desired_len: float,
        desired_thickness: float,
        desired_height: float,
        rot_z: float,
        open_id: Optional[str] = None,
        seat_offset: float = 0.0,
        z_align: str = 'bottom',
    ):
        from .assets import place_asset_instance as _place_asset_instance_impl

        return _place_asset_instance_impl(
            kind,
            name,
            target_xy,
            z_bottom,
            desired_len,
            desired_thickness,
            desired_height,
            rot_z,
            bpy=bpy,
            Vector=Vector,
            Matrix=Matrix,
            script_dir=_script_dir,
            open_id=open_id,
            seat_offset=seat_offset,
            z_align=z_align,
        )

    from .materials import ensure_door_material as _ensure_door_material
    from .materials import ensure_window_material as _ensure_window_material
    from .materials import ensure_debug_material as _ensure_debug_material

    _ensure_door_material(bpy=bpy, materials_root=materials_root)
    _ensure_window_material(bpy=bpy)
    _ensure_debug_material(bpy=bpy)

    from .doors import create_doors as _create_doors

    _create_doors(
        bpy=bpy,
        math=math,
        logger=logger,
        doors=doors,
        px_to_m=px_to_m,
        xy_scale=xy_scale,
        svg_height=svg_height,
        wall_h=wall_h,
        door_default_len=door_default_len,
        open_length_margin=open_length_margin,
        door_depth=door_depth,
        door_height=door_height,
        wall_thickness_m=wall_thickness_m,
        add_opening=add_opening,
        place_asset_instance=_place_asset_instance,
        coll_doors=coll_doors,
        ENABLE_DEBUG_GEOMETRY=ENABLE_DEBUG_GEOMETRY,
        debug_coll=debug_coll,
        debug_data=debug_data,
        DOOR_DEBUG=DOOR_DEBUG,
    )

    from .windows import create_windows as _create_windows

    _create_windows(
        bpy=bpy,
        math=math,
        logger=logger,
        windows=windows,
        px_to_m=px_to_m,
        xy_scale=xy_scale,
        svg_height=svg_height,
        wall_h=wall_h,
        window_sill=window_sill,
        window_head=window_head,
        window_default_len=window_default_len,
        open_length_margin=open_length_margin,
        window_depth=window_depth,
        wall_thickness_m=wall_thickness_m,
        fit_gap_window=fit_gap_window,
        seat_sign_window=seat_sign_window,
        cinematic=cinematic,
        add_opening=add_opening,
        place_asset_instance=_place_asset_instance,
        coll_windows=coll_windows,
        coll_lights=coll_lights,
        ENABLE_DEBUG_GEOMETRY=ENABLE_DEBUG_GEOMETRY,
        debug_coll=debug_coll,
    )

    from .openings_visual import apply_direct_openings as _apply_direct_openings
    from .openings_boolean import apply_boolean_openings as _apply_boolean_openings

    if USE_DIRECT_OPENINGS and opening_objs:
        logger.info("[openings] Rebuilding wall meshes with direct openings...")
        wall_objs, opening_objs = _apply_direct_openings(
            bpy=bpy,
            Vector=Vector,
            wall_objs=wall_objs,
            opening_objs=opening_objs,
            make_wall_with_openings=make_wall_with_openings,
            make_box=make_box,
            walls_coll=walls_coll,
            wall_material=wall_material,
            logger=logger,
            wall_h=wall_h,
        )

    def aabb_xy_world(obj):
        xs, ys = [], []
        for v in obj.bound_box:
            co = obj.matrix_world @ Vector((v[0], v[1], v[2]))
            xs.append(co.x)
            ys.append(co.y)
        return min(xs), min(ys), max(xs), max(ys)

    def aabb_intersects(a, b):
        ax1, ay1, ax2, ay2 = a
        bx1, by1, bx2, by2 = b
        return (ax1 <= bx2) and (ax2 >= bx1) and (ay1 <= by2) and (ay2 >= by1)

    _apply_boolean_openings(
        bpy=bpy,
        Vector=Vector,
        wall_objs=wall_objs,
        opening_objs=opening_objs,
        coll_openings=coll_openings,
        coll_doors=coll_doors,
        coll_windows=coll_windows,
        make_box=make_box,
        logger=logger,
        debug_data=debug_data,
        CUT_OPENINGS=CUT_OPENINGS,
        APPLY_BOOLEANS=APPLY_BOOLEANS,
        LEGACY_MODE=LEGACY_MODE,
        USE_ALIGN_VISUALS=USE_ALIGN_VISUALS,
        SAFE_END_MARGIN=SAFE_END_MARGIN,
        open_length_margin=open_length_margin,
        open_thickness_margin=open_thickness_margin,
        z_cut_margin=z_cut_margin,
        door_height=door_height,
        window_sill=window_sill,
        window_head=window_head,
        CREATE_PLAN_GAP=CREATE_PLAN_GAP,
        use_opening_overlays=use_opening_overlays,
        wall_h=wall_h,
    )

    mat = bpy.data.materials.new(name="WallMat")
    mat.diffuse_color = (0.8, 0.8, 0.8, 1.0)
    for _wall in wall_objs:
        if _wall.data.materials:
            _wall.data.materials[0] = mat
        else:
            _wall.data.materials.append(mat)

    for _wall in wall_objs:
        bpy.ops.object.select_all(action='DESELECT')
        _wall.select_set(True)
        bpy.context.view_layer.objects.active = _wall
        try:
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_all(action='SELECT')
            try:
                bpy.ops.mesh.remove_doubles(threshold=0.0001)
            except Exception:
                bpy.ops.mesh.merge_by_distance(distance=0.0001)
            bpy.ops.mesh.normals_make_consistent(inside=False)
        finally:
            bpy.ops.object.mode_set(mode='OBJECT')

    return wall_objs, opening_objs
