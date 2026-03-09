from __future__ import annotations


def write_debug_json_and_scene_stats(
    *,
    out_blend,
    debug_data: dict,
    coll_walls,
    coll_doors,
    coll_windows,
    svg_path,
    wall_objs,
    doors,
    windows,
    wall_h: float,
    px_to_m: float,
):
    import json
    import time
    import bpy

    try:
        # Compute and log missing walls by comparing parsed ids with created walls' svg_ids
        try:
            parsed_ids = list(debug_data.get('parsed_wall_ids', []))
            created_ids = [str(w.get('svg_id')) for w in debug_data.get('walls', [])]
            missing_ids = [pid for pid in parsed_ids if pid not in created_ids]
            debug_data['missing_wall_ids'] = missing_ids
            if missing_ids:
                print(f"[debug] Missing walls (by SVG id): {missing_ids}")
                # Print details for the first few missing ids
                parsed_map = {pw['id']: pw for pw in debug_data.get('parsed_walls', [])}
                for _mid in missing_ids[:8]:
                    _info = parsed_map.get(_mid)
                    if _info:
                        print(
                            f"  - {_mid}: rect=({_info['x']:.1f},{_info['y']:.1f}) {_info['w']:.1f}x{_info['h']:.1f}px horiz={_info['is_horizontal']}"
                        )
        except Exception as _e:
            print(f"[warn] Could not compute missing wall ids: {_e}")
        debug_json_path = out_blend.with_name(f"{out_blend.stem}_debug.json")
        with open(debug_json_path, 'w', encoding='utf-8') as _f:
            json.dump(debug_data, _f, indent=2)
        print(f"[info] Debug JSON written: {debug_json_path}")
    except Exception as e:
        print(f"[warn] Failed to write debug JSON: {e}")

    # Log counts of visuals actually linked to collections for visibility verification
    try:
        print(
            f"[info] Walls in collection: {len(coll_walls.objects)} -> {[obj.name for obj in list(coll_walls.objects)[:5]]}"
        )
        if len(coll_walls.objects) > 5:
            print(f"[info] ... and {len(coll_walls.objects) - 5} more walls")
        print(
            f"[info] Doors in collection: {len(coll_doors.objects)} -> {[obj.name for obj in coll_doors.objects]}"
        )
        print(
            f"[info] Windows in collection: {len(coll_windows.objects)} -> {[obj.name for obj in coll_windows.objects]}"
        )

        # Debug: Check if walls are actually visible
        if len(coll_walls.objects) > 0:
            first_wall = list(coll_walls.objects)[0]
            print(f"[debug] First wall '{first_wall.name}' location: {first_wall.location}")
            print(f"[debug] First wall dimensions: {first_wall.dimensions}")
            print(
                f"[debug] First wall hidden?: viewport={first_wall.hide_viewport}, render={first_wall.hide_render}"
            )
    except Exception as e:
        print(f"[warn] Collection debug failed: {e}")

    # Add stats to scene custom properties
    scene = bpy.context.scene
    scene['svg_path'] = str(svg_path)
    scene['wall_count'] = len(wall_objs)
    scene['door_count'] = len(doors)
    scene['window_count'] = len(windows)
    scene['wall_height'] = wall_h
    scene['px_to_m'] = px_to_m

    # Add a text object with build info
    try:
        bpy.ops.object.text_add(location=(0, 0, wall_h + 1))
        text_obj = bpy.context.active_object
        text_obj.name = "Build_Info"
        text_data = text_obj.data
        text_data.body = (
            f"Floor Plan Build Info\n"
            f"Generated: {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"Walls: {len(wall_objs)}\n"
            f"Doors: {len(doors)}\n"
            f"Windows: {len(windows)}\n"
            f"Wall Height: {wall_h:.2f}m\n"
            f"Scale: 1px = {px_to_m:.4f}m"
        )
        text_obj.scale = (0.5, 0.5, 0.5)
    except Exception as e:
        print(f"[warn] Could not create info text: {e}")
