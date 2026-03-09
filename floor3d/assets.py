from typing import Optional, Tuple
from pathlib import Path


_loaded_assets = {}
_bounds_cache = {}


def _collection_bounds_local(coll, *, Vector):
    if coll.name in _bounds_cache:
        return _bounds_cache[coll.name]

    min_v = Vector((float('inf'), float('inf'), float('inf')))
    max_v = Vector((float('-inf'), float('-inf'), float('-inf')))

    try:
        for obj in coll.objects:
            if obj.type == 'MESH':
                if (
                    obj.hide_viewport
                    or obj.name.lower().startswith("frame_")
                    or "cut" in obj.name.lower()
                ):
                    continue
                # For local bounds of the asset collection, we assume objects are placed relative to origin 0,0,0
                # Use bound_box directly in local space if objects have identity matrix,
                # or apply their local matrix if they are offset.
                # Usually assets in a collection are centered at origin.
                # We'll accumulate world-space bounds assuming the collection instance is at 0,0,0.
                for v in obj.bound_box:
                    # Apply obj matrix to get its position within the collection "local world"
                    v_world = obj.matrix_world @ Vector(v)
                    min_v.x = min(min_v.x, v_world.x)
                    min_v.y = min(min_v.y, v_world.y)
                    min_v.z = min(min_v.z, v_world.z)
                    max_v.x = max(max_v.x, v_world.x)
                    max_v.y = max(max_v.y, v_world.y)
                    max_v.z = max(max_v.z, v_world.z)
    except Exception:
        pass

    # Guide mesh fallback (e.g. for complex windows with cutters, find the 'Visual' or 'Glass' part)
    try:
        if min_v.x == float('inf'):
            for obj in coll.objects:
                if (
                    obj.type == 'MESH'
                    and not obj.hide_viewport
                    and "glass" in obj.name.lower()
                ):
                    for v in obj.bound_box:
                        v_world = obj.matrix_world @ Vector(v)
                        min_v.x = min(min_v.x, v_world.x)
                        min_v.y = min(min_v.y, v_world.y)
                        min_v.z = min(min_v.z, v_world.z)
                        max_v.x = max(max_v.x, v_world.x)
                        max_v.y = max(max_v.y, v_world.y)
                        max_v.z = max(max_v.z, v_world.z)
    except Exception:
        pass

    # Vertical bounds sanity check (force Z=0 min if close to 0)
    try:
        z_range = max_v.z - min_v.z
        if z_range > 0.1:
            # If bottom is near 0, clamp it to 0
            if abs(min_v.z) < 0.05:
                min_v.z = 0.0
            # If top is near standard door height, trust it.
            # But ensure we didn't pick up a giant bounding box of a floor plane
            if z_range > 4.0:
                # Suspiciously tall - check if we included something wrong.
                # Try to filter by finding the densest mesh
                best_obj = None
                max_verts = 0
                for obj in coll.objects:
                    if obj.type == 'MESH' and len(obj.data.vertices) > max_verts:
                        best_obj = obj
                        max_verts = len(obj.data.vertices)
                if best_obj:
                    # Recalculate just for best obj
                    min_v = Vector((float('inf'), float('inf'), float('inf')))
                    max_v = Vector((float('-inf'), float('-inf'), float('-inf')))
                    for v in best_obj.bound_box:
                        v_world = best_obj.matrix_world @ Vector(v)
                        min_v.x = min(min_v.x, v_world.x)
                        min_v.y = min(min_v.y, v_world.y)
                        min_v.z = min(min_v.z, v_world.z)
                        max_v.x = max(max_v.x, v_world.x)
                        max_v.y = max(max_v.y, v_world.y)
                        max_v.z = max(max_v.z, v_world.z)
                    # Re-clamp Z
                    if abs(min_v.z) < 0.05:
                        min_v.z = 0.0
                    z_hi = min_v.z + 2.2
                    if max_v.z > z_hi:
                        max_v.z = z_hi
    except Exception:
        pass

    # Safe fallback: if nothing valid was found, return a small sane box.
    if min_v.x > 1e8 or max_v.x < -1e8:
        min_v = Vector((-0.5, -0.05, 0.0))
        max_v = Vector((0.5, 0.05, 1.0))
    _bounds_cache[coll.name] = (min_v, max_v)
    return min_v, max_v


def _get_or_load_asset_collection(kind: str, *, bpy, script_dir: Path):
    if kind in _loaded_assets:
        return _loaded_assets[kind]

    # Try to load from blend file in assets folder
    try:
        # Resolve assets path relative to this script
        assets_dir = script_dir / "assets"
        # If running from OWN/floor3d, go up one level to find assets
        if not assets_dir.exists():
            assets_dir = script_dir.parent / "assets"
        # Fallback to project root assets
        if not assets_dir.exists():
            assets_dir = script_dir.parent.parent / "assets"

        candidates = []
        blend_name = f"{kind}.blend"
        candidates.append(assets_dir / blend_name)
        candidates.append(assets_dir / "architectural" / kind / "Untitled.blend")

        project_root = script_dir.parent.parent
        candidates.append(project_root / "MAINAPPupdated" / "assets" / blend_name)
        candidates.append(project_root / "MAINAPPupdated" / "assets" / "architectural" / kind / "Untitled.blend")
        candidates.append(project_root / "furnhost" / "assets" / "architectural" / kind / "Untitled.blend")

        blend_path = None
        for cand in candidates:
            try:
                if cand.exists():
                    blend_path = cand
                    break
            except Exception:
                continue

        if blend_path and blend_path.exists():
            with bpy.data.libraries.load(str(blend_path), link=False) as (data_from, data_to):
                data_to.collections = [c for c in data_from.collections]

            new_colls = [c for c in data_to.collections if c is not None]
            if not new_colls:
                _loaded_assets[kind] = None
                return None

            def _mesh_count(coll):
                try:
                    return sum(1 for o in getattr(coll, 'all_objects', []) if getattr(o, 'type', None) == 'MESH')
                except Exception:
                    try:
                        return sum(1 for o in coll.objects if getattr(o, 'type', None) == 'MESH')
                    except Exception:
                        return 0

            coll = max(new_colls, key=_mesh_count)
            _loaded_assets[kind] = coll
            return coll
    except Exception as e:
        print(f"[warn] Asset load failed for {kind}: {e}")

    return None


def place_asset_instance(
    kind: str,
    name: str,
    target_xy: tuple[float, float],
    z_bottom: float,
    desired_len: float,
    desired_thickness: float,
    desired_height: float,
    rot_z: float,
    *,
    bpy,
    Vector,
    Matrix,
    script_dir: Path,
    open_id: Optional[str] = None,
    seat_offset: float = 0.0,
    z_align: str = 'bottom',
):
    coll = _get_or_load_asset_collection(kind, bpy=bpy, script_dir=script_dir)
    if not coll:
        return None

    bb_min, bb_max = _collection_bounds_local(coll, Vector=Vector)
    size = bb_max - bb_min
    sx = max(1e-6, float(size.x))
    sy = max(1e-6, float(size.y))
    sz = max(1e-6, float(size.z))

    scale_x = max(1e-6, float(desired_len) / sx)
    scale_y = max(1e-6, float(desired_thickness) / sy)
    scale_z = max(1e-6, float(desired_height) / sz)

    # Align XY center and Z bottom robustly
    center_xy_local = Vector(
        ((bb_min.x + bb_max.x) * 0.5, (bb_min.y + bb_max.y) * 0.5, 0.0)
    )
    center_xy_scaled = Vector(
        (center_xy_local.x * scale_x, center_xy_local.y * scale_y, 0.0)
    )
    rot_m = Matrix.Rotation(float(rot_z), 4, 'Z')
    center_xy_world_off = rot_m @ center_xy_scaled

    # Use robust bounds from _collection_bounds_local for Z alignment.
    # (That function already filters extreme guide meshes.)
    min_z_local = float(bb_min.z)
    max_z_local = float(bb_max.z)
    # Many architectural assets include tiny negative-Z bits (thresholds/frames) or helper meshes.
    # For doors/windows we treat Z=0 as the intended sill/floor reference to prevent them
    # from being lifted above the opening.
    min_z_ref_local = min_z_local
    try:
        if kind in ('window', 'door') and min_z_ref_local < 0.0:
            min_z_ref_local = 0.0
    except Exception:
        pass
    min_z_scaled = float(min_z_ref_local) * scale_z
    center_z_local = float((min_z_ref_local + max_z_local) * 0.5)
    center_z_scaled = center_z_local * scale_z

    inst = bpy.data.objects.new(name, None)
    inst.empty_display_type = 'PLAIN_AXES'
    inst.instance_type = 'COLLECTION'
    inst.instance_collection = coll
    inst.scale = (scale_x, scale_y, scale_z)
    inst.rotation_euler = (0.0, 0.0, float(rot_z))
    try:
        seat_off_world = rot_m @ Vector((0.0, float(seat_offset), 0.0))
    except Exception:
        seat_off_world = Vector((0.0, 0.0, 0.0))
    try:
        _za = str(z_align).strip().lower()
    except Exception:
        _za = 'bottom'
    if _za == 'center':
        z_target = float(z_bottom) + float(desired_height) * 0.5
        z_loc = z_target - float(center_z_scaled)
    else:
        z_loc = float(z_bottom) - float(min_z_scaled)

    inst.location = (
        float(target_xy[0]) - float(center_xy_world_off.x) + float(seat_off_world.x),
        float(target_xy[1]) - float(center_xy_world_off.y) + float(seat_off_world.y),
        float(z_loc),
    )
    try:
        if open_id is not None:
            inst["open_id"] = str(open_id)
    except Exception:
        pass
    return inst
