from __future__ import annotations

import os
import sys
import logging
import math
import json
from pathlib import Path
from typing import Optional
from collections import defaultdict

from floor3d.svg_parser import parse_svg_rects as _floor3d_parse_svg_rects
from floor3d.transforms import SvgDimensions as _SvgDimensions
from floor3d.transforms import svg_rect_to_world as _svg_rect_to_world
from floor3d.lighting import setup_world_background as _setup_world_background
from floor3d.lighting import setup_sun_and_area_lights as _setup_sun_and_area_lights
from floor3d.lighting import configure_render_settings as _configure_render_settings
from floor3d.walkthrough import render_standard_walkthrough as _render_standard_walkthrough
from floor3d.walkthrough import generate_fast_walkthrough as _generate_fast_walkthrough
from floor3d.furniture import create_furniture as _create_furniture
from floor3d.walls_openings import make_wall_with_openings as _make_wall_with_openings
from floor3d.debug_dump import write_debug_json_and_scene_stats as _write_debug_json_and_scene_stats
from floor3d.export import save_scene_and_optional_export as _save_scene_and_optional_export
from floor3d.renders import setup_cameras_and_render_stills as _setup_cameras_and_render_stills
from floor3d.walls_builder import build_walls_section as _build_walls_section
from floor3d.openings_pipeline import run_openings_pipeline as _run_openings_pipeline
from floor3d.flooring import recenter_and_create_floor as _recenter_and_create_floor
from floor3d.materials import create_floor_material as _create_floor_material


logger = logging.getLogger(__name__)

# Wall post-processing controls
# - Dedupe removes near-identical rectangles
# - Merge stitches colinear segments with tiny gaps into longer runs
# Use conservative defaults to avoid losing any legitimate walls.
WALL_POSTPROC_DEDUPE = False
WALL_POSTPROC_MERGE = False
WALL_DEDUPE_TOL_PX = 0.25
WALL_CENTER_TOL_PX = 1.5
WALL_MERGE_GAP_PX = 1.5


def build_scene(
    svg_path: Path,
    out_blend: Path,
    wall_h: float,
    px_to_m: float,
    xy_scale: float,
    door_depth: float,
    window_depth: float,
    door_height: float,
    window_sill: float,
    window_head: float,
    cinematic: bool = False,
    hdri: Optional[str] = "",
    sun_angle: float = 0.8,
    dof_fstop: float = 4.0,
    volumetric: bool = False,
    samples: int = 1024,
    materials_dir: Optional[str] = "",
    mat_style: str = "modern",
    walkthrough: bool = False,
    glb_out: Optional[Path] = None,
    floor_color: str = "",
    wall_color: str = "",
    wall_scale: float = 1.0,
):
    # Debug info
    print("\n=== Starting Scene Build ===")
    print(f"SVG Path: {svg_path}")
    print(f"Output: {out_blend}")
    print(
        f"Wall Height: {wall_h}m, PX to M: {px_to_m}, Door Depth: {door_depth}, Window Depth: {window_depth}"
    )
    print(
        f"[info] Using visual-only openings (no boolean cuts) - doors/windows extend through walls"
    )

    DISABLE_RENDERING = False
    original_disable = DISABLE_RENDERING
    if cinematic:
        DISABLE_RENDERING = False
        print(
            f"[info] CINEMATIC MODE ENABLED - Rendering activated with {samples} samples"
        )
        print(f"[info] CINEMATIC MATERIALS - Dark floor + minimal walls enabled")
        if floor_color or wall_color:
            print(
                f"[info] CUSTOM COLORS - Floor: {floor_color or 'default'}, Wall: {wall_color or 'default'}"
            )
        print(
            f"[debug] DISABLE_RENDERING changed from {original_disable} to {DISABLE_RENDERING}"
        )
    else:
        print(f"[debug] DISABLE_RENDERING remains {DISABLE_RENDERING} (cinematic={cinematic})")

    try:
        import bpy
        import time

        def setup_debug_material(name, color, use_nodes=False):
            """Create a debug material with the specified color"""
            mat = bpy.data.materials.new(name=name)
            mat.diffuse_color = color
            if use_nodes and hasattr(bpy.context.scene.render, 'use_shading_nodes'):
                mat.use_nodes = True
                nodes = mat.node_tree.nodes
                nodes.clear()
                bsdf = nodes.new('ShaderNodeBsdfPrincipled')
                bsdf.inputs[0].default_value = color
                output = nodes.new('NodeOutputMaterial')
                mat.node_tree.links.new(bsdf.outputs[0], output.inputs[0])
            return mat

        def create_debug_cube(location, size=0.1, color=(1, 0, 0, 1)):
            """Create a small colored cube for debugging"""
            try:
                if not ENABLE_DEBUG_GEOMETRY:
                    return None
            except NameError:
                return None
            bpy.ops.mesh.primitive_cube_add(size=1, location=location)
            cube = bpy.context.active_object
            cube.scale = (size, size, size)
            mat = setup_debug_material("DebugCube", color)
            if cube.data.materials:
                cube.data.materials[0] = mat
            else:
                cube.data.materials.append(mat)
            return cube

        start_time = time.time()
    except Exception as e:
        raise RuntimeError(f"Failed to import Blender modules: {e}")

    print("\n[1/6] Setting up scene...")
    bpy.ops.wm.read_homefile(use_empty=True)

    debug_coll = bpy.data.collections.new("Debug")
    bpy.context.scene.collection.children.link(debug_coll)

    debug_mats = {
        'wall': setup_debug_material("DebugWall", (0.8, 0.8, 0.8, 1.0)),
        'door': setup_debug_material("DebugDoor", (0.2, 0.8, 0.2, 0.7)),
        'window': setup_debug_material("DebugWindow", (0.2, 0.6, 0.8, 0.5)),
        'error': setup_debug_material("DebugError", (1.0, 0.0, 0.0, 0.8)),
    }

    print("\n[2/6] Parsing SVG...")
    svg_w, svg_h, walls, doors, windows, furniture = _floor3d_parse_svg_rects(
        svg_path,
        logger=logger,
        wall_postproc_dedupe=WALL_POSTPROC_DEDUPE,
        wall_postproc_merge=WALL_POSTPROC_MERGE,
        wall_center_tol_px=WALL_CENTER_TOL_PX,
        wall_merge_gap_px=WALL_MERGE_GAP_PX,
    )

    svg_dims = _SvgDimensions(width_px=float(svg_w or 2000.0), height_px=float(svg_h or 2000.0))

    print(
        f"Found: {len(walls)} walls, {len(doors)} doors, {len(windows)} windows, {len(furniture)} furniture"
    )

    total_rects = len(walls) + len(doors) + len(windows)
    if total_rects > 0:
        print(
            f"[info] Outlier debugging enabled - watch for large coordinate/size warnings"
        )
        print(
            f"[info] Debug thresholds: SVG >5k px, world >500m - only extreme outliers (>20k px, >2km) are skipped"
        )

    if len(walls) == 0:
        print("[ERROR] No walls found! This suggests an SVG parsing issue.")
        print("Checking SVG structure...")
        try:
            import xml.etree.ElementTree as ET

            tree = ET.parse(str(svg_path))
            root = tree.getroot()
            wall_groups = root.findall(".//{*}g[@id='wall']")
            print(f"Found {len(wall_groups)} wall groups in SVG")
            if wall_groups:
                wall_rects = wall_groups[0].findall(".//{*}rect")
                print(f"Found {len(wall_rects)} rect elements in first wall group")
                for i, rect in enumerate(wall_rects[:5]):
                    print(
                        f"  Wall rect {i}: id={rect.get('id')}, x={rect.get('x')}, y={rect.get('y')}, w={rect.get('width')}, h={rect.get('height')}"
                    )
        except Exception as e:
            print(f"Debug parsing failed: {e}")
    else:
        print(f"Wall parsing successful. First few walls:")
        for i, wall in enumerate(walls[:3]):
            print(
                f"  Wall {i}: {wall['id']} at ({wall['x']:.1f},{wall['y']:.1f}) size {wall['w']:.1f}x{wall['h']:.1f}px"
            )

    parsed_wall_ids = [str(w.get('id')) for w in walls]
    parsed_walls_list = [
        {
            'id': str(w.get('id')),
            'x': float(w.get('x', 0.0)),
            'y': float(w.get('y', 0.0)),
            'w': float(w.get('w', 0.0)),
            'h': float(w.get('h', 0.0)),
            'original_w': float(w.get('original_w', w.get('w', 0.0))),
            'original_h': float(w.get('original_h', w.get('h', 0.0))),
            'is_horizontal': bool(w.get('is_horizontal', True)),
        }
        for w in walls
    ]
    debug_data = {
        'svg_path': str(svg_path),
        'out_blend': str(out_blend),
        'px_to_m': px_to_m,
        'wall_h': wall_h,
        'door_height': door_height,
        'window_sill': window_sill,
        'window_head': window_head,
        'counts': {'walls': len(walls), 'doors': len(doors), 'windows': len(windows)},
        'parsed_wall_ids': parsed_wall_ids,
        'parsed_walls': parsed_walls_list,
        'walls': [],
        'openings': [],
        'doors': [],
        'skipped_walls': [],
        'furniture': [],
    }

    if not walls:
        print(f"[error] No valid wall rectangles found in {svg_path}")
        create_debug_cube((0, 0, 0), size=1.0, color=(1, 0, 0, 1))
        return

    scene = bpy.context.scene
    scene.unit_settings.system = 'METRIC'
    scene.unit_settings.scale_length = 1.0

    if px_to_m is None or px_to_m <= 0:
        import statistics

        thickness_px = []
        for w in walls:
            thickness_px.append(min(float(w['w']), float(w['h'])))
        if thickness_px:
            median_t = max(1.0, statistics.median(thickness_px))
            target_m = 0.20
            px_to_m = target_m / median_t
            print(
                f"[info] Auto px_to_m computed: {px_to_m:.6f} (median wall px={median_t:.2f} -> {target_m} m)"
            )
        else:
            px_to_m = 0.01

    MAX_PX_TO_M = 0.05
    MIN_PX_TO_M = 0.001
    if px_to_m > MAX_PX_TO_M:
        print(
            f"[warn] px_to_m {px_to_m:.6f} clamped to {MAX_PX_TO_M} to avoid giant scene"
        )
        px_to_m = MAX_PX_TO_M
    elif px_to_m < MIN_PX_TO_M:
        print(
            f"[warn] px_to_m {px_to_m:.6f} clamped to {MIN_PX_TO_M} to avoid tiny scene"
        )
        px_to_m = MIN_PX_TO_M

    _requested_wall_h = wall_h

    try:
        all_x = [float(w.get('x', 0)) + float(w.get('w', 0)) / 2 for w in walls]
        all_y = [float(w.get('y', 0)) + float(w.get('h', 0)) / 2 for w in walls]
        footprint_w_px = max(all_x) - min(all_x) if all_x else 500
        footprint_h_px = max(all_y) - min(all_y) if all_y else 500
        footprint_w_m = footprint_w_px * px_to_m
        footprint_h_m = footprint_h_px * px_to_m
        footprint_diag = (footprint_w_m**2 + footprint_h_m**2) ** 0.5
        if footprint_diag < 15:
            smart_wall_h = 2.4
        elif footprint_diag < 25:
            smart_wall_h = 2.5
        else:
            smart_wall_h = 2.6
        if abs(_requested_wall_h - 3.0) < 0.01:
            wall_h = smart_wall_h
            print(
                f"[info] Smart wall height: {wall_h:.1f}m (footprint diagonal ~{footprint_diag:.1f}m)"
            )
    except Exception as e:
        print(f"[warn] Smart wall height failed: {e}")

    if wall_scale != 1.0:
        before = wall_h
        wall_h = wall_h * wall_scale
        print(f"[info] Wall height scaled by {wall_scale:.2f}: {before:.2f}m -> {wall_h:.2f}m")

    MAX_WALL_H = 3.2
    MIN_WALL_H = 2.0
    if wall_h > MAX_WALL_H:
        print(f"[warn] wall_h {wall_h:.2f}m clamped to {MAX_WALL_H}m to avoid giant walls")
        wall_h = MAX_WALL_H
    elif wall_h < MIN_WALL_H:
        print(f"[warn] wall_h {wall_h:.2f}m clamped to {MIN_WALL_H}m")
        wall_h = MIN_WALL_H

    ENABLE_DEBUG_GEOMETRY = False
    try:
        ENABLE_DEBUG_GEOMETRY = str(
            os.getenv("ENABLE_DEBUG_GEOMETRY", ENABLE_DEBUG_GEOMETRY)
        ).lower() in ("1", "true", "yes")
    except Exception:
        pass

    DOOR_DEBUG = ENABLE_DEBUG_GEOMETRY
    try:
        DOOR_DEBUG = str(os.getenv("DOOR_DEBUG", DOOR_DEBUG)).lower() in ("1", "true", "yes")
    except Exception:
        pass

    FURNITURE_DEBUG = ENABLE_DEBUG_GEOMETRY
    try:
        FURNITURE_DEBUG = str(os.getenv("FURNITURE_DEBUG", FURNITURE_DEBUG)).lower() in (
            "1",
            "true",
            "yes",
        )
    except Exception:
        pass

    CREATE_GLASS_PANES = True

    def get_or_create_collection(name: str):
        coll = bpy.data.collections.get(name)
        if not coll:
            coll = bpy.data.collections.new(name)
            bpy.context.scene.collection.children.link(coll)
        return coll

    coll_walls = get_or_create_collection("Walls")
    coll_doors = get_or_create_collection("Doors")
    coll_windows = get_or_create_collection("Windows")
    coll_openings = get_or_create_collection("Openings")
    coll_lights = get_or_create_collection("Lights")
    coll_cameras = get_or_create_collection("Cameras")

    for _coll in (coll_walls, coll_doors, coll_windows, coll_openings, coll_lights, coll_cameras):
        try:
            _coll.hide_viewport = False
        except Exception:
            pass
        try:
            _coll.hide_render = False
        except Exception:
            pass

    def svg_rect_to_world(rect, flip_y=True, center_scene=False):
        return _svg_rect_to_world(
            x_px=float(rect.get("x", 0.0)),
            y_px=float(rect.get("y", 0.0)),
            w_px=float(rect.get("w", 0.0)),
            h_px=float(rect.get("h", 0.0)),
            svg_dims=svg_dims,
            px_to_m=px_to_m,
            xy_scale=float(xy_scale),
            flip_y=bool(flip_y),
            center_scene=bool(center_scene),
        )

    def make_box(name: str, x: float, y: float, sx: float, sy: float, h: float):
        logger.info(
            f"Creating box '{name}': pos=({x:.3f}, {y:.3f}), size=({sx:.3f}, {sy:.3f}, {h:.3f})m"
        )

        min_dim = 0.001
        sx = max(sx, min_dim)
        sy = max(sy, min_dim)
        h = max(h, min_dim)

        mesh = bpy.data.meshes.new(name=name)

        sx2, sy2, h2 = sx / 2, sy / 2, h / 2

        LEGACY_MODE = False
        if 'LEGACY_MODE' in globals() and LEGACY_MODE:
            verts = [
                (x - sx2, y - sy2, 0.0),
                (x + sx2, y - sy2, 0.0),
                (x - sx2, y + sy2, 0.0),
                (x + sx2, y + sy2, 0.0),
                (x - sx2, y - sy2, h),
                (x + sx2, y - sy2, h),
                (x - sx2, y + sy2, h),
                (x + sx2, y + sy2, h),
            ]
            faces = [(0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4), (2, 3, 7, 6), (0, 2, 6, 4), (1, 3, 7, 5)]
            mesh.from_pydata(verts, [], faces)
            mesh.update(calc_edges=True)
            obj = bpy.data.objects.new(name, mesh)
        else:
            verts = [
                (-sx2, -sy2, -h2),
                (sx2, -sy2, -h2),
                (-sx2, sy2, -h2),
                (sx2, sy2, -h2),
                (-sx2, -sy2, h2),
                (sx2, -sy2, h2),
                (-sx2, sy2, h2),
                (sx2, sy2, h2),
            ]
            faces = [(0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4), (2, 3, 7, 6), (0, 2, 6, 4), (1, 3, 7, 5)]
            mesh.from_pydata(verts, [], faces)
            mesh.update(calc_edges=True)
            obj = bpy.data.objects.new(name, mesh)
            obj.location = (x, y, h2)

        obj['original_name'] = name
        obj['position'] = (x, y, h / 2)
        obj['dimensions'] = (sx, sy, h)

        return obj

    def _aim_at(obj, target_xyz):
        try:
            from mathutils import Vector

            tgt = Vector((float(target_xyz[0]), float(target_xyz[1]), float(target_xyz[2])))
            direction = tgt - obj.location
            if direction.length == 0:
                return
            quat = direction.normalized().to_track_quat('-Z', 'Y')
            obj.rotation_euler = quat.to_euler()
        except Exception:
            pass

    make_wall_with_openings = _make_wall_with_openings

    _wall_section = _build_walls_section(
        bpy=bpy,
        logger=logger,
        walls=walls,
        px_to_m=px_to_m,
        xy_scale=xy_scale,
        svg_h=svg_h,
        wall_h=wall_h,
        materials_dir=materials_dir,
        mat_style=mat_style,
        cinematic=cinematic,
        wall_color=wall_color,
        coll_lights=coll_lights,
        window_sill=window_sill,
        ENABLE_DEBUG_GEOMETRY=ENABLE_DEBUG_GEOMETRY,
        create_debug_cube=create_debug_cube,
        make_box=make_box,
        make_wall_with_openings=make_wall_with_openings,
        debug_data=debug_data,
    )

    USE_DIRECT_OPENINGS = _wall_section['USE_DIRECT_OPENINGS']
    wall_objs = _wall_section['wall_objs']
    walls_coll = _wall_section['walls_coll']
    debug_coll = _wall_section['debug_coll']
    wall_thickness_m = _wall_section['wall_thickness_m']
    door_default_len = _wall_section['door_default_len']
    window_default_len = _wall_section['window_default_len']
    open_length_margin = _wall_section['open_length_margin']
    open_thickness_margin = _wall_section['open_thickness_margin']
    z_cut_margin = _wall_section['z_cut_margin']
    SAFE_END_MARGIN = _wall_section['SAFE_END_MARGIN']
    LEGACY_MODE = _wall_section['LEGACY_MODE']
    APPLY_BOOLEANS = _wall_section['APPLY_BOOLEANS']
    CUT_OPENINGS = _wall_section['CUT_OPENINGS']
    CREATE_PLAN_GAP = _wall_section['CREATE_PLAN_GAP']
    use_opening_overlays = _wall_section['use_opening_overlays']
    materials_root = _wall_section['materials_root']
    wall_material = _wall_section['wall_material']
    svg_height = _wall_section['svg_height']
    xy_scale = _wall_section['xy_scale']

    from mathutils import Vector, Matrix

    wall_objs, opening_objs = _run_openings_pipeline(
        bpy=bpy,
        math=math,
        logger=logger,
        Vector=Vector,
        Matrix=Matrix,
        doors=doors,
        windows=windows,
        px_to_m=px_to_m,
        xy_scale=xy_scale,
        svg_height=svg_height,
        wall_h=wall_h,
        door_default_len=door_default_len,
        window_default_len=window_default_len,
        open_length_margin=open_length_margin,
        open_thickness_margin=open_thickness_margin,
        wall_thickness_m=wall_thickness_m,
        door_depth=door_depth,
        door_height=door_height,
        window_depth=window_depth,
        window_sill=window_sill,
        window_head=window_head,
        fit_gap_window=_wall_section['fit_gap_window'],
        seat_sign_window=_wall_section['seat_sign_window'],
        cinematic=bool(cinematic),
        wall_objs=wall_objs,
        make_box=make_box,
        make_wall_with_openings=make_wall_with_openings,
        walls_coll=walls_coll,
        wall_material=wall_material,
        coll_openings=coll_openings,
        coll_doors=coll_doors,
        coll_windows=coll_windows,
        coll_lights=coll_lights,
        debug_coll=debug_coll,
        debug_data=debug_data,
        DOOR_DEBUG=DOOR_DEBUG,
        ENABLE_DEBUG_GEOMETRY=ENABLE_DEBUG_GEOMETRY,
        materials_root=materials_root,
        CUT_OPENINGS=CUT_OPENINGS,
        APPLY_BOOLEANS=APPLY_BOOLEANS,
        LEGACY_MODE=LEGACY_MODE,
        USE_ALIGN_VISUALS=_wall_section['USE_ALIGN_VISUALS'],
        SAFE_END_MARGIN=SAFE_END_MARGIN,
        z_cut_margin=z_cut_margin,
        CREATE_PLAN_GAP=CREATE_PLAN_GAP,
        use_opening_overlays=use_opening_overlays,
        script_dir=Path(__file__).resolve().parent,
        USE_DIRECT_OPENINGS=bool(USE_DIRECT_OPENINGS),
    )

    _flooring = _recenter_and_create_floor(
        bpy=bpy,
        Vector=Vector,
        wall_objs=wall_objs,
        coll_doors=coll_doors,
        coll_windows=coll_windows,
        coll_lights=coll_lights,
        coll_openings=coll_openings,
        debug_coll=debug_coll,
        wall_thickness_m=float(wall_thickness_m),
        FLOOR_MODE=str(_wall_section['FLOOR_MODE']),
        FLOOR_EXTRA_SCALE=float(_wall_section['FLOOR_EXTRA_SCALE']),
        materials_root=materials_root,
        create_floor_material=_create_floor_material,
        cinematic=bool(cinematic),
        floor_color=str(floor_color or ''),
        debug_data=debug_data,
    )
    size_x = _flooring.get('size_x', 0.0)
    size_y = _flooring.get('size_y', 0.0)
    pad = _flooring.get('pad', 0.0)
    sel_sx = _flooring.get('sel_sx', 0.0)
    sel_sy = _flooring.get('sel_sy', 0.0)

    _setup_world_background(
        bpy=bpy,
        cinematic=cinematic,
        hdri=hdri,
        volumetric=volumetric,
        script_path=__file__,
        logger=logger,
    )

    _setup_sun_and_area_lights(
        bpy=bpy,
        math=math,
        coll_lights=coll_lights,
        wall_h=wall_h,
        cinematic=cinematic,
        sun_angle=sun_angle,
        size_x=size_x,
        size_y=size_y,
        aim_at=_aim_at,
    )

    cam_obj, cam_data = _setup_cameras_and_render_stills(
        bpy=bpy,
        math=math,
        out_blend=out_blend,
        wall_h=float(wall_h),
        sel_sx=float(sel_sx),
        sel_sy=float(sel_sy),
        size_x=float(size_x),
        size_y=float(size_y),
        pad=float(pad),
        window_sill=float(window_sill),
        cinematic=bool(cinematic),
        dof_fstop=float(dof_fstop),
        samples=int(samples),
        coll_cameras=coll_cameras,
        aim_at=_aim_at,
        configure_render_settings=_configure_render_settings,
        render_standard_walkthrough=_render_standard_walkthrough,
        walkthrough=bool(walkthrough),
        disable_rendering=bool(DISABLE_RENDERING),
    )

    if cinematic:
        try:
            for wall in walls_coll.objects:
                try:
                    bev = wall.modifiers.new(name='BevelEdges', type='BEVEL')
                    bev.width = 0.005
                    bev.segments = 2
                    bev.limit_method = 'ANGLE'
                except Exception:
                    continue
        except Exception:
            pass

    furniture_coll = _create_furniture(
        furniture=furniture,
        svg_rect_to_world=svg_rect_to_world,
        make_box=make_box,
        debug_data=debug_data,
        script_dir=Path(__file__).parent,
        cx=_flooring.get('cx', None),
        cy=_flooring.get('cy', None),
        FURNITURE_DEBUG=bool(FURNITURE_DEBUG),
    )

    _write_debug_json_and_scene_stats(
        out_blend=out_blend,
        debug_data=debug_data,
        coll_walls=coll_walls,
        coll_doors=coll_doors,
        coll_windows=coll_windows,
        svg_path=svg_path,
        wall_objs=wall_objs,
        doors=doors,
        windows=windows,
        wall_h=float(wall_h),
        px_to_m=float(px_to_m),
    )

    try:
        debug_path = _save_scene_and_optional_export(
            out_blend=out_blend,
            cam_obj=cam_obj,
            walkthrough=bool(walkthrough),
            generate_fast_walkthrough=_generate_fast_walkthrough,
            glb_out=glb_out,
            save_debug_blend=bool(
                'SAVE_DEBUG_BLEND' in globals() and globals().get('SAVE_DEBUG_BLEND')
            ),
        )

        elapsed = time.time() - start_time
        print(f"\n=== Build Complete ===")
        print(f"Scene saved to: {out_blend}")
        print(f"Debug version: {debug_path}")
        if glb_out:
            print(f"glTF saved to: {glb_out}")
        print(f"Total time: {elapsed:.2f} seconds")

    except Exception as e:
        print(f"[error] Failed to save scene: {e}")
