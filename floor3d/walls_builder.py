from __future__ import annotations

import os
import math
from collections import defaultdict

from .openings_mode import resolve_openings_flags as _resolve_openings_flags
from .materials import init_materials_root as _init_materials_root
from .materials import ensure_wall_material as _ensure_wall_material


def build_walls_section(
    *,
    bpy,
    logger,
    walls,
    px_to_m: float,
    xy_scale,
    svg_h,
    wall_h: float,
    materials_dir,
    mat_style,
    cinematic,
    wall_color,
    coll_lights,
    window_sill: float,
    ENABLE_DEBUG_GEOMETRY: bool,
    create_debug_cube,
    make_box,
    make_wall_with_openings,
    debug_data: dict,
):
    USE_DIRECT_OPENINGS = True
    try:
        _om = str(os.getenv("OPENINGS_MODE", "")).strip().lower()
    except Exception:
        _om = ""
    if _om in ("boolean", "bool", "b"):
        USE_DIRECT_OPENINGS = False
    try:
        USE_DIRECT_OPENINGS = str(
            os.getenv("USE_DIRECT_OPENINGS", USE_DIRECT_OPENINGS)
        ).lower() in ("1", "true", "yes")
    except Exception:
        pass

    logger.info("\n[3/6] Creating walls...")
    wall_objs = []
    skipped_walls = 0

    bpy.ops.object.select_all(action='DESELECT')
    for obj in bpy.data.objects:
        if obj.name.startswith(
            (
                'wall_',
                'Label_',
                'debug_',
                'grid',
                'Door_',
                'door_',
                'Window_',
                'window_',
                'Openings',
            )
        ):
            obj.select_set(True)
    bpy.ops.object.delete()

    for mesh in bpy.data.meshes:
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)

    def get_or_create_collection(name, parent=None):
        if name in bpy.data.collections:
            return bpy.data.collections[name]
        coll = bpy.data.collections.new(name)
        (parent or bpy.context.scene.collection).children.link(coll)
        return coll

    walls_coll = get_or_create_collection("Walls")
    debug_coll = get_or_create_collection("Debug")

    bpy.ops.object.select_all(action='DESELECT')
    for obj in bpy.data.objects:
        if obj.name.startswith(
            (
                'wall_',
                'Label_',
                'debug_',
                'grid',
                'Door_',
                'door_',
                'Window_',
                'window_',
                'Openings',
            )
        ):
            obj.select_set(True)
    bpy.ops.object.delete()

    if ENABLE_DEBUG_GEOMETRY:
        bpy.ops.mesh.primitive_grid_add(
            x_subdivisions=20,
            y_subdivisions=20,
            size=20,
            enter_editmode=False,
            location=(10, 10, 0),
        )
        grid = bpy.context.active_object
        grid.name = "debug_grid"
        grid.display_type = 'WIRE'
        grid.hide_render = True
        try:
            grid.hide_set(True)
            grid.hide_viewport = True
        except Exception:
            pass

    try:
        for _obj in list(coll_lights.objects):
            if getattr(_obj, 'type', None) == 'LIGHT' and _obj.name.startswith('WinFill_'):
                try:
                    from mathutils import Vector

                    tgt = Vector((0.0, 0.0, max(window_sill + 1.0, wall_h * 0.6)))
                    direction = tgt - _obj.location
                    if direction.length != 0:
                        quat = direction.normalized().to_track_quat('-Z', 'Y')
                        _obj.rotation_euler = quat.to_euler()
                except Exception:
                    pass
    except Exception:
        pass

    if ENABLE_DEBUG_GEOMETRY:
        try:
            debug_coll.objects.link(grid)
            if grid.name in bpy.context.collection.objects:
                bpy.context.collection.objects.unlink(grid)
        except Exception:
            pass

    if walls:
        widths = []
        heights = []
        for w in walls:
            widths.append(w['w'])
            heights.append(w['h'])

        thickness_counts = defaultdict(int)
        for w in walls:
            thickness = min(w['w'], w['h'])
            thickness_counts[round(thickness, 1)] += 1

        min_valid_thickness = 5.0
        valid_thicknesses = {k: v for k, v in thickness_counts.items() if k >= min_valid_thickness}

        if valid_thicknesses:
            common_thickness = max(valid_thicknesses.items(), key=lambda x: x[1])[0]
            logger.info(f"Most common wall thickness: {common_thickness:.1f}px")
        else:
            common_thickness = max(
                min_valid_thickness, min(thickness_counts.keys(), default=min_valid_thickness)
            )
            logger.warning(f"No valid wall thickness found, using: {common_thickness:.1f}px")

        logger.info(
            f"Wall dimensions - Width: min={min(widths):.1f}, max={max(widths):.1f}, avg={sum(widths)/len(widths):.1f}"
        )
        logger.info(
            f"Wall dimensions - Height: min={min(heights):.1f}, max={max(heights):.1f}, avg={sum(heights)/len(heights):.1f}"
        )

        logger.debug("\nWall thickness distribution:")
        for thick, count in sorted(thickness_counts.items()):
            logger.debug(f"  {thick:5.1f}px: {'*' * count} ({count})")

    fixed_wall_thickness = common_thickness if 'common_thickness' in locals() else 10.0
    wall_thickness_m = fixed_wall_thickness * px_to_m

    min_wall_thickness_m = 0.20
    if wall_thickness_m < min_wall_thickness_m:
        print(
            f"[debug] Increasing wall thickness from {wall_thickness_m:.3f}m to {min_wall_thickness_m:.3f}m for visibility"
        )
        wall_thickness_m = min_wall_thickness_m

    door_default_len = 0.90
    door_min_len = 0.70
    window_default_len = 1.20
    window_min_len = 0.50
    fit_gap_window = 0.01
    fit_gap_door = 0.002
    seat_sign_window = 1.0
    seat_sign_door = 1.0
    open_length_margin = 0.005
    open_thickness_margin = 0.005
    z_cut_margin = 0.001
    SAFE_END_MARGIN = 0.05
    LEGACY_MODE = False
    APPLY_BOOLEANS = False
    CUT_OPENINGS = False
    CREATE_PLAN_GAP = True
    CREATE_OPENING_OVERLAYS = False
    USE_ALIGN_VISUALS = False

    CUT_OPENINGS, APPLY_BOOLEANS = _resolve_openings_flags(
        default_cut_openings=CUT_OPENINGS,
        default_apply_booleans=APPLY_BOOLEANS,
        use_direct_openings=USE_DIRECT_OPENINGS,
    )
    try:
        SAFE_END_MARGIN = float(os.getenv("SAFE_END_MARGIN", SAFE_END_MARGIN))
    except Exception:
        pass

    FLOOR_MODE = 'outer'
    FLOOR_EXTRA_SCALE = 1.05
    DOOR_VIS_THICKNESS_MIN = 0.15
    DOOR_VIS_CLEARANCE = 0.005
    DOOR_VIS_OUTSET = 0.02

    use_opening_overlays = CREATE_OPENING_OVERLAYS and (not cinematic)

    materials_root = _init_materials_root(materials_dir=materials_dir)
    wall_material = _ensure_wall_material(
        bpy=bpy,
        materials_root=materials_root,
        mat_style=mat_style,
        cinematic=bool(cinematic),
        wall_color=str(wall_color or ''),
    )

    try:
        svg_height = float(svg_h)
    except Exception:
        svg_height = None
    if not svg_height or not math.isfinite(svg_height):
        svg_height = 1000.0
        if walls:
            try:
                first_wall = walls[0]
                svg_height = max(
                    svg_height,
                    float(first_wall.get('y', 0.0)) + float(first_wall.get('h', 0.0)) * 2.0,
                )
            except Exception:
                pass
    logger.info(f"SVG height: {svg_height:.1f} px")

    try:
        xy_scale = float(xy_scale)
    except Exception:
        xy_scale = 1.0
    if not math.isfinite(xy_scale) or xy_scale <= 0.0:
        xy_scale = 1.0

    for i, wall in enumerate(walls):
        if i >= 100:
            logger.warning("Reached maximum number of walls (100), stopping...")
            break

        try:
            x, y = wall['x'], wall['y']
            w, h = wall['w'], wall['h']
            wall_svg_id = wall.get('id', f'wall_{i}')

            if i < 35:
                logger.info(
                    f"Processing wall {i}: {wall_svg_id} at ({x:.1f},{y:.1f}) {w:.1f}x{h:.1f}px"
                )
            is_horizontal = wall['is_horizontal']

            logger.debug(
                f"\nWall {i}: {w:.1f}x{h:.1f} at ({x:.1f}, {y:.1f}) - {'Horizontal' if is_horizontal else 'Vertical'}"
            )

            min_wall_thickness = 1.0
            min_wall_length = 1.0

            if is_horizontal:
                length = w
                thickness = h
                if thickness < min_wall_thickness or length < min_wall_length:
                    logger.debug(
                        f"  Skipping - too thin or short: {thickness:.1f}x{length:.1f}px"
                    )
                    skipped_walls += 1
                    continue

                h = fixed_wall_thickness
                y = y + (wall['h'] - h) / 2

            else:
                length = h
                thickness = w
                if thickness < min_wall_thickness or length < min_wall_length:
                    logger.debug(
                        f"  Skipping - too thin or short: {thickness:.1f}x{length:.1f}px"
                    )
                    skipped_walls += 1
                    continue

                w = fixed_wall_thickness
                x = x + (wall['w'] - w) / 2

            w_world = max(w * px_to_m, 0.01)
            h_world = max(h * px_to_m, 0.01)

            if is_horizontal:
                center_x = (x + w / 2) * px_to_m * xy_scale
                center_y = (svg_height - (y + h / 2)) * px_to_m * xy_scale
                w_world = max(w * px_to_m * xy_scale, 0.01)
                h_world = max(fixed_wall_thickness * px_to_m, 0.01)
            else:
                center_x = (x + w / 2) * px_to_m * xy_scale
                center_y = (svg_height - (y + h / 2)) * px_to_m * xy_scale
                w_world = max(fixed_wall_thickness * px_to_m, 0.01)
                h_world = max(h * px_to_m * xy_scale, 0.01)

            if abs(center_x) > 500.0 or abs(center_y) > 500.0:
                print(
                    f"[debug] Large world coords for {wall_svg_id}: ({center_x:.2f}, {center_y:.2f}) from SVG ({x:.1f}, {y:.1f}) px_to_m={px_to_m:.6f}"
                )

            if w_world > 200.0 or h_world > 200.0:
                print(
                    f"[debug] Large world size for {wall_svg_id}: {w_world:.2f}x{h_world:.2f} from SVG {w:.1f}x{h:.1f} px_to_m={px_to_m:.6f}"
                )

            max_world_coord = 2000.0
            if abs(center_x) > max_world_coord or abs(center_y) > max_world_coord:
                print(
                    f"[debug] Skipping wall {wall_svg_id}: Extreme world position ({center_x:.2f}, {center_y:.2f})"
                )
                continue

            x_world = center_x
            y_world = center_y

            min_wall_size_meters = 0.005
            if w_world < min_wall_size_meters or h_world < min_wall_size_meters:
                logger.warning(
                    f"Skipping tiny wall {i} ({wall.get('id', 'unknown')}): {w_world*1000:.1f}x{h_world*1000:.1f}mm"
                )
                create_debug_cube(
                    (x_world, y_world, wall_h / 2),
                    size=0.1,
                    color=(1, 0.5, 0, 1),
                )
                try:
                    debug_data['skipped_walls'].append(
                        {
                            'svg_id': str(wall.get('id', f'wall_{i}')),
                            'reason': 'tiny_world_dims',
                            'world_dims_m': [float(w_world), float(h_world)],
                            'svg_rect': [
                                float(wall.get('x', 0.0)),
                                float(wall.get('y', 0.0)),
                                float(wall.get('w', 0.0)),
                                float(wall.get('h', 0.0)),
                            ],
                            'is_horizontal': bool(is_horizontal),
                        }
                    )
                except Exception:
                    pass
                skipped_walls += 1
                continue

            wall_id = f"Wall {i+1}"

            try:
                logger.info(
                    f"Creating wall {i}: {wall_id} at ({x_world:.2f}, {y_world:.2f}) {w_world:.2f}x{h_world:.2f}x{wall_h:.2f}m"
                )

                _existing = bpy.data.objects.get(wall_id)
                if _existing is not None:
                    try:
                        for coll in list(_existing.users_collection):
                            coll.objects.unlink(_existing)
                    except Exception:
                        pass
                    bpy.data.objects.remove(_existing, do_unlink=True)

                obj = make_box(wall_id, x_world, y_world, w_world, h_world, wall_h)
                try:
                    walls_coll.objects.link(obj)
                except Exception:
                    pass
                obj.hide_set(False)
                try:
                    obj.hide_viewport = False
                except Exception:
                    pass
                try:
                    obj.hide_render = False
                except Exception:
                    pass

                obj['original_x'] = x
                obj['original_y'] = y
                obj['original_w'] = w
                obj.data.materials.clear() # CRITICAL: Remove preexisting SVG materials (usually black)
                obj.data.materials.append(wall_material)

                obj['wall_id'] = i
                obj['wall_svg_id'] = wall_svg_id
                obj['original_width'] = wall.get('original_w', w)
                obj['original_height'] = wall.get('original_h', h)
                obj['is_horizontal'] = is_horizontal

                logger.info(f"Successfully created wall {i}")

            except Exception as e:
                logger.error(f"Failed to create wall {i}: {str(e)}")
                import traceback

                logger.error(traceback.format_exc())
                continue

            logger.info(
                f"  Created wall: {wall_id} at ({x_world:.2f}, {y_world:.2f}) size=({w_world:.3f}x{h_world:.3f}m) height={wall_h:.2f}m"
            )

            wall_objs.append(obj)
            try:
                debug_data['walls'].append(
                    {
                        'name': wall_id,
                        'svg_id': str(wall_svg_id),
                        'is_horizontal': bool(is_horizontal),
                        'center': [float(x_world), float(y_world)],
                        'size': [float(w_world), float(h_world)],
                        'thickness_m': float(wall_thickness_m),
                        'svg_rect': [
                            float(wall.get('x', 0.0)),
                            float(wall.get('y', 0.0)),
                            float(wall.get('w', 0.0)),
                            float(wall.get('h', 0.0)),
                        ],
                        'svg_original_wh': [
                            float(wall.get('original_w', 0.0)),
                            float(wall.get('original_h', 0.0)),
                        ],
                    }
                )
            except Exception:
                pass

        except Exception as e:
            print(f"[error] Failed to create wall {i}: {e}")
            skipped_walls += 1
            continue

    print(f"\n=== WALL CREATION SUMMARY ===")
    print(f"SVG contained: {len(walls)} wall rectangles")
    print(f"Successfully created: {len(wall_objs)} wall objects")
    print(f"Skipped due to size: {skipped_walls} walls")
    print(f"Missing: {len(walls) - len(wall_objs) - skipped_walls} walls")

    if len(walls) != len(wall_objs) + skipped_walls:
        print(f"\n[WARNING] Wall count mismatch detected!")
        print(f"Expected: {len(walls)} walls from SVG")
        print(f"Got: {len(wall_objs)} created + {skipped_walls} skipped = {len(wall_objs) + skipped_walls}")
        missing_count = len(walls) - len(wall_objs) - skipped_walls
        if missing_count > 0:
            print(f"\n[ERROR] {missing_count} walls were lost during processing!")
            expected_ids = [w.get('id', f'wall_{i}') for i, w in enumerate(walls)]
            created_ids = [obj.get('wall_svg_id', 'unknown') for obj in wall_objs if hasattr(obj, 'get')]
            print(f"Expected wall IDs (first 10): {expected_ids[:10]}")
            print(f"Created wall IDs (first 10): {created_ids[:10]}")

    print("\n[4/6] Processing walls...")
    if not wall_objs:
        print("[error] No valid walls to process")
        return None

    for wall in wall_objs:
        if wall.name not in walls_coll.objects:
            walls_coll.objects.link(wall)
        if wall.name not in bpy.context.view_layer.objects:
            bpy.context.view_layer.active_layer_collection.collection.objects.link(wall)

    bpy.context.view_layer.update()

    print(f"Created {len(wall_objs)} walls (skipped {skipped_walls} walls)")

    return {
        'USE_DIRECT_OPENINGS': USE_DIRECT_OPENINGS,
        'wall_objs': wall_objs,
        'skipped_walls': skipped_walls,
        'walls_coll': walls_coll,
        'debug_coll': debug_coll,
        'fixed_wall_thickness': fixed_wall_thickness,
        'wall_thickness_m': wall_thickness_m,
        'door_default_len': door_default_len,
        'door_min_len': door_min_len,
        'window_default_len': window_default_len,
        'window_min_len': window_min_len,
        'fit_gap_window': fit_gap_window,
        'fit_gap_door': fit_gap_door,
        'seat_sign_window': seat_sign_window,
        'seat_sign_door': seat_sign_door,
        'open_length_margin': open_length_margin,
        'open_thickness_margin': open_thickness_margin,
        'z_cut_margin': z_cut_margin,
        'SAFE_END_MARGIN': SAFE_END_MARGIN,
        'LEGACY_MODE': LEGACY_MODE,
        'APPLY_BOOLEANS': APPLY_BOOLEANS,
        'CUT_OPENINGS': CUT_OPENINGS,
        'CREATE_PLAN_GAP': CREATE_PLAN_GAP,
        'CREATE_OPENING_OVERLAYS': CREATE_OPENING_OVERLAYS,
        'USE_ALIGN_VISUALS': USE_ALIGN_VISUALS,
        'FLOOR_MODE': FLOOR_MODE,
        'FLOOR_EXTRA_SCALE': FLOOR_EXTRA_SCALE,
        'DOOR_VIS_THICKNESS_MIN': DOOR_VIS_THICKNESS_MIN,
        'DOOR_VIS_CLEARANCE': DOOR_VIS_CLEARANCE,
        'DOOR_VIS_OUTSET': DOOR_VIS_OUTSET,
        'use_opening_overlays': use_opening_overlays,
        'materials_root': materials_root,
        'wall_material': wall_material,
        'svg_height': svg_height,
        'xy_scale': xy_scale,
        'make_wall_with_openings': make_wall_with_openings,
    }
