import bpy
import os
import sys
import json
import argparse
from pathlib import Path
import math
import bmesh
import time
import mathutils
from mathutils import Vector

# --- CUSTOM UI PANEL INTEGRATION ---
class STRUCK_PT_WallTexturePanel(bpy.types.Panel):
    bl_label = "Wall Textures"
    bl_idname = "STRUCK_PT_wall_texture"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Struck AI"

    @classmethod
    def poll(cls, context):
        if not context.active_object:
            return False
        # Only show on objects with Wall_Texture_Ready_Mat
        for mat in context.active_object.data.materials:
            if mat and "Wall_Texture_Ready_Mat" in mat.name:
                return True
        return False

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        
        # Get the targeted material (we know it exists based on poll)
        target_mat = None
        for mat in obj.data.materials:
            if mat and "Wall_Texture_Ready_Mat" in mat.name:
                target_mat = mat
                break

        if not target_mat or not target_mat.use_nodes:
            layout.label(text="No Node Material Found")
            return

        nodes = target_mat.node_tree.nodes
        
        # Base Color
        col = layout.column(align=True)
        col.label(text="Base Color:")
        base_tex = [n for n in nodes if n.type == 'TEX_IMAGE' and "Base Color Texture" in n.name]
        if base_tex:
            col.template_ID(base_tex[0], "image", open="image.open")
            
        layout.separator()
        
        # Roughness
        col = layout.column(align=True)
        col.label(text="Roughness:")
        rough_tex = [n for n in nodes if n.type == 'TEX_IMAGE' and "Roughness Texture" in n.name]
        if rough_tex:
            col.template_ID(rough_tex[0], "image", open="image.open")
            
        layout.separator()

        # Normal
        col = layout.column(align=True)
        col.label(text="Normal Map:")
        norm_tex = [n for n in nodes if n.type == 'TEX_IMAGE' and "Normal Texture" in n.name]
        if norm_tex:
            col.template_ID(norm_tex[0], "image", open="image.open")
            
        layout.separator()

        # Mapping controls (Scale/Rot)
        map_node = [n for n in nodes if n.type == 'MAPPING']
        if map_node:
            map_node = map_node[0]
            col = layout.column(align=True)
            col.label(text="Texture Scale:")
            col.prop(map_node.inputs['Scale'], "default_value", text="")
            
            col.label(text="Texture Rotation Z:")
            # Exposing single rotation float property
            col.prop(map_node.inputs['Rotation'], "default_value", index=2, text="Angle")
            
            # Additional controls to ensure textures wrap correctly
            col = layout.column(align=True)
            col.operator("struck.auto_unwrap_wall", text="Auto-Unwrap Wall")

class STRUCK_OT_AutoUnwrapWall(bpy.types.Operator):
    bl_idname = "struck.auto_unwrap_wall"
    bl_label = "Auto-Unwrap Selected Wall"
    bl_description = "Applies Cube Projection to fix warped textures"
    
    @classmethod
    def poll(cls, context):
        return context.active_object and context.active_object.type == 'MESH'
        
    def execute(self, context):
        obj = context.active_object
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.uv.cube_project(cube_size=1.0)
        bpy.ops.object.mode_set(mode='OBJECT')
        self.report({'INFO'}, f"Auto-unwrapped {obj.name}")
        return {'FINISHED'}

# Register UI Classes
def register_ui():
    try:
        bpy.utils.register_class(STRUCK_PT_WallTexturePanel)
        bpy.utils.register_class(STRUCK_OT_AutoUnwrapWall)
    except Exception:
        pass
        
register_ui()

# Parse args
def get_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--svg", help="Path to input SVG")
    parser.add_argument("--out", help="Path to output .blend")
    parser.add_argument("--materials_dir", help="Path to materials directory", default="")
    parser.add_argument("--wall_scale", type=float, default=1.0)
    parser.add_argument("--xy_scale", type=float, default=1.0)
    parser.add_argument("--px_to_m", type=float, default=0.015) 
    parser.add_argument("--wall_h", type=float, default=3.0) 
    parser.add_argument("--mat_style", default="modern")
    parser.add_argument("--door_depth", type=float, default=0.2)
    parser.add_argument("--window_depth", type=float, default=0.2)
    parser.add_argument("--glb", help="Path to output .glb", default="")
    
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1:]
    return parser.parse_known_args(argv)[0]

args = get_args()

# Setup Logging
log_file = None
if args.out:
    log_path = Path(args.out).parent / "blender_debug_log.txt"
    log_file = open(log_path, "w", encoding="utf-8")

def log(msg):
    ts = time.strftime("%H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line)
    if log_file:
        log_file.write(line + "\n")
        log_file.flush()

log(f"--- Starting Blender Script ---")
log(f"Args: {args}")

# --- CONSTANTS ---
WALL_H = args.wall_h
DOOR_H = 2.1
WINDOW_H = 1.1  # Further reduced from 1.2 to 1.1 (Standard ~1.0-1.2m)
WINDOW_SILL = 0.9
FRAME_THICKNESS = 0.05
GLASS_THICKNESS = 0.02

# --- CLEAN SCENE ---
bpy.ops.wm.read_factory_settings(use_empty=True)
log("Scene cleaned.")

# Helper: Create Material
def get_or_create_mat(name, color, transmission=0.0, roughness=0.5, metalness=0.0):
    if name in bpy.data.materials:
        return bpy.data.materials[name]
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    bsdf = nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = color
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = metalness
    if transmission > 0:
        # Blender 4.0+ uses "Transmission Weight"
        if "Transmission Weight" in bsdf.inputs:
             bsdf.inputs["Transmission Weight"].default_value = transmission
        elif "Transmission" in bsdf.inputs:
             bsdf.inputs["Transmission"].default_value = transmission
        mat.blend_method = 'BLEND'
        # Blender API compatibility: 'shadow_method' has moved/changed across versions.
        # Guard so we don't crash on newer Blender builds (e.g., 4.5).
        if hasattr(mat, 'shadow_method'):
            mat.shadow_method = 'NONE'
    
    if hasattr(mat, 'diffuse_color'):
        mat.diffuse_color = color
        
    return mat

def get_texture_ready_wall_mat(name="Wall_Texture_Ready_Mat"):
    if name in bpy.data.materials:
        return bpy.data.materials[name]
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    
    bsdf = nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = (0.9, 0.9, 0.9, 1)
        bsdf.inputs["Roughness"].default_value = 0.5
        
    # Tex Coords & Mapping
    coord_node = nodes.new('ShaderNodeTexCoord')
    coord_node.location = (-1200, 0)
    
    map_node = nodes.new('ShaderNodeMapping')
    map_node.location = (-1000, 0)
    links.new(coord_node.outputs['UV'], map_node.inputs['Vector'])
    
    # Base Color Texture (Empty, ready for user's downloaded texture)
    tex_color = nodes.new('ShaderNodeTexImage')
    tex_color.name = "Base Color Texture (ADD IMAGE HERE)"
    tex_color.label = "Base Color (Add Image Here)"
    tex_color.location = (-700, 200)
    links.new(map_node.outputs['Vector'], tex_color.inputs['Vector'])
    
    # Mix Node to default to White if no texture
    # Blender 4.0 uses ShaderNodeMix, older uses ShaderNodeMixRGB
    try:
        mix_color = nodes.new('ShaderNodeMix')
        mix_color.data_type = 'RGBA'
        mix_color.blend_type = 'MIX'
        # Set A to White
        mix_color.inputs[6].default_value = (0.9, 0.9, 0.9, 1) # A (White Default)
        links.new(tex_color.outputs['Color'], mix_color.inputs[7]) # B (Texture)
        links.new(tex_color.outputs['Alpha'], mix_color.inputs[0]) # Factor
        out_sock = mix_color.outputs[2] # Result
    except Exception:
        # Fallback for <4.0
        mix_color = nodes.new('ShaderNodeMixRGB')
        mix_color.blend_type = 'MIX'
        mix_color.inputs[1].default_value = (0.9, 0.9, 0.9, 1) # Color1 (White Default)
        links.new(tex_color.outputs['Color'], mix_color.inputs[2]) # Color2 (Texture)
        links.new(tex_color.outputs['Alpha'], mix_color.inputs[0]) # Fac
        out_sock = mix_color.outputs[0]
        
    mix_color.location = (-400, 200)
    links.new(out_sock, bsdf.inputs['Base Color'])
    
    # Roughness Texture (Empty)
    tex_rough = nodes.new('ShaderNodeTexImage')
    tex_rough.name = "Roughness Texture (ADD IMAGE HERE)"
    tex_rough.label = "Roughness (Add Image Here)"
    tex_rough.location = (-700, -100)
    links.new(map_node.outputs['Vector'], tex_rough.inputs['Vector'])
    
    # Mix node for roughness
    mix_rough = nodes.new('ShaderNodeMixRGB') # Usually safe for single float / RGB fallback
    mix_rough.location = (-400, -100)
    mix_rough.blend_type = 'MIX'
    mix_rough.inputs[1].default_value = (0.5, 0.5, 0.5, 1) # Color1 (Default Roughness)
    links.new(tex_rough.outputs['Color'], mix_rough.inputs[2])
    links.new(tex_rough.outputs['Alpha'], mix_rough.inputs[0])
    links.new(mix_rough.outputs[0], bsdf.inputs['Roughness'])
    
    # Normal Texture (Empty)
    tex_norm = nodes.new('ShaderNodeTexImage')
    tex_norm.name = "Normal Texture (ADD IMAGE HERE)"
    tex_norm.label = "Normal (Add Image Here)"
    tex_norm.location = (-1000, -400)
    links.new(map_node.outputs['Vector'], tex_norm.inputs['Vector'])
    
    # Normal Default Mix
    mix_norm = nodes.new('ShaderNodeMixRGB')
    mix_norm.location = (-700, -400)
    mix_norm.blend_type = 'MIX'
    mix_norm.inputs[1].default_value = (0.5, 0.5, 1.0, 1) # Flat tangent normal color
    links.new(tex_norm.outputs['Color'], mix_norm.inputs[2])
    links.new(tex_norm.outputs['Alpha'], mix_norm.inputs[0])
    
    norm_map = nodes.new('ShaderNodeNormalMap')
    norm_map.location = (-400, -400)
    links.new(mix_norm.outputs[0], norm_map.inputs['Color'])
    links.new(norm_map.outputs['Normal'], bsdf.inputs['Normal'])
    
    if hasattr(mat, 'diffuse_color'):
        mat.diffuse_color = (0.9, 0.9, 0.9, 1)
        
    return mat

mat_wall = get_texture_ready_wall_mat()
mat_frame = get_or_create_mat("FrameMat_uPVC", (1.0, 1.0, 1.0, 1), roughness=0.2)
mat_door_leaf = get_or_create_mat("DoorMat", (0.5, 0.3, 0.2, 1)) 
mat_glass = get_or_create_mat("GlassMat", (0.9, 0.95, 1.0, 1), transmission=1.0, roughness=0.0)
mat_chrome = get_or_create_mat("ChromeMat", (0.8, 0.8, 0.8, 1), metalness=1.0, roughness=0.1)

# Helper: Create Texture Material
def get_or_create_texture_mat(name, img_path, w_m, h_m):
    if name in bpy.data.materials:
        return bpy.data.materials[name]
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    bsdf = nodes.get("Principled BSDF")
    
    # Image Texture node
    tex_node = nodes.new('ShaderNodeTexImage')
    try:
        img = bpy.data.images.load(img_path)
        tex_node.image = img
    except Exception as e:
        log(f"[WARN] Failed to load texture image {img_path}: {e}")
    
    # Mapping node
    map_node = nodes.new('ShaderNodeMapping')
    scale_x = 1.0 / max(w_m, 0.001)
    scale_y = 1.0 / max(h_m, 0.001)
    map_node.inputs['Scale'].default_value = (scale_x, scale_y, 1.0)
    
    # Tex Coords
    coord_node = nodes.new('ShaderNodeTexCoord')
    
    # Link
    links.new(coord_node.outputs['UV'], map_node.inputs['Vector'])
    links.new(map_node.outputs['Vector'], tex_node.inputs['Vector'])
    links.new(tex_node.outputs['Color'], bsdf.inputs['Base Color'])
    
    return mat

# --- ASSET IMPORT LOGIC ---

def find_architectural_asset(kind):
    """Search for .blend or .glb files in assets/architectural/{kind}"""
    script_dir = Path(__file__).resolve().parent
    # Check multiple possible asset locations relative to the script
    search_dirs = [
        script_dir / "assets" / "architectural" / kind,
        script_dir.parent / "assets" / "architectural" / kind,
        Path("C:/Users/Yuvraj Srivastava/Desktop/Struck ai/FILES/belnd repo/assets/architectural") / kind
    ]
    
    for asset_dir in search_dirs:
        if asset_dir.exists():
            log(f"Searching for {kind} assets in: {asset_dir}")
            # Look for .blend files first, then .glb, .fbx
            for ext in ["*.blend", "*.glb", "*.fbx", "*.obj"]:
                matches = list(asset_dir.rglob(ext))
                if matches:
                    # filter out temp files
                    matches = [m for m in matches if not m.name.startswith(".")]
                    if matches:
                        log(f"  Found {kind} asset: {matches[0].name}")
                        return matches[0]
    return None

def import_and_align_asset(asset_path, name_prefix, loc, rot_z, width, depth, height):
    """Import an asset and scale/rotate/position it to fit the opening."""
    try:
        # Save current objects to identify new ones
        old_objs = set(bpy.data.objects.keys())
        
        ext = asset_path.suffix.lower()
        if ext == ".blend":
            # Link/Append from blend
            with bpy.data.libraries.load(str(asset_path), link=False) as (data_from, data_to):
                # Import all objects for simplicity, or just the first collection
                data_to.objects = data_from.objects
            
            # Link to active collection
            for obj in data_to.objects:
                if obj is not None:
                    bpy.context.collection.objects.link(obj)
        elif ext == ".glb" or ext == ".gltf":
            bpy.ops.import_scene.gltf(filepath=str(asset_path))
        elif ext == ".fbx":
            bpy.ops.import_scene.fbx(filepath=str(asset_path))
        elif ext == ".obj":
            bpy.ops.import_scene.obj(filepath=str(asset_path))
        else:
            return None

        # Gather imported objects
        imported = [bpy.data.objects[k] for k in bpy.data.objects.keys() if k not in old_objs]
        if not imported:
            return None
        
        # Parent them to a single empty for easy transformation
        container = bpy.data.objects.new(f"AssetContainer_{name_prefix}", None)
        bpy.context.collection.objects.link(container)
        
        for obj in imported:
            if obj.parent is None:
                obj.parent = container

        # Calculate combined bounds of the imported asset
        def get_bounds(objs):
            local_min = Vector((1e9, 1e9, 1e9))
            local_max = Vector((-1e9, -1e9, -1e9))
            any_mesh = False
            for o in objs:
                if o.type == 'MESH':
                    any_mesh = True
                    # Use bound_box in world space but since they are at world origin initially
                    # we just need to find the extent
                    for corner in o.bound_box:
                        world_corner = o.matrix_world @ Vector(corner)
                        for i in range(3):
                            local_min[i] = min(local_min[i], world_corner[i])
                            local_max[i] = max(local_max[i], world_corner[i])
            return (local_min, local_max) if any_mesh else (None, None)

        # Force update to ensure matrices are correct
        bpy.context.view_layer.update()
        b_min, b_max = get_bounds(imported)
        
        if b_min is None:
             log(f"  [WARN] Asset {asset_path.name} has no mesh data.")
             return container

        asset_size = b_max - b_min
        
        # Scale to fit
        # width -> asset X, depth -> asset Y, height -> asset Z
        target_scale_x = width / max(0.001, asset_size.x)
        target_scale_y = depth / max(0.001, asset_size.y)
        target_scale_z = height / max(0.001, asset_size.z)
        
        container.scale = (target_scale_x, target_scale_y, target_scale_z)
        
        # Offset the content so the container's origin is at the center-bottom of the asset
        offset = Vector((
            -(b_min.x + b_max.x) * 0.5,
            -(b_min.y + b_max.y) * 0.5,
            -b_min.z
        ))
        
        # Move children by offset
        for obj in imported:
            if obj.parent == container:
                obj.location += offset
        
        # Final placement
        container.location = (loc.x, loc.y, loc.z)
        container.rotation_euler.z = rot_z
        
        log(f"  Placed asset {asset_path.name} at {loc} with scale {container.scale}")
        return container
        
    except Exception as e:
        log(f"  [ERROR] Asset import failed: {e}")
        return None

# --- IMPORT SVG ---
svg_path = args.svg
if svg_path and os.path.exists(svg_path):
    log(f"Importing SVG: {svg_path}")
    
    # 0. Extract Textures and Clean SVG
    texture_mappings = {} # dict mapping SVG element ID string -> dict with texture info
    try:
        import xml.etree.ElementTree as ET
        import base64
        import tempfile
        import re

        ET.register_namespace('', 'http://www.w3.org/2000/svg')
        ET.register_namespace('xlink', 'http://www.w3.org/1999/xlink')
        
        tree = ET.parse(svg_path)
        root = tree.getroot()
        ns = ""
        if root.tag.startswith("{"):
            ns = root.tag.split("}", 1)[0] + "}"
            
        # Extract Textures from <pattern>
        patterns = {}
        for pat in root.findall(f".//{ns}pattern"):
            pat_id = pat.get("id")
            w = float(pat.get("width", "1.0"))
            h = float(pat.get("height", "1.0"))
            img_tag = pat.find(f"{ns}image")
            if img_tag is not None:
                href = img_tag.get("href") or img_tag.get("{http://www.w3.org/1999/xlink}href")
                if href and href.startswith("data:image/"):
                    try:
                        b64_data = href.split("base64,")[1]
                        img_bytes = base64.b64decode(b64_data)
                        tmp_path = os.path.join(tempfile.gettempdir(), f"tex_{pat_id}.png")
                        with open(tmp_path, "wb") as f_out:
                            f_out.write(img_bytes)
                        patterns[pat_id] = {"path": tmp_path, "w": w, "h": h}
                    except Exception as ex:
                        log(f"[WARN] Failed to parse base64 for pattern {pat_id}: {ex}")

        # Find elements using these patterns
        for el in root.iter():
            el_id = el.get("id")
            if not el_id: 
                continue
            style = el.get("style", "")
            fill = el.get("fill", "")
            used_pat = None
            if "fill:url(#tex_" in style:
                for p in patterns:
                    if f"url(#{p})" in style:
                        used_pat = p
                        break
            elif fill.startswith("url(#tex_"):
                for p in patterns:
                    if f"url(#{p})" in fill:
                        used_pat = p
                        break
            
            if used_pat:
                texture_mappings[el_id.lower()] = patterns[used_pat]
                
        # Remove all <image> tags from tree to prevent importer hang
        # Also remove patterns and propagate group IDs to children
        def process_node(node, tags_to_remove, parent_group=None):
            # Strip namespace from tag
            if '}' in node.tag:
                node.tag = node.tag.split('}', 1)[1]
            elif ':' in node.tag:
                node.tag = node.tag.split(':', 1)[1]
                
            node_id = node.get("id", "").lower()
            current_group = parent_group
            if node.tag == 'g' and node_id:
                current_group = node.get("id")
                
            # If leaf geometry without clear name
            if node.tag in ['rect', 'path', 'polygon', 'circle'] and current_group:
                # Force ID to start with group name so Blender names it correctly
                curr_id = node.get("id", "item")
                if current_group.lower() not in curr_id.lower():
                    node.set("id", f"{current_group}_{curr_id}")
                
            for child in list(node):
                if child.tag in tags_to_remove or (child.tag.split('}')[-1] if '}' in child.tag else child.tag.split(':')[-1]) in ['image', 'pattern']:
                    node.remove(child)
                else:
                    process_node(child, tags_to_remove, current_group)
                    
        process_node(root, [f"{ns}image", f"{ns}pattern", "image", "pattern"])
                    
        # Write clean SVG
        temp_svg = str(Path(svg_path).with_name('temp_blender_clean.svg'))
        tree.write(temp_svg, encoding="utf-8", xml_declaration=True)
        svg_path = temp_svg
        log(f"Extracted {len(patterns)} textures. Stripped namespaces and image/pattern tags.")
        
    except Exception as e:
        log(f"[WARN] Pre-process SVG failed: {e}")

    bpy.ops.import_curve.svg(filepath=svg_path)
    
    # 1. Scale All
    bpy.ops.object.select_all(action='SELECT')
    count = len(bpy.context.selected_objects)
    log(f"Imported {count} objects from SVG.")
    if count == 0:
        raise RuntimeError("SVG import produced 0 objects. Generated .blend would be empty.")
    
    # Calculate Target Scale
    # We want: Final Size (m) = Pixels * px_to_m
    # But Blender imports at arbitrary DPI-based size.
    # So we measure Imported Size, read Pixel Size, and compute Scale Factor.
    
    target_scale = args.xy_scale
    
    if args.px_to_m > 0 and target_scale == 1.0:
        try:
            import xml.etree.ElementTree as ET
            tree = ET.parse(svg_path)
            root = tree.getroot()
            
            # Extract Width from SVG
            w_str = root.get("width") or ""
            vbox = root.get("viewBox") or root.get("viewbox") or ""
            svg_px_w = 0.0
            
            if w_str:
                # Remove 'px', 'in', etc. assume px if number
                 clean_w = "".join(c for c in w_str if (c.isdigit() or c in ".-"))
                 if clean_w: svg_px_w = float(clean_w)
            
            if svg_px_w <= 0 and vbox:
                 parts = vbox.replace(",", " ").split()
                 if len(parts) >= 3:
                     # min_x, min_y, w, h
                     svg_px_w = float(parts[2])
            
            if svg_px_w > 0:
                # Measure Imported Width in Blender
                # Get bounds of all selected
                min_x = float('inf')
                max_x = float('-inf')
                for obj in bpy.context.selected_objects:
                    if obj.type not in ['CURVE', 'MESH']: continue
                    # Apply transforms to get world coords? Imported are usually identity.
                    # Bounding box is local.
                    # We need global bounds.
                    # Simple approx: obj.location.x +/- dims/2? 
                    # No, origin might be anywhere.
                    # Use bound_box corners transformed.
                    mw = obj.matrix_world
                    bbox = [mw @ Vector(corner) for corner in obj.bound_box]
                    for v in bbox:
                        if v.x < min_x: min_x = v.x
                        if v.x > max_x: max_x = v.x
                
                imported_w = max_x - min_x
                
                if imported_w > 0.001:
                    target_meter_w = svg_px_w * args.px_to_m
                    # Sanity Check: If target width is tiny (< 3m) for a whole floorplan, force a minimum
                    if target_meter_w < 3.0:
                        log(f"[WARN] Target width {target_meter_w}m seems too small. Forcing min 10m.")
                        target_scale = 10.0 / imported_w
                    else:
                        calculated_scale = target_meter_w / imported_w
                        log(f"Auto-Scaling: SVG_Px={svg_px_w}, Imported_W={imported_w:.4f}, Target_W={target_meter_w:.4f}m")
                        log(f"-> Calculated Scale Factor: {calculated_scale:.4f}")
                        target_scale = calculated_scale
                else:
                    log("[WARN] Imported objects have near-zero width. Skipping auto-scale.")
            else:
                 log("[WARN] Could not determine pixel width from SVG. Using default scale 1.0.")
                 
        except Exception as e:
            log(f"[ERROR] Auto-scaling failed: {e}") 
    
    if target_scale != 1.0:
        log(f"Applying final scale factor: {target_scale}")
        bpy.ops.transform.resize(value=(target_scale, target_scale, target_scale))
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

    # 2. Categorize & Helpers
    walls = []
    doors = []
    windows = []
    
    scene_objects = [o for o in bpy.context.scene.objects if o.type == 'CURVE' or o.type == 'MESH']
    log(f"Categorizing {len(scene_objects)} objects...")
    
    for obj in scene_objects:
        # Convert to Mesh
        if obj.type == 'CURVE':
            bpy.context.view_layer.objects.active = obj
            obj.select_set(True)
            
            # CRITICAL FIX: Ensure the curve is filled so Solidify creates an extruded solid volume, not a thick hollow outline
            try:
                obj.data.dimensions = '2D'
                obj.data.fill_mode = 'BOTH'
            except Exception as e:
                log(f"Failed to fill curve {obj.name}: {e}")
                
            bpy.ops.object.convert(target='MESH')
            obj.select_set(False)
            
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.origin_set(type='ORIGIN_GEOMETRY', center='BOUNDS')
        
        name = obj.name.lower()
        col_names = []
        try:
            col_names = [c.name.lower() for c in (obj.users_collection or [])]
        except Exception:
            col_names = []

        bucket = None
        try:
            if any('wall' in c for c in col_names):
                bucket = 'wall'
            elif any('door' in c for c in col_names):
                bucket = 'door'
            elif any('window' in c for c in col_names):
                bucket = 'window'
            elif any('floor' in c for c in col_names):
                bucket = 'floor'
        except Exception:
            bucket = None

        if bucket is None:
            if 'wall' in name:
                bucket = 'wall'
            elif 'door' in name:
                bucket = 'door'
            elif 'window' in name:
                bucket = 'window'
            elif 'floor' in name:
                bucket = 'floor'

        # Texturize mapping
        def is_match(obj_name, svg_id):
            if obj_name == svg_id: return True
            if obj_name.startswith(svg_id + "."): return True
            return False

        tid_match = None
        for tid in texture_mappings:
            if is_match(name, tid.lower()):
                tid_match = tid
                break

        if bucket == 'wall':
            walls.append(obj)
            try:
                obj.data.materials.clear() # CRITICAL: Remove any preexisting SVG imported materials
                if tid_match:
                    tinfo = texture_mappings[tid_match]
                    w_m = tinfo['w'] * args.px_to_m
                    h_m = tinfo['h'] * args.px_to_m
                    mat = get_or_create_texture_mat(f"TexMat_{tid_match}", tinfo['path'], w_m, h_m)
                    obj.data.materials.append(mat)
                else:
                    obj.data.materials.append(mat_wall)
            except Exception as e:
                log(f"Wall mat error: {e}")
        elif bucket == 'door':
            doors.append(obj)
        elif bucket == 'window':
            windows.append(obj)
        elif bucket == 'floor':
            try:
                if tid_match:
                    tinfo = texture_mappings[tid_match]
                    w_m = tinfo['w'] * args.px_to_m
                    h_m = tinfo['h'] * args.px_to_m
                    mat = get_or_create_texture_mat(f"TexMat_{tid_match}", tinfo['path'], w_m, h_m)
                    obj.data.materials.append(mat)
                else:
                    obj.data.materials.append(get_or_create_mat("Floor", (0.2, 0.2, 0.2, 1)))
                
                # Floor UV projection needed right away
                bpy.context.view_layer.objects.active = obj
                obj.select_set(True)
                bpy.ops.object.mode_set(mode='EDIT')
                bpy.ops.mesh.select_all(action='SELECT')
                bpy.ops.uv.cube_project(cube_size=1.0)
                bpy.ops.object.mode_set(mode='OBJECT')
                obj.select_set(False)
            except Exception as e:
                log(f"Floor process error: {e}")
            
    if len(walls) == 0 and len(scene_objects) > 0:
        walls = list(scene_objects)
        for obj in walls:
            try:
                obj.data.materials.append(mat_wall)
            except Exception:
                pass

    log(f"Found: Walls={len(walls)}, Doors={len(doors)}, Windows={len(windows)}")

    # Recenter and normalize imported geometry so the scene doesn't appear empty
    # (common when SVG import scale is extreme or objects are far from origin).
    def _get_world_bounds(objs):
        min_x = float('inf'); min_y = float('inf'); min_z = float('inf')
        max_x = float('-inf'); max_y = float('-inf'); max_z = float('-inf')
        any_pt = False
        for o in objs:
            if o.type not in ['MESH', 'CURVE']:
                continue
            mw = o.matrix_world
            try:
                bbox = [mw @ Vector(corner) for corner in o.bound_box]
            except Exception:
                continue
            for v in bbox:
                any_pt = True
                if v.x < min_x: min_x = v.x
                if v.y < min_y: min_y = v.y
                if v.z < min_z: min_z = v.z
                if v.x > max_x: max_x = v.x
                if v.y > max_y: max_y = v.y
                if v.z > max_z: max_z = v.z
        if not any_pt:
            return None
        return (min_x, min_y, min_z, max_x, max_y, max_z)

    bounds = _get_world_bounds(scene_objects)
    if bounds is None:
        raise RuntimeError("Imported SVG objects have no bounds; generated .blend would be empty.")

    min_x, min_y, min_z, max_x, max_y, max_z = bounds
    cx = (min_x + max_x) / 2.0
    cy = (min_y + max_y) / 2.0
    cz = (min_z + max_z) / 2.0
    size_x = max_x - min_x
    size_y = max_y - min_y
    size_z = max_z - min_z
    max_dim = max(size_x, size_y, size_z, 0.001)

    # Move geometry near origin (z on ground)
    dz_ground = -min_z
    for o in scene_objects:
        try:
            o.location.x -= cx
            o.location.y -= cy
            o.location.z += dz_ground
        except Exception:
            pass
    bpy.context.view_layer.update()

    # Normalize huge scenes down to a reasonable size to avoid viewport clipping.
    # If the footprint is > 200m, scale it down so max_dim ~= 50.
    if max_dim > 200.0:
        s = 50.0 / max_dim
        log(f"[WARN] Scene is extremely large (max_dim={max_dim:.3f}). Scaling by {s:.6f} to fit view.")
        bpy.ops.object.select_all(action='SELECT')
        bpy.ops.transform.resize(value=(s, s, s))
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        bpy.context.view_layer.update()

    # Ensure we have some mesh geometry (not just empty objects)
    mesh_objs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    total_verts = 0
    for o in mesh_objs:
        try:
            total_verts += len(o.data.vertices)
        except Exception:
            pass
    if total_verts == 0:
        raise RuntimeError("No mesh vertices found after SVG import/conversion; generated .blend would appear empty.")

    # Helper to create a Geometry Nodes modifier that assigns the material
    def create_wall_geo_nodes(mat_to_assign):
        gn_name = "Wall_Geo_Nodes_" + mat_to_assign.name[-10:]
        if gn_name in bpy.data.node_groups:
            return bpy.data.node_groups[gn_name]
            
        gn_tree = bpy.data.node_groups.new(gn_name, 'GeometryNodeTree')
        
        # Cross-version input/output node setup (handles Blender 3.x and 4.0+)
        if hasattr(gn_tree, "interface"):
            gn_tree.interface.new_socket(name="Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
            gn_tree.interface.new_socket(name="Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
        else:
            gn_tree.inputs.new('NodeSocketGeometry', "Geometry")
            gn_tree.outputs.new('NodeSocketGeometry', "Geometry")
            
        group_in = gn_tree.nodes.new('NodeGroupInput')
        group_out = gn_tree.nodes.new('NodeGroupOutput')
        
        set_mat = gn_tree.nodes.new('GeometryNodeSetMaterial')
        set_mat.inputs['Material'].default_value = mat_to_assign
        
        group_in.location = (-200, 0)
        set_mat.location = (0, 0)
        group_out.location = (200, 0)
        
        # Link Group In -> Set Material -> Group Out
        out_sock = group_in.outputs.get("Geometry") or group_in.outputs[0]
        in_sock = group_out.inputs.get("Geometry") or group_out.inputs[0]
        
        gn_tree.links.new(out_sock, set_mat.inputs['Geometry'])
        gn_tree.links.new(set_mat.outputs['Geometry'], in_sock)
        
        return gn_tree

    # 3. Process Walls (Extrude using Solidify modifier to avoid BMesh hangs on complex SVGs)
    log("Processing Walls...")
    for w in walls:
        try:
            bpy.context.view_layer.objects.active = w
            w.select_set(True)
            
            # Add solidify modifier 
            mod = w.modifiers.new("Solidify_Wall", type='SOLIDIFY')
            mod.thickness = WALL_H
            mod.offset = 1.0 # Grow UP from Z=0 (direction of face normals)
            
            # --- GEO NODES TEXTURE SETUP ---
            # Added per user request: setup Geometry Nodes on each wall
            target_mat = mat_wall
            if len(w.data.materials) > 0 and w.data.materials[0]:
                target_mat = w.data.materials[0]
                
            geo_nodes_tree = create_wall_geo_nodes(target_mat)
            geomod = w.modifiers.new("WallTexture_GeoNodes", type='NODES')
            geomod.node_group = geo_nodes_tree
            
            # ENSURE WALL IS VISIBLE
            w.hide_viewport = False
            w.hide_render = False
            w.hide_set(False)
            
            # Apply the modifiers so the geometry is permanent
            bpy.ops.object.modifier_apply(modifier=mod.name)
            bpy.ops.object.modifier_apply(modifier=geomod.name)
            
            # UV Project for textures
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_all(action='SELECT')
            bpy.ops.uv.cube_project(cube_size=1.0)
            bpy.ops.object.mode_set(mode='OBJECT')
            
            w.select_set(False)
        except Exception as e:
            log(f"Failed to extrude/setup wall {w.name}: {e}")

    # Helper: Smartly detect the width of a wall opening using ray-casting
    def find_smart_width(location, rotation_z, initial_width):
        """Analyze the space to find the actual gap between walls."""
        # orientation_vec is the vector pointing ALONG the width of the door
        # if rotation_z=0 (horizontal wall), width is along X
        # if rotation_z=90 (vertical wall), width is along Y
        dir_vec = Vector((math.cos(rotation_z), math.sin(rotation_z), 0))
        
        # Fire rays in both directions from the center
        start_pos = location.copy()
        start_pos.z = DOOR_H / 2.0  # Cast rays at mid-height
        
        def get_hit(dist_sign):
            direction = dir_vec * dist_sign
            # Use scene ray_cast to detect wall geometry
            res, hit_loc, _, _, hit_obj, _ = bpy.context.scene.ray_cast(
                bpy.context.view_layer.depsgraph, 
                start_pos, 
                direction, 
                distance=initial_width * 1.5 # Search slightly beyond initial width
            )
            # Only count as a hit if it's a wall or similar structural element
            if res and hit_obj:
                name = hit_obj.name.lower()
                if 'wall' in name or 'cube' in name: # fallback for generic names
                    return hit_loc
            return None

        hit_p = get_hit(1.0)
        hit_n = get_hit(-1.0)
        
        if hit_p and hit_n:
            detected_width = (hit_p - hit_n).length
            # Sanity check: if detected width is wildly different from SVG (e.g. > 50% larger), discard it
            if 0.5 * initial_width < detected_width < 1.5 * initial_width:
                return detected_width
        
        return initial_width

    # Helper: Snap to Nearest Wall
    def snap_and_orient(target_obj, height_offset=0, size_z=1.0, default_depth=0.2):
        t_loc = target_obj.location
        best_w = None
        best_dist = float('inf')
        # Threshold for snapping
        SNAP_THRESHOLD = 2.5 # Increased from 0.5 to 2.5 to find walls reliably
        
        for w in walls:
            # Check simple distance
            dist = (w.location - t_loc).length
            if dist < best_dist:
                best_dist = dist
                best_w = w
        
        log(f"  Snapping {target_obj.name}: Nearest wall {best_w.name if best_w else 'None'} at dist {best_dist:.3f}")
        
        is_rotated = False
        # Default thickness logic
        wall_thickness = default_depth 
        
        # Determine thickness from nearest wall regardless of distance
        if best_w:
            # Calculate tentative thickness
            tentative_thick = 0.2
            tentative_rot = False
            
            if best_w.dimensions.x > best_w.dimensions.y: # Wall Horz
                tentative_thick = best_w.dimensions.y
                if target_obj.dimensions.y > target_obj.dimensions.x: tentative_rot = True
            else: # Wall Vert
                tentative_thick = best_w.dimensions.x
                if target_obj.dimensions.x > target_obj.dimensions.y: tentative_rot = True
            
            # If within range, apply everything
            if best_dist <= SNAP_THRESHOLD:
                 wall_thickness = tentative_thick
                 is_rotated = tentative_rot
                 if tentative_rot:
                     target_obj.rotation_euler.z = math.radians(90)
                     log(f"  Rotated 90 (Wall is Vert/Horz aligned)")
            else:
                 # Too far to move/rotate safely, BUT use thickness so frame isn't buried
                 log(f"  {target_obj.name} is far ({best_dist:.3f}) but using nearest wall thickness {tentative_thick:.3f}")
                 wall_thickness = tentative_thick
                 best_w = None 
 
        # --- AGGRESSIVE VISIBILITY FIX ---
        # Ensure minimum thickness so frames can't be buried/thin
        # If walls are scaled weirdly, this guarantees visibility.
        MIN_THICKNESS = 0.15 # Reduced from 0.35 to 0.15 to prevent 'huge' windows
        if wall_thickness < MIN_THICKNESS:
            log(f"  Enforcing minimum thickness: {wall_thickness:.3f} -> {MIN_THICKNESS}")
            wall_thickness = MIN_THICKNESS

        bpy.context.view_layer.update()
        dims = target_obj.dimensions
        
        opening_width = max(dims.x, dims.y)
        opening_depth = min(dims.x, dims.y)
        
        # SMART WIDTH DETECTION: Try to find the exact gap in 3D space
        rot_val = target_obj.rotation_euler.z
        smart_w = find_smart_width(t_loc, rot_val, opening_width)
        if abs(smart_w - opening_width) > 0.001:
            log(f"  Smart Width: Adjusted {opening_width:.3f} -> {smart_w:.3f}")
            opening_width = smart_w

        # Cut depth must be thicker than wall
        cut_depth = wall_thickness + 0.5
        log(f"  FinalDims: w={opening_width:.3f}, d={opening_depth:.3f}, CutDepth={cut_depth:.3f}")
        
        return opening_width, cut_depth, is_rotated, best_w, wall_thickness

    # 4. Process Doors
    log("Processing Doors...")
    for d in doors:
        log(f"Processing door {d.name} at {d.location}")
        try:
            # Ensure we are in object mode for creation operators
            if bpy.context.object and bpy.context.object.mode != 'OBJECT':
                bpy.ops.object.mode_set(mode='OBJECT')
                
            width, cut_depth, rotated, wall, w_thick = snap_and_orient(d, 0, DOOR_H, args.door_depth)
            loc = d.location.copy()
            
            if width <= 0:
                log(f"  [WARN] Door {d.name} has zero width, skipping.")
                continue
            
            # --- CUTTER ---
            bpy.ops.mesh.primitive_cube_add()
            cutter = bpy.context.active_object
            cutter.name = "Cutter_Door_" + d.name
            
            if rotated: cutter.rotation_euler.z = math.radians(90)
            
            cutter.location = (loc.x, loc.y, DOOR_H / 2)
            
            if wall:
                if wall.dimensions.x > wall.dimensions.y: # Horz
                    cutter.rotation_euler.z = 0
                    cutter.scale = (width / 2, cut_depth / 2, DOOR_H / 2)
                else: # Vert
                    cutter.rotation_euler.z = math.radians(90)
                    cutter.scale = (cut_depth / 2, width / 2, DOOR_H / 2)
            else:
                 # Use detected thickness (or default)
                 if rotated:
                     cutter.scale = (w_thick / 2, width / 2, DOOR_H / 2)
                 else:
                     cutter.scale = (width / 2, w_thick / 2, DOOR_H / 2)

            cutter.display_type = 'WIRE'
            cutter.hide_viewport = True
            cutter.hide_render = True
            
            # Apply Boolean to wall
            if wall:
                log(f"  Applying Boolean Cut to {wall.name}")
                mod = wall.modifiers.new(name="BoolCut", type='BOOLEAN')
                mod.object = cutter
                mod.operation = 'DIFFERENCE'
                mod.solver = 'EXACT'
            
            # --- HIGH QUALITY ASSET IMPORT ---
            asset_path = find_architectural_asset("door")
            if asset_path:
                # Door is usually on ground (z=0)
                # target depth is wall thickness
                import_and_align_asset(
                    asset_path, 
                    f"Door_{d.name}", 
                    Vector((loc.x, loc.y, 0)), 
                    cutter.rotation_euler.z, 
                    width, 
                    w_thick, 
                    DOOR_H
                )
            else:
                log(f"  No door asset found, leaving opening empty.")
            
            # Clean up the original SVG object
            bpy.data.objects.remove(d, do_unlink=True)
            
        except Exception as e:
            log(f"  Error processing door {d.name if hasattr(d, 'name') else 'unknown'}: {e}")

    # 5. Process Windows
    log("Processing Windows...")
    for win in windows:
        log(f"Processing window {win.name} at {win.location}")
        try:
            # Ensure we are in object mode
            if bpy.context.object and bpy.context.object.mode != 'OBJECT':
                bpy.ops.object.mode_set(mode='OBJECT')
                
            width, cut_depth, rotated, wall, w_thick = snap_and_orient(win, WINDOW_SILL, WINDOW_H, args.window_depth)
            loc = win.location.copy()
            
            if width <= 0:
                log(f"  [WARN] Window {win.name} has zero width, skipping.")
                continue
            
            cutter = bpy.ops.mesh.primitive_cube_add()
            cutter = bpy.context.active_object
            cutter.name = "Cutter_Window_" + win.name
            cutter.location = (loc.x, loc.y, WINDOW_SILL + WINDOW_H / 2)
            
            if wall:
                if wall.dimensions.x > wall.dimensions.y: # Horz Wall
                    cutter.rotation_euler.z = 0
                    cutter.scale = (width/2, cut_depth/2, WINDOW_H/2)
                else: # Vert Wall
                    cutter.rotation_euler.z = math.radians(90)
                    cutter.scale = (cut_depth/2, width/2, WINDOW_H/2)
            else:
                if rotated:
                    cutter.rotation_euler.z = math.radians(90)
                    cutter.scale = (cut_depth/2, width/2, WINDOW_H/2)
                else:
                    cutter.scale = (width/2, cut_depth/2, WINDOW_H/2)
            
            cutter.display_type = 'WIRE'
            cutter.hide_viewport = True
            cutter.hide_render = True
            
            # Apply Boolean to wall
            if wall:
                log(f"  Applying Boolean Cut to {wall.name}")
                mod = wall.modifiers.new(name="BoolCutWin", type='BOOLEAN')
                mod.object = cutter
                mod.operation = 'DIFFERENCE'
                mod.solver = 'EXACT'
                
            # --- HIGH QUALITY ASSET IMPORT ---
            asset_path = find_architectural_asset("window")
            if asset_path:
                import_and_align_asset(
                    asset_path, 
                    f"Window_{win.name}", 
                    cutter.location, # Windows use cutter center (sill + height/2)
                    cutter.rotation_euler.z, 
                    width, 
                    w_thick, 
                    WINDOW_H
                )
            else:
                log(f"  No window asset found, leaving opening empty.")

            # Clean up the original SVG window object
            bpy.data.objects.remove(win, do_unlink=True)
            
        except Exception as e:
            log(f"  Error processing window {win.name if hasattr(win, 'name') else 'unknown'}: {e}")

else:
    log("SVG path not found or empty.")

# --- ENHANCED LIGHTING & RENDER SETTINGS ---
try:
    log("Applying Smart Lighting...")
    scene = bpy.context.scene
    bpy.ops.object.select_all(action='DESELECT')
    
    # Enable Eevee features for viewport/render quality 
    # Compatibility: EEVEE_NEXT is 4.2+, EEVEE is < 4.2
    v = bpy.app.version
    if v[0] >= 4 and v[1] >= 2:
        scene.render.engine = 'BLENDER_EEVEE_NEXT' 
    else:
        scene.render.engine = 'BLENDER_EEVEE'
        
    if hasattr(scene.eevee, "use_gtao"):
        scene.eevee.use_gtao = True # Ambient Occlusion
    if hasattr(scene.eevee, "use_ssr"):
        scene.eevee.use_ssr = True # Screen Space Reflections
    
    # World Lighting (Ambient)
    if scene.world:
        scene.world.use_nodes = True
        bg = scene.world.node_tree.nodes.get("Background")
        if bg:
            bg.inputs['Color'].default_value = (0.7, 0.8, 0.9, 1.0)
            bg.inputs['Strength'].default_value = 0.5
        
    # Calculate scene bounds for smart placement
    all_meshes = [o for o in scene.objects if o.type == 'MESH']
    
    # Fallback bounds if no meshes found
    cx, cy, sx, sy, max_dim = 0, 0, 10, 10, 10
    
    if all_meshes:
        try:
            min_x = min((o.location.x - o.dimensions.x/2 for o in all_meshes))
            max_x = max((o.location.x + o.dimensions.x/2 for o in all_meshes))
            min_y = min((o.location.y - o.dimensions.y/2 for o in all_meshes))
            max_y = max((o.location.y + o.dimensions.y/2 for o in all_meshes))
            
            cx = (min_x + max_x) / 2
            cy = (min_y + max_y) / 2
            sx = max(max_x - min_x, 1.0)
            sy = max(max_y - min_y, 1.0)
            max_dim = max(sx, sy, 5.0)
        except Exception as e:
            log(f"Bounds calc failed: {e}")

    # 1. Main Sun Light (Key)
    bpy.ops.object.light_add(type='SUN', location=(cx, cy, 10))
    sun = bpy.context.active_object
    sun.name = "Sun_Key"
    sun.data.energy = 1.5 # Reduced energy for realistic contrast
    sun.data.angle = math.radians(5.0) # Softer shadows
    sun.rotation_euler = (math.radians(45), 0, math.radians(45))
    
    # 2. Intelligent Room Lighting (Point Lights)
    room_centers = []
    step_size = 2.5 # Less dense grid to reduce total light count
    
    # We will cast rays straight down to find the floor
    start_x = min_x
    end_x = max_x
    start_y = min_y
    end_y = max_y
    
    def is_inside(p):
        """Cast 4 horizontal rays. If it hits something in at least 3 directions, consider it enclosed."""
        hit_count = 0
        for d in [Vector((1,0,0)), Vector((-1,0,0)), Vector((0,1,0)), Vector((0,-1,0))]:
            res, hit_loc, _, _, hit_obj, _ = bpy.context.scene.ray_cast(
                bpy.context.view_layer.depsgraph, p, d, distance=50.0
            )
            if res and hit_obj:
                hit_count += 1
        return hit_count >= 3
        
    def check_line_of_sight(p1, p2):
        """Check if p1 can see p2 without hitting a wall"""
        direction = p2 - p1
        dist = direction.length
        if dist < 0.01: return True
        direction.normalize()
        res, hit_loc, _, _, hit_obj, _ = bpy.context.scene.ray_cast(
            bpy.context.view_layer.depsgraph, p1, direction, distance=dist
        )
        if res and hit_obj:
            if 'wall' in hit_obj.name.lower():
                return False
        return True

    # Use a low height for raycasting (below windows) to reliably hit walls
    ray_h = 0.5
    light_z = WALL_H - 0.2 if 'WALL_H' in globals() else 2.5
    
    lx = start_x
    while lx <= end_x:
        ly = start_y
        while ly <= end_y:
            test_loc = Vector((lx, ly, ray_h))
            
            # Cast ray straight down from above to see if there is a floor
            res, hit_loc, _, _, hit_obj, _ = bpy.context.scene.ray_cast(
                bpy.context.view_layer.depsgraph,
                test_loc,
                Vector((0, 0, -1)),
                distance=ray_h + 1.0
            ) 
            
            # If we hit a floor/mesh that isn't a wall
            if res and hit_obj and 'wall' not in hit_obj.name.lower():
                # Check if it's inside the house
                if is_inside(test_loc):
                    in_known_room = False
                    for rc in room_centers:
                        if check_line_of_sight(test_loc, Vector((rc.x, rc.y, ray_h))):
                            in_known_room = True
                            break
                    
                    if not in_known_room:
                        room_centers.append(Vector((lx, ly, light_z)))
                        
                        bpy.ops.object.light_add(type='POINT', location=(lx, ly, light_z))
                        bulb = bpy.context.active_object
                        bulb.name = f"RoomLight_{len(room_centers)}"
                        bulb.data.energy = 15.0 # Very soft ambient bulb
                        bulb.data.color = (1.0, 0.9, 0.8) # Warm tungsten color
                        bulb.data.shadow_soft_size = 0.5 # Soft shadows
            
            ly += step_size
        lx += step_size
            
    # 3. Simple Camera
    cam_dist = max_dim * 1.8
    bpy.ops.object.camera_add(location=(cx - cam_dist, cy - cam_dist, cam_dist))
    cam = bpy.context.active_object
    cam.name = "SmartCamera"
    scene.camera = cam
    
    # Point at center
    direction = Vector((cx, cy, 0)) - cam.location
    cam.rotation_euler = direction.to_track_quat('-Z', 'Y').to_euler()
    cam.data.lens = 35
    cam.data.clip_start = 0.1
    cam.data.clip_end = cam_dist * 20
    
    log(f"Smart Lighting applied. Center: ({cx:.2f}, {cy:.2f}), Dim: {max_dim:.2f}, Engine: {scene.render.engine}")

except Exception as e:
    log(f"[CRITICAL] Lighting failed: {e}")

# --- SAVE ---
if args.out:
    log(f"Saving blend: {args.out}")
    bpy.ops.wm.save_as_mainfile(filepath=args.out)

if args.glb:
    log(f"Exporting GLB: {args.glb}")
    bpy.ops.export_scene.gltf(filepath=args.glb, export_format='GLB')
    
log("Done.")
if log_file: log_file.close()
