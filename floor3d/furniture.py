from __future__ import annotations

from pathlib import Path


def create_furniture(
    *,
    furniture,
    svg_rect_to_world,
    make_box,
    debug_data,
    script_dir: Path,
    cx=None,
    cy=None,
    FURNITURE_DEBUG: bool = False,
):
    import bpy
    import mathutils

    furn_print = print if FURNITURE_DEBUG else (lambda *args, **kwargs: None)

    furn_print(f"\n[5/7] Creating furniture ({len(furniture)} items)...")
    furniture_coll = bpy.data.collections.new("Furniture")
    bpy.context.scene.collection.children.link(furniture_coll)

    # Asset library path - check multiple locations

    # Try MAINAPPupdated/assets first (main location)
    main_assets_dir = script_dir.parent / "MAINAPPupdated" / "assets" / "furniture"
    furn_print(f"[Furniture] Script dir: {script_dir}")
    furn_print(f"[Furniture] Checking MAINAPPupdated assets: {main_assets_dir}")
    furn_print(f"[Furniture] MAINAPPupdated exists: {main_assets_dir.exists()}")

    if main_assets_dir.exists():
        assets_dir = main_assets_dir
        furn_print(f"[Furniture] Using MAINAPPupdated assets")
    else:
        # Fallback to OWN/assets
        assets_dir = script_dir / "assets" / "furniture"
        furn_print(f"[Furniture] Fallback to OWN/assets: {assets_dir}")

    furn_print(f"[Furniture] Final assets directory: {assets_dir}")
    furn_print(f"[Furniture] Assets directory exists: {assets_dir.exists()}")

    # List available asset folders
    if assets_dir.exists():
        available_categories = [d.name for d in assets_dir.iterdir() if d.is_dir()]
        furn_print(f"[Furniture] Available categories: {available_categories}")

    # Load furniture mapping from JSON
    mapping_file = assets_dir.parent / "furniture_mapping.json"
    furn_print(f"[Furniture] Mapping file: {mapping_file}")
    furn_print(f"[Furniture] Mapping exists: {mapping_file.exists()}")

    furniture_mapping = {}
    category_info = {}

    if mapping_file.exists():
        try:
            import json

            with open(mapping_file, 'r') as f:
                mapping_data = json.load(f)
                furniture_mapping = mapping_data.get('prediction_to_category', {})
                category_info = mapping_data.get('category_info', {})
            furn_print(
                f"[Furniture] Loaded mapping: {len(furniture_mapping)} predictions → {len(category_info)} categories"
            )
        except Exception as e:
            furn_print(f"[Furniture] Warning: Could not load mapping file: {e}")

    # Helper to find random furniture model
    def find_furniture_model(category):
        """Find a random 3D model from asset library"""
        furn_print(f"[Furniture] find_furniture_model() called for: {category}")

        # Use mapping file if available, otherwise fallback to hardcoded
        if furniture_mapping:
            mapped_cat = furniture_mapping.get(category.lower(), category.lower())
            furn_print(f"[Furniture] Using mapping file: {category} → {mapped_cat}")
        else:
            # Fallback hardcoded mapping
            category_map = {
                'bed': 'bed',
                'sofa': 'sofa',
                'couch': 'sofa',
                'table': 'table',
                'desk': 'table',
                'counter': 'counter',
                'countertop': 'counter',
                'wardrobe': 'wardrobe',
                'tv': 'tv',
                'chair': 'chair',
                'armchair': 'chair',
                'sink': 'sink',
                'basin': 'sink',
                'tub': 'tub',
                'bathtub': 'tub',
                'toilet': 'toilet',
            }
            mapped_cat = category_map.get(category.lower(), category.lower())
            furn_print(f"[Furniture] Using hardcoded map: {category} → {mapped_cat}")

        folder = assets_dir / mapped_cat
        furn_print(f"[Furniture] Looking in folder: {folder}")
        furn_print(f"[Furniture] Folder exists: {folder.exists()}")

        if not folder.exists():
            furn_print(f"[Furniture] Folder not found!")
            return None

        # Find available models (.blend, .glb, .gltf)
        models = (
            list(folder.glob("*.blend"))
            + list(folder.glob("*.glb"))
            + list(folder.glob("*.gltf"))
        )
        furn_print(f"[Furniture] Found {len(models)} models: {[m.name for m in models]}")

        if not models:
            furn_print(f"[Furniture] No models found in folder!")
            return None

        import random

        selected = random.choice(models)
        furn_print(f"[Furniture] Selected: {selected.name}")
        return selected

    # Create furniture material for simple geometry
    if "FurnitureMaterial" not in bpy.data.materials:
        furn_mat = bpy.data.materials.new("FurnitureMaterial")
        furn_mat.use_nodes = True
        nodes = furn_mat.node_tree.nodes
        links = furn_mat.node_tree.links
        nodes.clear()

        # BSDF shader for furniture
        bsdf = nodes.new('ShaderNodeBsdfPrincipled')
        bsdf.location = (0, 0)
        bsdf.inputs['Base Color'].default_value = (0.6, 0.4, 0.2, 1.0)  # Wood color
        bsdf.inputs['Roughness'].default_value = 0.7
        bsdf.inputs['Metallic'].default_value = 0.0

        # Output node
        output = nodes.new('ShaderNodeOutputMaterial')
        output.location = (300, 0)

        # Connect
        links.new(bsdf.outputs['BSDF'], output.inputs['Surface'])
    else:
        furn_mat = bpy.data.materials["FurnitureMaterial"]

    for furn in furniture:
        rect = furn
        fid = rect["id"]
        # Get furniture type from SVG data, with fallback logic
        raw_type = (rect.get("data-type", "") or "").strip()
        furn_type = raw_type
        if not furn_type:
            lid = fid.lower()
            if "sink" in lid:
                furn_type = "sink"
            elif "sofa" in lid or "couch" in lid:
                furn_type = "sofa"
            elif "table" in lid:
                furn_type = "table"
            elif "chair" in lid or "armchair" in lid:
                furn_type = "chair"
            elif "bed" in lid:
                furn_type = "bed"
            else:
                furn_type = "furniture"
        # Normalize via mapping file (prediction -> canonical category)
        if furniture_mapping:
            mapped_type = furniture_mapping.get(furn_type.lower(), furn_type.lower())
        else:
            mapped_type = furn_type.lower()
        furn_type = mapped_type

        furn_print(f"\n[Furniture] Processing: {fid}")
        furn_print(f"[Furniture] Type: {furn_type} (raw: {raw_type or 'none'})")
        furn_print(
            f"[Furniture] SVG data: x={rect.get('x')}, y={rect.get('y')}, w={rect.get('width')}, h={rect.get('height')}"
        )

        # Convert SVG coords to world coords using SAME formula as walls (absolute + Y-flip)
        raw_x, raw_y, width_m, depth_m = svg_rect_to_world(rect)
        # Apply the SAME recentering offset (cx, cy) that was used to recenter walls
        furn_x, furn_y = raw_x, raw_y
        try:
            if cx is not None and cy is not None:
                furn_x -= cx
                furn_y -= cy
                furn_print(f"[Furniture] Using recenter offset: cx={cx:.2f}, cy={cy:.2f}")
            else:
                raise NameError()
        except NameError:
            # If cx/cy not defined (no recentering), fall back to raw coords
            furn_print("[Furniture] Recenter offset not defined, using raw world coords")
        furn_print(f"[Furniture] World coords pre-center: ({raw_x:.2f}, {raw_y:.2f})")
        furn_print(
            f"[Furniture] World coords final: ({furn_x:.2f}, {furn_y:.2f}), size: {width_m:.2f}x{depth_m:.2f}m"
        )
        # Use furn_x/furn_y as canonical center for all downstream placement
        center_x, center_y = furn_x, furn_y

        # Furniture height based on canonical category
        cat_key = furn_type.lower()
        # Use category_info from mapping file if available
        if category_info and cat_key in category_info:
            height_m = category_info[cat_key].get('height', 0.75)
        else:
            # Fallback to hardcoded heights
            height_map = {
                'bed': 0.6,
                'sofa': 0.8,
                'couch': 0.8,
                'table': 0.75,
                'desk': 0.75,
                'chair': 0.9,
                'armchair': 0.9,
                'sink': 0.85,
                'countertop': 0.9,
                'counter': 0.9,
                'tub': 0.5,
                'bathtub': 0.5,
                'toilet': 0.75,
                'wardrobe': 2.0,
            }
            height_m = height_map.get(cat_key, 0.75)

        # Try to load 3D model from asset library
        model_path = find_furniture_model(furn_type)

        furn_print(f"[Furniture] Looking for model: {furn_type}")
        furn_print(f"[Furniture] Model path found: {model_path}")

        # Backend-only debug: compare SVG furniture id/type to chosen model name
        svg_name = (raw_type or fid or "").strip()
        svg_key = svg_name.lower()
        model_name = ""
        if model_path is not None:
            try:
                model_name = model_path.stem.lower()
            except Exception:
                model_name = ""

        name_match = False
        if svg_key and model_name:
            if svg_key in model_name or furn_type.lower() in model_name:
                name_match = True

        try:
            debug_entry = {
                'svg_id': str(fid),
                'raw_type': raw_type,
                'mapped_type': furn_type,
                'model_name': model_path.name if model_path is not None else None,
                'name_match': bool(name_match),
            }
            debug_data.setdefault('furniture', []).append(debug_entry)
        except Exception:
            pass

        if model_path and model_path.exists():
            if name_match:
                furn_print(f"[Furniture][match] SVG '{svg_name}' ↔ model '{model_path.name}'")
            else:
                furn_print(
                    f"[Furniture][mismatch] SVG '{svg_name}' vs model '{model_path.name}'"
                )
            # Load 3D model
            try:
                furn_print(f"[Furniture] Loading {furn_type} from {model_path.name}...")

                if model_path.suffix == '.blend':
                    # Load from .blend file - import EVERYTHING (objects and collections)
                    imported_objects = []

                    with bpy.data.libraries.load(str(model_path), link=False) as (
                        data_from,
                        data_to,
                    ):
                        # Import all objects
                        data_to.objects = [obj for obj in data_from.objects]
                        # Import all collections
                        data_to.collections = [coll for coll in data_from.collections]

                    # Link imported collections first (they contain objects)
                    for coll in data_to.collections:
                        if coll:
                            for obj in coll.objects:
                                if obj and obj not in furniture_coll.objects[:]:
                                    furniture_coll.objects.link(obj)
                                    imported_objects.append(obj)

                    # Link any standalone objects
                    for obj in data_to.objects:
                        if obj and obj not in furniture_coll.objects[:]:
                            furniture_coll.objects.link(obj)
                            imported_objects.append(obj)

                    if imported_objects:
                        # Group all imported objects
                        print(
                            f"  [{fid}] Imported {len(imported_objects)} objects from {model_path.name}"
                        )

                        # Calculate bounding box of all objects
                        all_verts = []
                        for obj in imported_objects:
                            if obj.type == 'MESH':
                                for v in obj.bound_box:
                                    world_v = obj.matrix_world @ mathutils.Vector(v)
                                    all_verts.append(world_v)

                        if all_verts:
                            min_x = min(v.x for v in all_verts)
                            max_x = max(v.x for v in all_verts)
                            min_y = min(v.y for v in all_verts)
                            max_y = max(v.y for v in all_verts)

                            current_width = max_x - min_x
                            current_depth = max_y - min_y
                            current_center_x = (min_x + max_x) / 2
                            current_center_y = (min_y + max_y) / 2

                            # Calculate scale to match SVG dimensions
                            if current_width > 0 and current_depth > 0:
                                scale_x = width_m / current_width
                                scale_y = depth_m / current_depth
                                scale_avg = (
                                    (scale_x + scale_y) / 2 * 0.8
                                )  # 80% to avoid overlap

                                # Position and scale all objects
                                for obj in imported_objects:
                                    # Move to origin first
                                    obj.location.x -= current_center_x
                                    obj.location.y -= current_center_y
                                    # Scale
                                    obj.scale = (scale_avg, scale_avg, scale_avg)
                                    # Move to target position (already centered scene)
                                    obj.location.x += center_x
                                    obj.location.y += center_y
                                    # Rename
                                    obj.name = f"{fid}_{obj.name}"

                        print(
                            f"  [{fid}] {furn_type} loaded at ({center_x:.2f}, {center_y:.2f})"
                        )
                        continue  # Skip box creation
                    else:
                        print(
                            f"  [{fid}] No objects found in {model_path.name}, using fallback"
                        )

            except Exception as e:
                print(f"[Furniture] Failed to load model: {e}")
                print(f"[Furniture] Falling back to procedural geometry")
        else:
            if model_path is None:
                print(f"[Furniture] No model path returned for {furn_type}")
            elif not model_path.exists():
                print(f"[Furniture] Model file doesn't exist: {model_path}")
            print(f"[Furniture] Using procedural geometry")

        # Fallback: Create furniture-specific geometry
        if furn_type.lower() == 'sink':
            # Create sink: counter + basin
            # Counter base
            bpy.ops.mesh.primitive_cube_add(
                size=1, location=(center_x, center_y, height_m / 2)
            )
            counter = bpy.context.active_object
            counter.scale = (width_m / 2, depth_m / 2, height_m / 2)
            counter.name = f"{fid}_counter"

            # Basin (inset cylinder)
            bpy.ops.mesh.primitive_cylinder_add(
                radius=min(width_m, depth_m) * 0.3,
                depth=height_m * 0.2,
                location=(center_x, center_y, height_m * 0.9),
            )
            basin = bpy.context.active_object
            basin.name = f"{fid}_basin"

            # Join them
            bpy.ops.object.select_all(action='DESELECT')
            counter.select_set(True)
            basin.select_set(True)
            bpy.context.view_layer.objects.active = counter
            bpy.ops.object.join()
            obj = bpy.context.active_object
            obj.name = fid

            # White material for sink
            sink_mat = bpy.data.materials.new(f"{fid}_mat")
            sink_mat.use_nodes = True
            sink_mat.node_tree.nodes["Principled BSDF"].inputs[
                'Base Color'
            ].default_value = (0.95, 0.95, 0.95, 1.0)
            sink_mat.node_tree.nodes["Principled BSDF"].inputs['Roughness'].default_value = (
                0.3
            )
            obj.data.materials.append(sink_mat)
        else:
            # Standard box for other furniture
            obj = make_box(fid, center_x, center_y, width_m, depth_m, height_m)

            # Apply material
            if obj.data.materials:
                obj.data.materials[0] = furn_mat
            else:
                obj.data.materials.append(furn_mat)

        # Move to furniture collection
        for coll in obj.users_collection:
            coll.objects.unlink(obj)
        furniture_coll.objects.link(obj)

        print(
            f"  [{fid}] {furn_type} (procedural) at ({center_x:.2f}, {center_y:.2f}) size {width_m:.2f}x{depth_m:.2f}x{height_m:.2f}m"
        )

    return furniture_coll
