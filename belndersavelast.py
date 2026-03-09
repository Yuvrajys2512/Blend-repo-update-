"""
Blender scene builder for floorplan SVGs.

Expected SVG structure (axis-aligned rectangles only):
- <g id="wall">    <rect id="wall-####" x y width height /> ... </g>
- <g id="door">    <rect id="door-####" x y width height /> ... </g>
- <g id="window">  <rect id="window-####" x y width height /> ... </g>

Usage from command line (recommended):
- blender -b -P OWN/blendercall.py -- --svg c:/.../fixeda.svg --out c:/.../scene.blend \
    --wall_h 3.0 --px_to_m 0.01 

If you run it with a normal Python (without bpy), it will AUTO-LAUNCH Blender
with default paths so you don't need any CLI.
"""

import os
import sys
import logging
import argparse
import subprocess
import shutil
import math
import xml.etree.ElementTree as ET
import json
from pathlib import Path
from typing import List, Dict, Tuple, Optional, Any, Union
from collections import defaultdict

# Fix Windows console encoding to handle UTF-8/emojis
if sys.platform == 'win32':
    try:
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')
    except Exception:
        pass  # If this fails, continue anyway

# Ensure all prints flush immediately so logs stream live
import builtins as _builtins
def _print_flush(*args, **kwargs):
    kwargs.setdefault('flush', True)
    return _builtins.print(*args, **kwargs)
print = _print_flush

# Try to import Blender modules
try:
    import bpy
    import bmesh
    import mathutils
    from mathutils import Vector, Matrix
    BLENDER_AVAILABLE = True
except ImportError:
    BLENDER_AVAILABLE = False

# Set up logging
logging.basicConfig(
    level=logging.INFO,
    format='[%(levelname)-8s] %(message)s',
    handlers=[
        logging.StreamHandler(stream=sys.stdout),
        logging.FileHandler('floorplan_import.log', mode='w')
    ]
)
logger = logging.getLogger(__name__)


def parse_svg_rects(svg_path: Path):
    logger.info(f"Parsing SVG: {svg_path}")
    logger.info(f"SVG file size: {svg_path.stat().st_size / 1024:.1f} KB")
    try:
        tree = ET.parse(str(svg_path))
        root = tree.getroot()
    except ET.ParseError as e:
        print(f"[error] Failed to parse SVG: {e}")
        return 0, [], [], []
    except Exception as e:
        print(f"[error] Unexpected error reading SVG: {e}")
        return 0, [], [], []

    def get_rects_in_group(group_id):
        rects = []
        group_count = 0
        rect_count = 0
        
        logger.info(f"\nSearching for group: {group_id}")
        groups = list(root.findall(f".//{{*}}g[@id='{group_id}']")) or list(root.findall(f".//{{*}}g[contains(@id,'{group_id.lower()}')]"))
        
        if not groups:
            logger.warning(f"No group found with id containing '{group_id}'. Available groups:")
            for g in root.findall(".//{*}g"):
                if 'id' in g.attrib:
                    logger.warning(f"  - {g.attrib['id']}")
            return rects
            
        for g in groups:
                group_count += 1
                for i, r in enumerate(g.findall(".//{*}rect")):
                    rect_id = r.attrib.get("id", f"{group_id}_{i}")
                    
                    # Skip transformed elements
                    if r.attrib.get("transform"):
                        print(f"[debug] Skipping transformed {rect_id}")
                        continue
                        
                    try:
                        # Parse dimensions with validation
                        x = float(r.attrib.get("x", 0.0))
                        y = float(r.attrib.get("y", 0.0))
                        w = abs(float(r.attrib.get("width", 0.0)))
                        h = abs(float(r.attrib.get("height", 0.0)))
                        
                        # Log detailed info for first few elements
                        if rect_count < 5:  # Only log first few to avoid spam
                            logger.debug(f"  Rect {rect_id}: ({x}, {y}) {w}x{h} px")
                        
                        # Skip zero or negative dimensions
                        if w <= 0 or h <= 0:
                            print(f"[debug] Skipping {rect_id}: Invalid dimensions {w:.2f}x{h:.2f}")
                            continue
                            
                        # Calculate aspect ratio to detect wall orientation
                        aspect = max(w, h) / (min(w, h) or 1)
                        is_horizontal = w > h
                        
                        # Adjust wall thickness if needed
                        min_wall_thickness = 5.0  # Minimum wall thickness in pixels
                        if is_horizontal and h < min_wall_thickness:
                            h = min_wall_thickness
                        elif not is_horizontal and w < min_wall_thickness:
                            w = min_wall_thickness
                            
                        rects.append({
                            "id": rect_id,
                            "x": x, "y": y, 
                            "w": w, "h": h,
                            "aspect": aspect,
                            "is_horizontal": is_horizontal,
                            "original_w": float(r.attrib.get("width", 0.0)),
                            "original_h": float(r.attrib.get("height", 0.0))
                        })
                        rect_count += 1
                        
                    except (ValueError, TypeError) as e:
                        print(f"[warn] Invalid rect {rect_id}: {e}")
                        continue
                        
        print(f"[debug] Found {rect_count} rectangles in {group_id} group")
        return rects

    # Get SVG dimensions
    svg_w, svg_h = None, None
    
    # Try to get from width/height attributes
    try:
        svg_w = float(root.attrib.get("width", 0))
        svg_h = float(root.attrib.get("height", 0))
    except (ValueError, TypeError):
        pass
        
    # Try to get from viewBox
    if svg_w is None or svg_h is None:
        try:
            viewbox = root.attrib.get("viewBox")
            if viewbox:
                _, _, w, h = map(float, viewbox.split())
                svg_w = svg_w or w
                svg_h = svg_h or h
        except Exception as e:
            logger.warning(f"Could not parse viewBox: {e}")
    
    # Fallback to finding max dimensions from all elements
    if svg_w is None or svg_h is None:
        logger.warning("Could not determine SVG dimensions, calculating from content...")
        all_x, all_y = [], []
        for elem in root.iter():
            if 'x' in elem.attrib:
                all_x.append(float(elem.attrib['x']))
            if 'y' in elem.attrib:
                all_y.append(float(elem.attrib['y']))
            if 'width' in elem.attrib:
                all_x.append(float(elem.attrib['x']) + float(elem.attrib['width']))
            if 'height' in elem.attrib:
                all_y.append(float(elem.attrib['y']) + float(elem.attrib['height']))
        
        if all_x and all_y:
            svg_w = max(all_x) - min(all_x)
            svg_h = max(all_y) - min(all_y)
            logger.info(f"Calculated SVG dimensions from content: {svg_w:.1f}x{svg_h:.1f}")
    
    if svg_w is None or svg_h is None:
        svg_w = svg_w or 1000.0
        svg_h = svg_h or 1000.0
        logger.warning(f"Using default SVG dimensions: {svg_w}x{svg_h}")
    
    logger.info(f"SVG dimensions: {svg_w:.1f}x{svg_h:.1f} pixels")
    
    # Log first few elements for debugging
    logger.debug("\nFirst few elements in SVG:")
    for i, elem in enumerate(root):
        if i >= 5:  # Only show first 5 elements
            logger.debug("  ...")
            break
        attrs = ' '.join(f'{k}="{v}"' for k, v in elem.attrib.items())
        logger.debug(f"  <{elem.tag} {attrs}>...")

    walls = get_rects_in_group("wall")
    doors = get_rects_in_group("door")
    windows = get_rects_in_group("window")
    return svg_h, walls, doors, windows


def run_outside_blender():
    """Run this script inside Blender with the correct arguments."""
    print("\n[info] Running outside of Blender, launching Blender...")
    
    # Get the path to this script
    script_path = Path(__file__).resolve()
    project_root = script_path.parents[1]
    
    # Default paths and parameters
    svg_default = project_root / "post.svg"
    out_default = project_root / "floorplan.blend"
    wall_h = 3.0
    px_to_m = 0.01
    door_depth = 0.02
    window_depth = 0.02
    door_height = 2.1
    window_sill = 1.0
    window_head = 2.1
    
    # Try to find Blender executable
    blender_exe = None
    
    # 1. Check common Blender installation paths on Windows
    program_files = os.environ.get('ProgramFiles', 'C:\\Program Files')
    program_files_x86 = os.environ.get('ProgramFiles(x86)', 'C:\\Program Files (x86)')
    
    # Check both Program Files directories for Blender installations
    blender_paths = [
        # Check for specific versions first
        Path(program_files) / "Blender Foundation" / "Blender 4.5" / "blender.exe",
        Path(program_files) / "Blender Foundation" / "Blender 4.4" / "blender.exe",
        Path(program_files) / "Blender Foundation" / "Blender 4.0" / "blender.exe",
        Path(program_files) / "Blender Foundation" / "Blender" / "blender.exe",
        # Check Program Files (x86) as well
        Path(program_files_x86) / "Blender Foundation" / "Blender 4.5" / "blender.exe",
        Path(program_files_x86) / "Blender Foundation" / "Blender 4.4" / "blender.exe",
        Path(program_files_x86) / "Blender Foundation" / "Blender 4.0" / "blender.exe",
        Path(program_files_x86) / "Blender Foundation" / "Blender" / "blender.exe",
    ]
    
    # 2. Check if Blender is in PATH
    blender_in_path = shutil.which("blender")
    if blender_in_path:
        blender_paths.insert(0, Path(blender_in_path))
    
    # 3. Check BLENDER_EXE environment variable
    if "BLENDER_EXE" in os.environ:
        blender_paths.insert(0, Path(os.environ["BLENDER_EXE"]))
    
    # Find the first existing Blender executable
    for path in blender_paths:
        if path.exists():
            blender_exe = path
            break
    
    if not blender_exe:
        print("\n[error] Could not find Blender installation. Please do one of the following:")
        print("1. Install Blender from https://www.blender.org/download/")
        print("2. Add Blender to your system PATH")
        print("3. Set the BLENDER_EXE environment variable to point to your Blender executable")
        print("\nExample (Command Prompt):")
        print(f'  setx BLENDER_EXE "C:\\Program Files\\Blender Foundation\\Blender 4.5\\blender.exe"')
        print("\nExample (PowerShell):")
        print('  [System.Environment]::SetEnvironmentVariable("BLENDER_EXE", "C:\\Program Files\\Blender Foundation\\Blender 4.5\\blender.exe", [System.EnvironmentVariableTarget]::User)')
        return
    
    print(f"[info] Found Blender at: {blender_exe}")
    
    # Default materials directory (if exists)
    materials_default = project_root / "assets" / "materials"
    if not materials_default.exists():
        alt = project_root / "materials"
        if alt.exists():
            materials_default = alt
    # Build the command to run Blender with this script
    cmd = [
        str(blender_exe),
        "--background",  # Run in background (no UI)
        "--python", str(script_path),  # Run this script
        "--",  # Pass remaining arguments to the script
        "--svg", str(svg_default),
        "--out", str(out_default),
        "--wall_h", str(wall_h),
        "--px_to_m", str(px_to_m),
        "--door_depth", str(door_depth),
        "--window_depth", str(window_depth),
        "--door_height", str(door_height),
        "--window_sill", str(window_sill),
        "--window_head", str(window_head),
        # Cinematic defaults for convenience when launching from Python
        "--cinematic", "1",
        "--samples", "1024",
        "--volumetric", "1",
        "--sun_angle", "0.8",
        "--dof_fstop", "4.0",
        # Materials defaults
        "--materials_dir", str(materials_default) if materials_default.exists() else "",
        "--mat_style", "modern",
    ]
    
    print("\n[info] Running command:")
    print(" " + " ".join(f'"{arg}"' if ' ' in str(arg) else str(arg) for arg in cmd))
    
    try:
        # Run Blender with the script and STREAM output live
        with subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding='utf-8',
            errors='replace',  # Replace problematic characters instead of crashing
            bufsize=1,
        ) as proc:
            for line in proc.stdout:
                if not line:
                    continue
                print(f"[blender] {line.rstrip()}")
            ret = proc.wait()
        if ret == 0:
            print(f"\n[info] Success! Output saved to: {out_default}")
        else:
            print(f"\n[error] Blender failed with exit code {ret}")
            
    except Exception as e:
        print(f"\n[error] Failed to run Blender: {e}")
        print("Please make sure Blender is properly installed and the path is correct.")


def build_scene(
    svg_path: Path,
    out_blend: Path,
    wall_h: float,
    px_to_m: float,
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
):
    # Debug info
    print("\n=== Starting Scene Build ===")
    print(f"SVG Path: {svg_path}")
    print(f"Output: {out_blend}")
    print(f"Wall Height: {wall_h}m, PX to M: {px_to_m}, Door Depth: {door_depth}, Window Depth: {window_depth}")
    
    try:
        import bpy
        import math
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
        print(f"[error] Failed to import required modules: {e}")
        run_outside_blender()
        return

    # Clean scene and setup
    print("\n[1/6] Setting up scene...")
    bpy.ops.wm.read_homefile(use_empty=True)
    
    # Create debug collection
    debug_coll = bpy.data.collections.new("Debug")
    bpy.context.scene.collection.children.link(debug_coll)
    
    # Create debug materials
    debug_mats = {
        'wall': setup_debug_material("DebugWall", (0.8, 0.8, 0.8, 1.0)),
        'door': setup_debug_material("DebugDoor", (0.2, 0.8, 0.2, 0.7)),
        'window': setup_debug_material("DebugWindow", (0.2, 0.6, 0.8, 0.5)),
        'error': setup_debug_material("DebugError", (1.0, 0.0, 0.0, 0.8))
    }

    # Parse SVG
    print("\n[2/6] Parsing SVG...")
    svg_h, walls, doors, windows = parse_svg_rects(svg_path)
    
    # Debug: Print element counts
    print(f"Found: {len(walls)} walls, {len(doors)} doors, {len(windows)} windows")
    # Structured debug data container
    debug_data = {
        'svg_path': str(svg_path),
        'out_blend': str(out_blend),
        'px_to_m': px_to_m,
        'wall_h': wall_h,
        'door_height': door_height,
        'window_sill': window_sill,
        'window_head': window_head,
        'counts': {'walls': len(walls), 'doors': len(doors), 'windows': len(windows)},
        'walls': [],
        'openings': []
    }
    
    if not walls:
        print(f"[error] No valid wall rectangles found in {svg_path}")
        # Create a debug cube at origin to help diagnose empty scenes
        create_debug_cube((0, 0, 0), size=1.0, color=(1, 0, 0, 1))
        return

    # Units and scene setup
    scene = bpy.context.scene
    scene.unit_settings.system = 'METRIC'
    scene.unit_settings.scale_length = 1.0

    # Auto-scale from wall thickness if requested (px_to_m<=0)
    if px_to_m is None or px_to_m <= 0:
        import statistics
        thickness_px = []
        for w in walls:
            thickness_px.append(min(float(w['w']), float(w['h'])))
        if thickness_px:
            median_t = max(1.0, statistics.median(thickness_px))
            target_m = 0.20  # assume 20 cm typical wall thickness
            px_to_m = target_m / median_t
            print(f"[info] Auto px_to_m computed: {px_to_m:.6f} (median wall px={median_t:.2f} -> {target_m} m)")
        else:
            px_to_m = 0.01

    # Collections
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
    # Ensure collections are visible in viewport and render
    for _coll in (coll_walls, coll_doors, coll_windows, coll_openings, coll_lights, coll_cameras):
        try:
            _coll.hide_viewport = False
        except Exception:
            pass
        try:
            _coll.hide_render = False
        except Exception:
            pass

    # Helpers
    def svg_rect_to_world(rect, flip_y=True):
        """Convert SVG rectangle coordinates to Blender world coordinates.
        
        Args:
            rect: Dictionary with x, y, w, h
            flip_y: If True, flip Y coordinate (SVG top-left to Blender bottom-left)
            
        Returns:
            Tuple of (center_x, center_y, size_x, size_y) in world units
        """
        # Get rectangle dimensions in meters
        w_m = rect["w"] * px_to_m
        h_m = rect["h"] * px_to_m
        
        # Calculate center position
        center_x = (rect["x"] + rect["w"] / 2.0) * px_to_m
        
        # Handle Y coordinate flipping
        if flip_y:
            # SVG Y is top-down, Blender is bottom-up
            center_y = (svg_h - (rect["y"] + rect["h"] / 2.0)) * px_to_m
        else:
            center_y = (rect["y"] + rect["h"] / 2.0) * px_to_m
            
        # Ensure non-zero dimensions
        w_m = max(1e-6, w_m)
        h_m = max(1e-6, h_m)
        
        logger.debug(f"Converted rect: ({rect['x']:.1f}, {rect['y']:.1f}) {rect['w']:.1f}x{rect['h']:.1f}px "
                   f"-> ({center_x:.3f}, {center_y:.3f}) {w_m:.3f}x{h_m:.3f}m")
        
        return center_x, center_y, w_m, h_m

    def make_box(name: str, x: float, y: float, sx: float, sy: float, h: float):
        """Create a box with the given dimensions and return it.
        
        Legacy mode: create world-space vertices (origin at world 0), as used in the
        earlier pipeline. Otherwise, create LOCAL geometry centered at origin and
        place the object at (x, y, h/2).
        
        Args:
            name: Name for the new object
            x, y: Desired world center position in XY (meters)
            sx, sy: Size in x and y dimensions (meters)
            h: Height (meters)
            
        Returns:
            The created Blender object
        """
        logger.info(f"Creating box '{name}': pos=({x:.3f}, {y:.3f}), size=({sx:.3f}, {sy:.3f}, {h:.3f})m")
        
        # Ensure minimum dimensions to prevent zero-volume objects
        min_dim = 0.001  # 1mm minimum dimension
        sx = max(sx, min_dim)
        sy = max(sy, min_dim)
        h = max(h, min_dim)
        
        # Create a new mesh
        mesh = bpy.data.meshes.new(name=name)
        
        # Half dimensions
        sx2, sy2, h2 = sx/2, sy/2, h/2
        
        if 'LEGACY_MODE' in globals() and LEGACY_MODE:
            # Legacy: world-space verts, bottom at Z=0..h
            verts = [
                (x-sx2, y-sy2, 0.0),
                (x+sx2, y-sy2, 0.0),
                (x-sx2, y+sy2, 0.0),
                (x+sx2, y+sy2, 0.0),
                (x-sx2, y-sy2, h),
                (x+sx2, y-sy2, h),
                (x-sx2, y+sy2, h),
                (x+sx2, y+sy2, h),
            ]
            faces = [(0,1,3,2),(4,5,7,6),(0,1,5,4),(2,3,7,6),(0,2,6,4),(1,3,7,5)]
            mesh.from_pydata(verts, [], faces)
            mesh.update(calc_edges=True)
            obj = bpy.data.objects.new(name, mesh)
        else:
            # Local: centered at origin, then place
            verts = [
                (-sx2, -sy2, -h2),
                ( sx2, -sy2, -h2),
                (-sx2,  sy2, -h2),
                ( sx2,  sy2, -h2),
                (-sx2, -sy2,  h2),
                ( sx2, -sy2,  h2),
                (-sx2,  sy2,  h2),
                ( sx2,  sy2,  h2),
            ]
            faces = [(0,1,3,2),(4,5,7,6),(0,1,5,4),(2,3,7,6),(0,2,6,4),(1,3,7,5)]
            mesh.from_pydata(verts, [], faces)
            mesh.update(calc_edges=True)
            obj = bpy.data.objects.new(name, mesh)
            obj.location = (x, y, h2)
        
        # Add custom properties for debugging
        obj['original_name'] = name
        obj['position'] = (x, y, h/2)
        obj['dimensions'] = (sx, sy, h)
        
        return obj

    # Aim any object so its local -Z axis points at the given world-space target
    def _aim_at(obj, target_xyz):
        try:
            tgt = Vector((float(target_xyz[0]), float(target_xyz[1]), float(target_xyz[2])))
            direction = tgt - obj.location
            if direction.length == 0:
                return
            quat = direction.normalized().to_track_quat('-Z', 'Y')
            obj.rotation_euler = quat.to_euler()
        except Exception:
            pass

    # Create wall solids with validation
    logger.info("\n[3/6] Creating walls...")
    wall_objs = []
    skipped_walls = 0
    
    # Clean up any existing objects first
    bpy.ops.object.select_all(action='DESELECT')
    for obj in bpy.data.objects:
        if obj.name.startswith(('wall_', 'Label_', 'debug_', 'grid', 'Door_', 'door_', 'Window_', 'window_', 'Openings')):
            obj.select_set(True)
    bpy.ops.object.delete()
    
    # Clear any existing meshes to prevent memory leaks
    for mesh in bpy.data.meshes:
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)
    
    # Get or create collections
    def get_or_create_collection(name, parent=None):
        if name in bpy.data.collections:
            return bpy.data.collections[name]
        coll = bpy.data.collections.new(name)
        (parent or bpy.context.scene.collection).children.link(coll)
        return coll
    
    # Set up collections
    walls_coll = get_or_create_collection("Walls")
    debug_coll = get_or_create_collection("Debug")
    
    # Clean up any existing objects
    bpy.ops.object.select_all(action='DESELECT')
    for obj in bpy.data.objects:
        if obj.name.startswith(('wall_', 'Label_', 'debug_', 'grid', 'Door_', 'door_', 'Window_', 'window_', 'Openings')):
            obj.select_set(True)
    bpy.ops.object.delete()
    
    # Debug: Create a floor grid for reference
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=20, y_subdivisions=20, size=20, 
                                  enter_editmode=False, location=(10, 10, 0))
    grid = bpy.context.active_object
    grid.name = "debug_grid"
    grid.display_type = 'WIRE'
    grid.hide_render = True
    # Hide in viewport to prevent confusion with the floor plane
    try:
        grid.hide_set(True)
        grid.hide_viewport = True
    except Exception:
        pass

    # Re-aim window fill lights to the interior center so they point correctly after recentering
    try:
        for _obj in list(coll_lights.objects):
            if getattr(_obj, 'type', None) == 'LIGHT' and _obj.name.startswith('WinFill_'):
                _aim_at(_obj, (0.0, 0.0, max(window_sill + 1.0, wall_h * 0.6)))
    except Exception:
        pass
    debug_coll.objects.link(grid)
    if grid.name in bpy.context.collection.objects:
        bpy.context.collection.objects.unlink(grid)
    
    # Calculate stats and find most common wall thickness
    if walls:
        # Analyze wall dimensions
        widths = []
        heights = []
        for w in walls:
            widths.append(w['w'])
            heights.append(w['h'])
        
        # Find the most common wall thickness (mode of the smaller dimension)
        thickness_counts = defaultdict(int)
        for w in walls:
            thickness = min(w['w'], w['h'])
            thickness_counts[round(thickness, 1)] += 1  # Round to 1 decimal place
        
        # Get the most common thickness that's not too small
        min_valid_thickness = 5.0  # pixels
        valid_thicknesses = {k: v for k, v in thickness_counts.items() if k >= min_valid_thickness}
        
        if valid_thicknesses:
            common_thickness = max(valid_thicknesses.items(), key=lambda x: x[1])[0]
            logger.info(f"Most common wall thickness: {common_thickness:.1f}px")
        else:
            common_thickness = max(min_valid_thickness, min(thickness_counts.keys(), default=min_valid_thickness))
            logger.warning(f"No valid wall thickness found, using: {common_thickness:.1f}px")
        
        # Log wall statistics
        logger.info(f"Wall dimensions - Width: min={min(widths):.1f}, max={max(widths):.1f}, avg={sum(widths)/len(widths):.1f}")
        logger.info(f"Wall dimensions - Height: min={min(heights):.1f}, max={max(heights):.1f}, avg={sum(heights)/len(heights):.1f}")
        
        # Log thickness distribution
        logger.debug("\nWall thickness distribution:")
        for thick, count in sorted(thickness_counts.items()):
            logger.debug(f"  {thick:5.1f}px: {'*' * count} ({count})")
    
    # Use a fixed wall thickness based on the most common thickness found
    fixed_wall_thickness = common_thickness if 'common_thickness' in locals() else 10.0
    wall_thickness_m = fixed_wall_thickness * px_to_m
    # Default/Minimum opening lengths along the wall (meters)
    door_default_len = 0.90
    door_min_len = 0.70
    window_default_len = 1.20
    window_min_len = 0.50
    # Fitting gaps (meters)
    # Windows: larger gap so you can clearly see through from one face
    fit_gap_window = 0.01  # 1 cm per side
    # Doors: tiny gap so door is visible from both sides (practically spans thickness)
    fit_gap_door = 0.002  # 2 mm per side
    # Seating preference along thickness axis
    # Windows: seat flush to one face so opposite face shows the gap
    seat_sign_window = 1.0  # +1 to positive face, -1 to negative face
    # Doors: seat to one face for the earlier look
    seat_sign_door = 1.0
    # Cutter safety margins to make booleans robust but not excessive (meters)
    open_length_margin = 0.005        # 5 mm along wall length
    open_thickness_margin = 0.005     # 5 mm through wall thickness
    z_cut_margin = 0.001              # 1 mm above/below sill/head
    # Legacy toggle: on to restore earlier cutter sizing behavior
    LEGACY_MODE = True
    # Toggle: apply booleans destructively (True) for earlier behavior
    APPLY_BOOLEANS = True
    # Optional: top-face plan notch enabled (earlier showed a slight recess above openings)
    CREATE_PLAN_GAP = True
    # Enable 2D overlay planes for openings so they are clearly visible in top views
    CREATE_OPENING_OVERLAYS = True
    # Do not auto-align/resize visuals to cutters (earlier behavior)
    USE_ALIGN_VISUALS = False
    # Floor placement mode: 'inside' (fit to inner faces), 'outer' (cover outer footprint), or 'smart'
    # Smart chooses the larger plausible area to avoid a tiny center floor.
    FLOOR_MODE = 'outer'
    # Extra scale multiplier to ensure the floor reads large enough in previews
    FLOOR_EXTRA_SCALE = 2.0
    # Visual door thickness settings
    DOOR_VIS_THICKNESS_MIN = 0.15   # meters (make doors thick enough to read clearly)
    DOOR_VIS_CLEARANCE = 0.005      # meters gap to each wall face
    DOOR_VIS_OUTSET = 0.02          # meters protrusion beyond each wall face for visibility

    # Overlays: disable for cinematic preset to avoid non-real elements
    use_opening_overlays = CREATE_OPENING_OVERLAYS and (not cinematic)
  
    def build_procedural_wood(mat_name: str):
        if mat_name in bpy.data.materials:
            return bpy.data.materials[mat_name]
        m = bpy.data.materials.new(mat_name)
        m.use_nodes = True
        nodes = m.node_tree.nodes; links = m.node_tree.links
        nodes.clear()
        out = nodes.new('ShaderNodeOutputMaterial')
        bsdf = nodes.new('ShaderNodeBsdfPrincipled')
        links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
        # Wood bands
        tex = nodes.new('ShaderNodeTexWave'); tex.wave_type = 'BANDS'; tex.bands_direction = 'X'; tex.inputs['Scale'].default_value = 8.0
        noise = nodes.new('ShaderNodeTexNoise'); noise.inputs['Scale'].default_value = 6.0; noise.inputs['Detail'].default_value = 4.0
        mix = nodes.new('ShaderNodeMixRGB'); mix.blend_type = 'MULTIPLY'; mix.inputs['Fac'].default_value = 0.5
        bump = nodes.new('ShaderNodeBump'); bump.inputs['Strength'].default_value = 0.2
        col = nodes.new('ShaderNodeHueSaturation')
        col.inputs['Saturation'].default_value = 1.1
        col.inputs['Value'].default_value = 0.9
        links.new(tex.outputs['Color'], col.inputs['Color'])
        links.new(col.outputs['Color'], mix.inputs['Color1'])
        links.new(noise.outputs['Color'], mix.inputs['Color2'])
        links.new(mix.outputs['Color'], bsdf.inputs['Base Color'])
        links.new(noise.outputs['Fac'], bump.inputs['Height'])
        links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])
        bsdf.inputs['Roughness'].default_value = 0.35
        return m

    def build_procedural_plaster(mat_name: str):
        if mat_name in bpy.data.materials:
            return bpy.data.materials[mat_name]
        m = bpy.data.materials.new(mat_name)
        m.use_nodes = True
        nodes = m.node_tree.nodes; links = m.node_tree.links
        nodes.clear()
        out = nodes.new('ShaderNodeOutputMaterial')
        bsdf = nodes.new('ShaderNodeBsdfPrincipled')
        links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
        noise = nodes.new('ShaderNodeTexNoise'); noise.inputs['Scale'].default_value = 30.0; noise.inputs['Detail'].default_value = 8.0
        bump = nodes.new('ShaderNodeBump'); bump.inputs['Strength'].default_value = 0.05
        links.new(noise.outputs['Fac'], bump.inputs['Height'])
        links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])
        bsdf.inputs['Base Color'].default_value = (0.92, 0.92, 0.90, 1.0)
        bsdf.inputs['Roughness'].default_value = 0.7
        return m

    # Neutral light floor material (non-striped) for clean previews
    def build_procedural_floor(mat_name: str):
        if mat_name in bpy.data.materials:
            return bpy.data.materials[mat_name]
        m = bpy.data.materials.new(mat_name)
        m.use_nodes = True
        nodes = m.node_tree.nodes; links = m.node_tree.links
        nodes.clear()
        out = nodes.new('ShaderNodeOutputMaterial')
        bsdf = nodes.new('ShaderNodeBsdfPrincipled')
        links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
        # Subtle variation so it isn't perfectly flat
        noise = nodes.new('ShaderNodeTexNoise'); noise.inputs['Scale'].default_value = 8.0; noise.inputs['Detail'].default_value = 3.0
        bump = nodes.new('ShaderNodeBump'); bump.inputs['Strength'].default_value = 0.08
        links.new(noise.outputs['Fac'], bump.inputs['Height'])
        links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])
        bsdf.inputs['Base Color'].default_value = (0.92, 0.92, 0.92, 1.0)
        bsdf.inputs['Roughness'].default_value = 0.75
        return m

    # Create a material for walls (prefer PBR if provided; fallback to procedural plaster)
    wall_material_name = "WallMaterial"
    if wall_material_name in bpy.data.materials:
        wall_material = bpy.data.materials[wall_material_name]
    else:
        # Try PBR from materials_dir/wall
        if 'materials_root' in locals() and materials_root and (materials_root / 'wall').exists():
            wall_material = bpy.data.materials.new(name=wall_material_name)
            try:
                setup_pbr_nodes(wall_material, materials_root / 'wall', uv_scale=1.0)
            except Exception:
                wall_material = build_procedural_plaster(wall_material_name)
        else:
            wall_material = build_procedural_plaster(wall_material_name)
        # Apply style tint if not PBR
        try:
            if not any(n.type == 'TEX_IMAGE' for n in wall_material.node_tree.nodes):
                for n in wall_material.node_tree.nodes:
                    if n.type == 'BSDF_PRINCIPLED':
                        if mat_style.lower() in ('warm','scandi','cozy'):
                            n.inputs['Base Color'].default_value = (0.96, 0.95, 0.92, 1.0)
                            n.inputs['Roughness'].default_value = 0.75
                        elif mat_style.lower() in ('modern-dark','dark'):
                            n.inputs['Base Color'].default_value = (0.75, 0.75, 0.75, 1.0)
                            n.inputs['Roughness'].default_value = 0.7
                        else:  # modern default
                            n.inputs['Base Color'].default_value = (0.92, 0.92, 0.90, 1.0)
                            n.inputs['Roughness'].default_value = 0.7
                        break
        except Exception:
            pass
    
    # Get SVG dimensions from the parsed data
    svg_height = 1768.0  # Default value from the log
    if walls:
        # Try to get height from the first wall's position and dimensions
        first_wall = walls[0]
        if 'y' in first_wall and 'h' in first_wall:
            svg_height = max(svg_height, first_wall['y'] + first_wall['h'] * 2)  # Estimate based on first wall
    
    logger.info(f"SVG dimensions: {1924.0}x{svg_height} pixels")
    
    # Process each wall
    for i, wall in enumerate(walls):
        if i >= 100:  # Safety limit
            logger.warning(f"Reached maximum number of walls (100), stopping...")
            break
            
        try:
            # Get original dimensions
            x, y = wall['x'], wall['y']
            w, h = wall['w'], wall['h']
            is_horizontal = wall['is_horizontal']
            
            # Log original dimensions
            logger.debug(f"\nWall {i}: {w:.1f}x{h:.1f} at ({x:.1f}, {y:.1f}) - {'Horizontal' if is_horizontal else 'Vertical'}")
            
            # Skip very thin walls (loosen thresholds to avoid missing short walls)
            min_wall_thickness = 1.0  # pixels
            min_wall_length = 1.0     # pixels
            
            # Determine wall orientation and dimensions
            if is_horizontal:
                length = w
                thickness = h
                if thickness < min_wall_thickness or length < min_wall_length:
                    logger.debug(f"  Skipping - too thin or short: {thickness:.1f}x{length:.1f}px")
                    skipped_walls += 1
                    continue
                    
                # Set fixed thickness while maintaining length
                h = fixed_wall_thickness
                # Center Y position
                y = y + (wall['h'] - h) / 2
                
            else:  # Vertical wall
                length = h
                thickness = w
                if thickness < min_wall_thickness or length < min_wall_length:
                    logger.debug(f"  Skipping - too thin or short: {thickness:.1f}x{length:.1f}px")
                    skipped_walls += 1
                    continue
                    
                # Set fixed thickness while maintaining length
                w = fixed_wall_thickness
                # Center X position
                x = x + (wall['w'] - w) / 2
            
            # Calculate world dimensions with minimum size first
            w_world = max(w * px_to_m, 0.01)  # Minimum 1cm width
            h_world = max(h * px_to_m, 0.01)  # Minimum 1cm height
            
            # Convert to world coordinates (meters)
            # SVG origin is top-left, Y increases downward
            # Blender origin is center, Y increases upward
            
            # Calculate center position in SVG coordinates
            if is_horizontal:
                # For horizontal walls, center is (x + w/2, y + h/2)
                center_x = (x + w/2) * px_to_m
                center_y = (svg_height - (y + h/2)) * px_to_m  # Flip Y axis
                # For horizontal walls, we want the full width but fixed height
                w_world = max(w * px_to_m, 0.01)
                h_world = max(fixed_wall_thickness * px_to_m, 0.01)
            else:
                # For vertical walls, center is (x + w/2, y + h/2)
                center_x = (x + w/2) * px_to_m
                center_y = (svg_height - (y + h/2)) * px_to_m  # Flip Y axis
                # For vertical walls, we want the full height but fixed width
                w_world = max(fixed_wall_thickness * px_to_m, 0.01)
                h_world = max(h * px_to_m, 0.01)
            
            # Set the world position to the calculated center
            x_world = center_x
            y_world = center_y
            
            # Add debug markers for wall start/end points
            if i < 10:  # Only for first 10 walls to avoid clutter
                if is_horizontal:
                    start_pos = (x_world - w_world/2, y_world, wall_h/2)
                    end_pos = (x_world + w_world/2, y_world, wall_h/2)
                else:
                    start_pos = (x_world, y_world - h_world/2, wall_h/2)
                    end_pos = (x_world, y_world + h_world/2, wall_h/2)
                
                # Create start marker (green)
                bpy.ops.mesh.primitive_ico_sphere_add(radius=0.05, location=start_pos)
                start_marker = bpy.context.active_object
                start_marker.name = f"wall_{i}_start"
                start_marker.display_type = 'SOLID'
                start_marker.hide_render = True
                start_marker.color = (0, 1, 0, 1)  # Green
                if 'debug_coll' in locals():
                    debug_coll.objects.link(start_marker)
                
                # Create end marker (red)
                bpy.ops.mesh.primitive_ico_sphere_add(radius=0.05, location=end_pos)
                end_marker = bpy.context.active_object
                end_marker.name = f"wall_{i}_end"
                end_marker.display_type = 'SOLID'
                end_marker.hide_render = True
                end_marker.color = (1, 0, 0, 1)  # Red
                if 'debug_coll' in locals():
                    debug_coll.objects.link(end_marker)
            
            # Debug: Print wall dimensions and position
            wall_type = "HORIZONTAL" if is_horizontal else "VERTICAL"
            logger.debug(f"Wall {i} ({wall_type}) - Original: ({x:.1f}, {y:.1f}) {w:.1f}x{h:.1f}px")
            logger.debug(f"          World: ({x_world:.3f}, {y_world:.3f}) {w_world:.3f}x{h_world:.3f}m")
            
            # Info log for first few walls
            if i < 10:  # Increased to 10 for better debugging
                logger.info(f"Wall {i} ({wall_type}) - Original: ({x:.1f}, {y:.1f}) {w:.1f}x{h:.1f}px")
                logger.info(f"          World: ({x_world:.3f}, {y_world:.3f}) {w_world:.3f}x{h_world:.3f}m")
                logger.info(f"          SVG Height: {svg_height}px, px_to_m: {px_to_m}")
                if is_horizontal:
                    logger.info(f"          Horizontal Wall - Y position in SVG: {y}px, Blender Y: {y_world:.3f}m")
                else:
                    logger.info(f"          Vertical Wall - X position in SVG: {x}px, Blender X: {x_world:.3f}m")
            
            # Debug output for first few walls
            if i < 10:  # Increased to 10 for better debugging
                try:
                    # Create debug marker at wall center (yellow)
                    bpy.ops.mesh.primitive_cube_add(size=0.1, location=(x_world, y_world, wall_h/2))
                    marker = bpy.context.active_object
                    marker.name = f"debug_wall_{i}_center"
                    marker.display_type = 'SOLID'
                    marker.hide_render = True
                    marker.color = (1, 1, 0, 1)  # Yellow
                    if 'debug_coll' in locals():
                        debug_coll.objects.link(marker)
                    
                    # Add text label with wall info
                    bpy.ops.object.text_add(location=(x_world, y_world, wall_h + 0.5))
                    text_obj = bpy.context.active_object
                    text_obj.name = f"wall_{i}_label"
                    text_obj.data.body = f"Wall {i}\n({x_world:.1f}, {y_world:.1f})\n{w_world:.2f}x{h_world:.2f}m"
                    text_obj.data.size = 0.2
                    text_obj.data.align_x = 'CENTER'
                    text_obj.data.align_y = 'CENTER'
                    if 'debug_coll' in locals():
                        debug_coll.objects.link(text_obj)
                except Exception as e:
                    logger.error(f"Failed to create debug marker: {str(e)}")
                
                # Add start/end markers for wall
                if is_horizontal:
                    start_pos = (x_world - w_world/2, y_world, wall_h/2)
                    end_pos = (x_world + w_world/2, y_world, wall_h/2)
                else:
                    start_pos = (x_world, y_world - h_world/2, wall_h/2)
                    end_pos = (x_world, y_world + h_world/2, wall_h/2)
                
                bpy.ops.mesh.primitive_ico_sphere_add(radius=0.05, location=start_pos)
                start_marker = bpy.context.active_object
                start_marker.name = f"debug_wall_{i}_start"
                start_marker.display_type = 'WIRE'
                start_marker.hide_render = True
                start_marker.color = (0, 1, 0, 1)  # Green
                debug_coll.objects.link(start_marker)
                
                bpy.ops.mesh.primitive_ico_sphere_add(radius=0.05, location=end_pos)
                end_marker = bpy.context.active_object
                end_marker.name = f"debug_wall_{i}_end"
                end_marker.display_type = 'WIRE'
                end_marker.hide_render = True
                end_marker.color = (0, 0, 1, 1)  # Blue
                debug_coll.objects.link(end_marker)
            
            # Skip very small walls in world units (less than 2cm in either dimension)
            min_wall_size_meters = 0.02  # 2cm
            if w_world < min_wall_size_meters or h_world < min_wall_size_meters:
                logger.warning(f"Skipping small wall {i}: {w_world*100:.1f}x{h_world*100:.1f}cm")
                # Create a debug marker for skipped walls
                create_debug_cube(
                    (x_world, y_world, wall_h/2), 
                    size=0.1, 
                    color=(1, 0.5, 0, 1)  # Orange for skipped walls
                )
                skipped_walls += 1
                continue
            
            # Create the wall with a unique name
            wall_id = f"wall_{i:03d}_{'H' if is_horizontal else 'V'}_{int(length)}x{int(thickness)}"
            
            try:
                # Create the wall mesh
                logger.info(f"Creating wall {i}: {wall_id} at ({x_world:.2f}, {y_world:.2f}) {w_world:.2f}x{h_world:.2f}x{wall_h:.2f}m")

                # Remove any existing object with the same name to avoid .001 suffix and stale data
                _existing = bpy.data.objects.get(wall_id)
                if _existing is not None:
                    try:
                        for coll in list(_existing.users_collection):
                            coll.objects.unlink(_existing)
                    except Exception:
                        pass
                    bpy.data.objects.remove(_existing, do_unlink=True)

                # Build geometry via bmesh
                bm = bmesh.new()
                bmesh.ops.create_cube(bm, size=1.0)
                # Legacy scaling used previously by the pipeline: scale by full dimensions
                bmesh.ops.scale(bm, vec=(w_world, h_world, wall_h), verts=bm.verts)
                # Position the wall so its base sits on Z=0 and centered at (x_world, y_world)
                bm.transform(Matrix.Translation((x_world, y_world, wall_h/2)))

                # Create mesh from bmesh
                mesh = bpy.data.meshes.new(name=wall_id)
                bm.to_mesh(mesh)
                bm.free()

                # Create object and link
                obj = bpy.data.objects.new(wall_id, mesh)
                if obj.name not in walls_coll.objects:
                    walls_coll.objects.link(obj)
                if obj.name not in bpy.context.view_layer.objects:
                    bpy.context.view_layer.active_layer_collection.collection.objects.link(obj)
                obj.hide_set(False)
                obj.hide_viewport = False
                obj.hide_render = False

                # Store original position and dimensions as custom properties
                obj['original_x'] = x
                obj['original_y'] = y
                obj['original_w'] = w
                obj['original_h'] = h
                
                # Assign material
                if obj.data.materials:
                    obj.data.materials[0] = wall_material
                else:
                    obj.data.materials.append(wall_material)
                    
                # Add custom properties for debugging
                obj['wall_id'] = i
                obj['original_width'] = wall.get('original_w', w)
                obj['original_height'] = wall.get('original_h', h)
                obj['is_horizontal'] = is_horizontal
                
                logger.info(f"Successfully created wall {i}")
                
            except Exception as e:
                logger.error(f"Failed to create wall {i}: {str(e)}")
                import traceback
                logger.error(traceback.format_exc())
                continue
            
            # Log wall creation
            logger.info(f"  Created wall: {wall_id} at ({x_world:.2f}, {y_world:.2f}) "
                      f"size=({w_world:.3f}x{h_world:.3f}m) height={wall_h:.2f}m")
            
            # Track created wall for downstream processing
            wall_objs.append(obj)
            # Append wall debug data (world center and size before recentering)
            try:
                debug_data['walls'].append({
                    'name': wall_id,
                    'is_horizontal': bool(is_horizontal),
                    'center': [float(x_world), float(y_world)],
                    'size': [float(w_world), float(h_world)],
                    'thickness_m': float(wall_thickness_m)
                })
            except Exception:
                pass
            
            # Add a small label showing wall ID
            if i < 20:  # Only add labels to first 20 walls to avoid clutter
                label_name = f"Label_{i}"
                # Delete existing label if it exists
                if label_name in bpy.data.objects:
                    old_label = bpy.data.objects[label_name]
                    bpy.data.objects.remove(old_label, do_unlink=True)
                
                try:
                    # Create new text object
                    bpy.ops.object.text_add(location=(x_world, y_world, wall_h + 0.1))
                    text_obj = bpy.context.active_object
                    text_obj.name = label_name
                    text_obj.data.body = f"{i}\n{w}x{h}"  # Show both ID and dimensions
                    text_obj.scale = (0.3, 0.3, 0.3)  # Smaller scale for better visibility
                    text_obj.data.size = 0.15
                    text_obj.data.align_x = 'CENTER'  # Center align text
                    text_obj.data.align_y = 'CENTER'
                    
                    # Add to debug collection
                    debug_coll.objects.link(text_obj)
                    
                    # Remove from default collection if it's there
                    if text_obj.name in bpy.context.collection.objects:
                        bpy.context.collection.objects.unlink(text_obj)
                        
                    logger.debug(f"  Created label for wall {i}")
                except Exception as e:
                    logger.warning(f"Could not create label for wall {i}: {e}")
            # Add debug cube at wall center for visualization
            if i % 5 == 0:  # Only add debug markers for some walls to avoid clutter
                create_debug_cube((x_world, y_world, wall_h + 0.1), size=0.05, 
                                color=(0, 1, 0, 1) if is_horizontal else (1, 0, 1, 1))
                
        except Exception as e:
            print(f"[error] Failed to create wall {i}: {e}")
            skipped_walls += 1
            continue
    
    print(f"Created {len(wall_objs)} walls, skipped {skipped_walls} walls")

    # Process walls without joining them
    print("\n[4/6] Processing walls...")
    if not wall_objs:
        print("[error] No valid walls to process")
        return
    
    # Ensure all wall objects are properly linked
    for wall in wall_objs:
        # Ensure in walls collection
        if wall.name not in walls_coll.objects:
            walls_coll.objects.link(wall)
        # Ensure in view layer
        if wall.name not in bpy.context.view_layer.objects:
            bpy.context.view_layer.active_layer_collection.collection.objects.link(wall)
            
    # Ensure view layer is updated
    bpy.context.view_layer.update()
    
    print(f"Created {len(wall_objs)} walls (skipped {skipped_walls} walls)")
    
    # Don't join walls - keep them as separate objects
    # This gives better control and makes it easier to identify issues
    # Use all walls for downstream operations; do not pick only the first.

    # Create opening solids list; add per-rect cut solids with vertical placement
    opening_objs = []
    def add_opening(rect, role_prefix: str, z_bottom: float, z_top: float,
                    plane_margin_x: float = 0.01, plane_margin_y: float = 0.0,
                    z_margin: float = 0.01):
        # Plan dimensions from rect, then expand slightly to ensure clean boolean
        x, y, sx, sy = svg_rect_to_world(rect)
        sx = max(1e-6, sx + 2.0 * plane_margin_x)
        sy = max(1e-6, sy + 2.0 * plane_margin_y)
        # Vertical extents
        z0 = max(0.0, min(z_bottom, z_top))
        z1 = max(z_bottom, z_top)
        h = max(1e-6, (z1 - z0) + 2.0 * z_margin)
        obj = make_box(f"{role_prefix}_{rect.get('id','open')}", x, y, sx, sy, h)
        # Move to correct vertical position (make_box placed it with bottom at 0)
        obj.location.z = z0 + (z1 - z0) / 2.0
        # Link into openings collection only
        coll_openings.objects.link(obj)
        opening_objs.append(obj)

    # ------------------------------------------------------------
    # PBR MATERIAL HELPERS
    # ------------------------------------------------------------
    materials_root = Path(materials_dir).resolve() if materials_dir else None
    def _first_existing(paths):
        for p in paths:
            if p and Path(p).exists():
                return str(Path(p))
        return ""

    def _find_tex(folder: Path, names: list[str]):
        if not folder or not folder.exists():
            return ""
        # Try common suffixes
        candidates = []
        for stem in names:
            for suf in [".png", ".jpg", ".jpeg", ".tif", ".tiff", ".exr", ".hdr"]:
                candidates.append(folder / f"{stem}{suf}")
        return _first_existing(candidates)

    def setup_pbr_nodes(mat, folder: Path, uv_scale: float = 1.0):
        mat.use_nodes = True
        nodes = mat.node_tree.nodes
        links = mat.node_tree.links
        nodes.clear()
        out = nodes.new('ShaderNodeOutputMaterial')
        bsdf = nodes.new('ShaderNodeBsdfPrincipled')
        links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
        # UV and Mapping
        tex_coord = nodes.new('ShaderNodeTexCoord')
        mapping = nodes.new('ShaderNodeMapping')
        try:
            mapping.inputs['Scale'].default_value[0] = uv_scale
            mapping.inputs['Scale'].default_value[1] = uv_scale
        except Exception:
            pass
        links.new(tex_coord.outputs['UV'], mapping.inputs['Vector'])
        # Load textures if present
        base = _find_tex(folder, ["basecolor", "albedo", "diffuse", "color"])
        rough = _find_tex(folder, ["roughness", "rough"])
        metal = _find_tex(folder, ["metallic", "metalness", "metal"])
        norm  = _find_tex(folder, ["normal_gl", "normal", "norm"])
        disp  = _find_tex(folder, ["displacement", "height", "disp", "bump"])
        ao    = _find_tex(folder, ["ao", "ambientocclusion"]) 
        if base:
            tex_base = nodes.new('ShaderNodeTexImage'); tex_base.image = bpy.data.images.load(base)
            links.new(mapping.outputs['Vector'], tex_base.inputs['Vector'])
            links.new(tex_base.outputs['Color'], bsdf.inputs['Base Color'])
        if rough:
            tex_r = nodes.new('ShaderNodeTexImage'); tex_r.image = bpy.data.images.load(rough); tex_r.image.colorspace_settings.name = 'Non-Color'
            links.new(mapping.outputs['Vector'], tex_r.inputs['Vector'])
            links.new(tex_r.outputs['Color'], bsdf.inputs['Roughness'])
        if metal:
            tex_m = nodes.new('ShaderNodeTexImage'); tex_m.image = bpy.data.images.load(metal); tex_m.image.colorspace_settings.name = 'Non-Color'
            links.new(mapping.outputs['Vector'], tex_m.inputs['Vector'])
            links.new(tex_m.outputs['Color'], bsdf.inputs['Metallic'])
        if norm:
            tex_n = nodes.new('ShaderNodeTexImage'); tex_n.image = bpy.data.images.load(norm); tex_n.image.colorspace_settings.name = 'Non-Color'
            nrm = nodes.new('ShaderNodeNormalMap')
            links.new(mapping.outputs['Vector'], tex_n.inputs['Vector'])
            links.new(tex_n.outputs['Color'], nrm.inputs['Color'])
            links.new(nrm.outputs['Normal'], bsdf.inputs['Normal'])
        if ao and base:
            # Multiply AO into base color for simple AO support
            tex_ao = nodes.new('ShaderNodeTexImage'); tex_ao.image = bpy.data.images.load(ao); tex_ao.image.colorspace_settings.name = 'Non-Color'
            mix = nodes.new('ShaderNodeMixRGB'); mix.blend_type = 'MULTIPLY'; mix.inputs['Fac'].default_value = 1.0
            links.new(mapping.outputs['Vector'], tex_ao.inputs['Vector'])
            # Rewire base through multiply
            try:
                # Disconnect previous base link if exists
                for l in list(bsdf.inputs['Base Color'].links):
                    mat.node_tree.links.remove(l)
            except Exception:
                pass
            # tex_base assumed to exist if we got here
            links.new(tex_base.outputs['Color'], mix.inputs['Color1'])
            links.new(tex_ao.outputs['Color'], mix.inputs['Color2'])
            links.new(mix.outputs['Color'], bsdf.inputs['Base Color'])
        if disp:
            tex_d = nodes.new('ShaderNodeTexImage'); tex_d.image = bpy.data.images.load(disp); tex_d.image.colorspace_settings.name = 'Non-Color'
            dispn = nodes.new('ShaderNodeDisplacement')
            links.new(mapping.outputs['Vector'], tex_d.inputs['Vector'])
            links.new(tex_d.outputs['Color'], dispn.inputs['Height'])
            try:
                dispn.inputs['Scale'].default_value = 0.02
            except Exception:
                pass
            links.new(dispn.outputs['Displacement'], out.inputs['Displacement'])

    # Create materials for doors and windows if they don't exist (prefer PBR if provided)
    if "DoorMaterial" not in bpy.data.materials:
        door_material = bpy.data.materials.new("DoorMaterial")
        door_material.use_nodes = True
        nodes = door_material.node_tree.nodes
        links = door_material.node_tree.links
        nodes.clear()
        used_pbr = False
        if materials_root and (materials_root / 'door').exists():
            try:
                setup_pbr_nodes(door_material, materials_root / 'door', uv_scale=1.0)
                used_pbr = True
            except Exception:
                used_pbr = False
        if not used_pbr:
            out = nodes.new('ShaderNodeOutputMaterial')
            bsdf = nodes.new('ShaderNodeBsdfPrincipled')
            # Brighter wood-like base for better visibility
            bsdf.inputs['Base Color'].default_value = (0.80, 0.25, 0.15, 1.0)
            bsdf.inputs['Roughness'].default_value = 0.4
            # Subtle wood grain using noise to bump
            noise = nodes.new('ShaderNodeTexNoise')
            noise.inputs['Scale'].default_value = 8.0
            noise.inputs['Detail'].default_value = 2.0
            bump = nodes.new('ShaderNodeBump')
            bump.inputs['Strength'].default_value = 0.2
            links.new(noise.outputs['Fac'], bump.inputs['Height'])
            links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])
            links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
        door_material.use_backface_culling = False
    else:
        door_material = bpy.data.materials["DoorMaterial"]

    if "WindowMaterial" not in bpy.data.materials:
        window_material = bpy.data.materials.new("WindowMaterial")
        window_material.use_nodes = True
        nodes = window_material.node_tree.nodes
        links = window_material.node_tree.links
        nodes.clear()
        out = nodes.new('ShaderNodeOutputMaterial')
        # Use Glass BSDF for Blender 4.5 compatibility (no Principled Transmission input)
        glass = nodes.new('ShaderNodeBsdfGlass')
        glass.inputs['Color'].default_value = (1.0, 1.0, 1.0, 1.0)
        try:
            glass.inputs['IOR'].default_value = 1.45
        except Exception:
            pass
        try:
            glass.inputs['Roughness'].default_value = 0.02
        except Exception:
            pass
        links.new(glass.outputs['BSDF'], out.inputs['Surface'])
        window_material.use_backface_culling = False
        if hasattr(window_material, 'blend_method'):
            window_material.blend_method = 'BLEND'
        if hasattr(window_material, 'shadow_method'):
            window_material.shadow_method = 'HASHED'
    else:
        window_material = bpy.data.materials["WindowMaterial"]
    
    # Create a debug material for markers (less intrusive)
    if "DebugMaterial" not in bpy.data.materials:
        debug_material = bpy.data.materials.new("DebugMaterial")
        debug_material.use_nodes = True
        nodes = debug_material.node_tree.nodes
        nodes.clear()
        
        # Create a simple emission shader for text
        emission = nodes.new('ShaderNodeEmission')
        emission.inputs[0].default_value = (1.0, 0.8, 0.0, 1.0)  # Softer yellow
        emission.inputs[1].default_value = 2.0  # Less bright
        
        output = nodes.new('ShaderNodeOutputMaterial')
        debug_material.node_tree.links.new(emission.outputs[0], output.inputs[0])
        
        # Make text always visible
        debug_material.use_backface_culling = False
        debug_material.blend_method = 'BLEND'
    
    # Create doors
    for i, door in enumerate(doors):
        try:
            logger.debug(f"Processing door {i}: {door}")
            
            # Default values
            x, y, w, h = 0, 0, 0.9, 2.1
            
            # Handle different input formats
            if isinstance(door, dict):
                x = float(door.get('x', 0))
                y = float(door.get('y', 0))
                w = float(door.get('w', door.get('width', 0.9)))
                h = float(door.get('h', door.get('height', 2.1)))
            elif hasattr(door, '__getitem__') and len(door) >= 2:  # List/tuple
                x = float(door[0])
                y = float(door[1])
                if len(door) > 2:
                    w = float(door[2])
                if len(door) > 3:
                    h = float(door[3])
            else:
                logger.warning(f"Unexpected door format at index {i}: {door}")
                continue
            
            # Validate dimensions
            if w <= 0 or h <= 0:
                logger.warning(f"Invalid door dimensions at index {i}: {w}x{h}")
                continue
            
            x_world = (x + w/2) * px_to_m
            y_world = (svg_height - (y + h/2)) * px_to_m
            
            # Debug: Print door dimensions and position
            logger.info(f"Creating Door {i} at ({x_world:.3f}, {y_world:.3f}), size=({w*px_to_m:.3f}x{h*px_to_m:.3f})")
            
            # Determine plan-aligned extents (length along wall vs thickness).
            plan_len = max(w, h) * px_to_m
            # Ensure reasonable default opening length so visuals are not tiny
            base_len = max(plan_len, door_default_len)
            # Use small margin in plan-length axis to match boolean aperture
            margin_x = 0.01  # 1 cm margin along length
            # Keep thickness exact to wall thickness for doors as well (avoid widening)
            margin_y = 0.0
            visual_len = base_len + 2.0 * margin_x
            # Visible door thickness: extend beyond wall faces slightly so it is visible from both sides
            vis_thickness = max(DOOR_VIS_THICKNESS_MIN, wall_thickness_m + 2.0 * DOOR_VIS_OUTSET)

            # Create a visible door slab (decoration). Use size=2 so scale=dim/2 maps to exact dimensions
            bpy.ops.mesh.primitive_cube_add(size=2.0, location=(0, 0, 0))
            door_obj = bpy.context.active_object
            door_obj.name = f"Door_{i:03d}_{int(plan_len*100)}x{int(door_height*100)}"
            # Link to SVG opening id for later alignment
            try:
                door_obj["open_id"] = str(door.get('id', f"door_{i}"))
            except Exception:
                pass
            
            # Scale: map plan length to X, thickness to Y
            door_obj.scale = (visual_len/2, vis_thickness/2, door_height/2)
            # Center the door in wall thickness so it's visible from both sides
            seat_delta = 0.0
            
            # Position the door vertically to sit on floor
            wall_offset = 0.02  # small offset to avoid z-fighting
            door_obj.location.x = x_world
            door_obj.location.y = y_world
            door_obj.location.z = door_height/2 + wall_offset
            # Do not draw in front; let cutout occlude appropriately
            try:
                door_obj.show_in_front = False
            except Exception:
                pass
            # Add small bevel for realism
            try:
                bev = door_obj.modifiers.new(name='Bevel', type='BEVEL')
                bev.width = 0.005
                bev.segments = 2
                bev.limit_method = 'ANGLE'
            except Exception:
                pass
            
            # Set rotation: vertical openings rotate 90 degrees in Z
            try:
                door_obj.rotation_euler.z = 0.0 if w >= h else math.pi * 0.5
            except Exception:
                door_obj.rotation_euler.z = 0.0
            
            # Make sure the door is not hidden and is selectable
            door_obj.hide_set(False)
            door_obj.hide_viewport = False
            door_obj.hide_render = False
            
            # Apply material
            if door_obj.data.materials:
                door_obj.data.materials.clear()
            door_obj.data.materials.append(door_material)
            
            # Make sure the material is properly assigned
            for poly in door_obj.data.polygons:
                poly.material_index = 0
                
            # Update the viewport display
            door_obj.data.update()
            
            # Make sure the object is visible in both viewport and render
            door_obj.hide_viewport = False
            door_obj.hide_render = False
            door_obj.hide_set(False)
            
            # Ensure object is in the right collection and view layer
            if door_obj.name not in coll_doors.objects:
                coll_doors.objects.link(door_obj)
            if door_obj.name not in bpy.context.view_layer.objects:
                bpy.context.view_layer.active_layer_collection.collection.objects.link(door_obj)

            # Create a dedicated cutting solid (full aperture through wall) for booleans
            # Cut from floor (0) up to door_height, with per-axis margins for robust booleans
            add_opening(door, "door_opening", 0.0, door_height,
                        plane_margin_x=margin_x, plane_margin_y=margin_y, z_margin=door_depth)

            # Ensure the object is visible and selectable
            door_obj.hide_set(False)
            door_obj.hide_viewport = False
            door_obj.hide_render = False
            door_obj.hide_select = False
            
            # Add simple text label above the door (less intrusive)
            bpy.ops.object.text_add(location=(x_world, y_world, wall_h + 0.1))
            text_obj = bpy.context.active_object
            text_obj.name = f"door_label_{i}"
            text_obj.data.body = f"D{i}"  # Shorter label
            text_obj.data.size = 0.1
            text_obj.data.align_x = 'CENTER'
            
            # Make text face the camera
            text_obj.rotation_euler = (1.5708, 0, 1.5708)  # Rotate to face up
            
            # Make text smaller and less obtrusive
            text_obj.scale = (0.5, 0.5, 0.5)
            # Ensure label is always visible in viewport
            try:
                text_obj.show_in_front = True
            except Exception:
                pass
            # Link door label into Debug collection so it recenters with others
            try:
                debug_coll.objects.link(text_obj)
            except Exception:
                pass
            
            # Apply debug material to text
            debug_material = bpy.data.materials.get("DebugMaterial")
            if debug_material:
                text_obj.data.materials.append(debug_material)
            
        except Exception as e:
            logger.error(f"Failed to create door {i}: {str(e)}")
            import traceback
            logger.error(traceback.format_exc())
    
    # Create windows
    for i, window in enumerate(windows):
        try:
            logger.debug(f"Processing window {i}: {window}")
            
            # Default values
            x, y, w, h = 0, 0, 1.2, 1.0
            
            # Handle different input formats
            if isinstance(window, dict):
                x = float(window.get('x', 0))
                y = float(window.get('y', 0))
                w = float(window.get('w', window.get('width', 1.2)))
                h = float(window.get('h', window.get('height', 1.0)))
            elif hasattr(window, '__getitem__') and len(window) >= 2:  # List/tuple
                x = float(window[0])
                y = float(window[1])
                if len(window) > 2:
                    w = float(window[2])
                if len(window) > 3:
                    h = float(window[3])
            else:
                logger.warning(f"Unexpected window format at index {i}: {window}")
                continue
            
            # Validate dimensions
            if w <= 0 or h <= 0:
                logger.warning(f"Invalid window dimensions at index {i}: {w}x{h}")
                continue
            
            x_world = (x + w/2) * px_to_m
            y_world = (svg_height - (y + h/2)) * px_to_m
            
            # Debug: Print window dimensions and position
            logger.info(f"Creating Window {i} at ({x_world:.3f}, {y_world:.3f}), size=({w*px_to_m:.3f}x{h*px_to_m:.3f})")
            
            # Plan-aligned extents
            plan_len = max(w, h) * px_to_m
            window_height_m = max(0.01, window_head - window_sill)
            # Ensure reasonable default opening length so visuals are not tiny
            base_len = max(plan_len, window_default_len)
            margin_x = 0.01  # 1 cm margin along length
            margin_y = 0.0   # keep thickness exact to wall thickness
            visual_len = base_len + 2.0 * margin_x
            
            # Create window as a frame with glass
            # First create the frame. Use size=2 so scale=dim/2 maps to exact dimensions
            bpy.ops.mesh.primitive_cube_add(size=2.0, location=(x_world, y_world, window_sill + window_height_m/2))
            window_obj = bpy.context.active_object
            window_obj.name = f"Window_{i:03d}_{int(plan_len*100)}x{int(window_height_m*100)}"
            # Link to SVG opening id for later alignment
            try:
                window_obj["open_id"] = str(window.get('id', f"window_{i}"))
            except Exception:
                pass
            
            # Scale to plan length and vertical height; set thickness slightly smaller than wall thickness
            frame_thickness = max(0.005, wall_thickness_m - 2.0 * fit_gap_window)
            window_obj.scale = (visual_len/2, frame_thickness/2, window_height_m/2)
            # Seat window to one face so opposite face shows daylight (prevents coplanar flicker)
            seat_delta_w = seat_sign_window * max(0.0, (wall_thickness_m - frame_thickness) * 0.5)
            if w >= h:
                # Horizontal opening: thickness axis is world Y
                window_obj.location.y += seat_delta_w
            else:
                # Vertical opening: thickness axis is world X
                window_obj.location.x += seat_delta_w
            
            # Set rotation: vertical openings rotate 90 degrees in Z
            try:
                window_obj.rotation_euler.z = 0.0 if w >= h else math.pi * 0.5
            except Exception:
                window_obj.rotation_euler.z = 0.0
            # Do not draw in front; let cutout occlude appropriately
            try:
                window_obj.show_in_front = False
            except Exception:
                pass
            # Add small bevel for realism
            try:
                bev = window_obj.modifiers.new(name='Bevel', type='BEVEL')
                bev.width = 0.003
                bev.segments = 2
                bev.limit_method = 'ANGLE'
            except Exception:
                pass
            
            # Create a cutting solid for the window opening: between sill and head
            add_opening(window, "window_opening", window_sill, window_head,
                        plane_margin_x=margin_x, plane_margin_y=margin_y, z_margin=window_depth)
            
            # Add glass material to the window (more visible)
            if window_obj.data.materials:
                window_obj.data.materials[0] = window_material
            else:
                window_obj.data.materials.append(window_material)
            
            # Make window more visible
            for node in window_material.node_tree.nodes:
                if node.type == 'BSDF_GLASS':
                    node.inputs["Color"].default_value = (0.7, 0.8, 1.0, 1.0)  # Brighter blue
                elif node.type == 'EMISSION':
                    node.inputs["Color"].default_value = (0.7, 0.8, 1.0, 1.0)
                    node.inputs["Strength"].default_value = 1.5  # Slightly stronger emission
            
            # Position the window object at the sill/head center
            wall_offset = 0.01  # Slight offset to prevent z-fighting (kept if desired)
            window_obj.location.x = x_world
            window_obj.location.y = y_world
            window_obj.location.z = window_sill + window_height_m/2
            
            # Rotate to align with wall (not required for axis-aligned rectangles)
            # Windows are placed axis-aligned; rotation can be added if needed based on wall orientation.
            
            # Apply frame material (prefer PBR if available), keep glass as a separate pane
            if "WindowFrameMaterial" in bpy.data.materials:
                window_frame_mat = bpy.data.materials["WindowFrameMaterial"]
            else:
                # Build frame material
                if 'materials_root' in locals() and materials_root and (materials_root / 'windowframe').exists():
                    window_frame_mat = bpy.data.materials.new("WindowFrameMaterial")
                    try:
                        setup_pbr_nodes(window_frame_mat, materials_root / 'windowframe', uv_scale=1.0)
                    except Exception:
                        window_frame_mat = build_procedural_plaster("WindowFrameMaterial")
                else:
                    # Painted wood/metal frame
                    window_frame_mat = bpy.data.materials.new("WindowFrameMaterial")
                    window_frame_mat.use_nodes = True
                    fnodes = window_frame_mat.node_tree.nodes
                    flinks = window_frame_mat.node_tree.links
                    fnodes.clear()
                    fout = fnodes.new('ShaderNodeOutputMaterial')
                    fbsdf = fnodes.new('ShaderNodeBsdfPrincipled')
                    fbsdf.inputs['Base Color'].default_value = (0.95, 0.95, 0.95, 1.0)
                    fbsdf.inputs['Roughness'].default_value = 0.55
                    try:
                        fbsdf.inputs['Sheen Tint'].default_value = 0.2
                    except Exception:
                        pass
                    flinks.new(fbsdf.outputs['BSDF'], fout.inputs['Surface'])
            if window_obj.data.materials:
                window_obj.data.materials.clear()
            window_obj.data.materials.append(window_frame_mat)
            
            # Make sure the material is properly assigned
            for poly in window_obj.data.polygons:
                poly.material_index = 0
                
            # Update the viewport display
            window_obj.data.update()

            # Create an inner glass pane object (thin cube), centered inside frame
            try:
                glass_thickness = 0.006
                # Use slightly smaller panel than frame to avoid z-fight
                pane_len = max(0.1, visual_len * 0.92)
                pane_h = max(0.05, window_height_m * 0.92)
                bpy.ops.mesh.primitive_cube_add(size=2.0, location=(x_world, y_world, window_sill + window_height_m/2))
                glass_obj = bpy.context.active_object
                glass_obj.name = f"GlassPane_{i:03d}"
                glass_obj.scale = (pane_len/2, glass_thickness/2, pane_h/2)
                # Align orientation with window frame
                try:
                    glass_obj.rotation_euler.z = window_obj.rotation_euler.z
                except Exception:
                    pass
                # Slight seating toward same face as frame if any
                try:
                    if w >= h:
                        glass_obj.location.y += seat_delta_w
                    else:
                        glass_obj.location.x += seat_delta_w
                except Exception:
                    pass
                # Assign glass material created earlier
                if glass_obj.data.materials:
                    glass_obj.data.materials.clear()
                glass_obj.data.materials.append(window_material)
                # Link to windows collection
                try:
                    if glass_obj.name not in coll_windows.objects:
                        coll_windows.objects.link(glass_obj)
                except Exception:
                    pass
            except Exception:
                pass

            # Add a soft area fill at each window to simulate bounce light
            try:
                fill_data = bpy.data.lights.new(name=f"WinFill_{i:03d}", type='AREA')
                fill_data.shape = 'RECTANGLE'
                # Energy: higher in cinematic, modest otherwise
                fill_data.energy = 3500.0 if cinematic else 1200.0
                fill_obj = bpy.data.objects.new(name=f"WinFill_{i:03d}", object_data=fill_data)
                coll_lights.objects.link(fill_obj)
                # Place just inside above the window, pointing downwards
                fill_obj.location = (x_world, y_world, max(window_head + 0.2, wall_h*0.8))
                try:
                    fill_data.size = max(1.0, visual_len)
                    fill_data.size_y = 0.35
                except Exception:
                    pass
                # Aim downward
                fill_obj.rotation_euler = (math.radians(90), 0, 0)
                # Keep lights visible in viewport so Rendered preview matches the final render
                try:
                    fill_obj.hide_viewport = False
                except Exception:
                    pass
            except Exception:
                pass
            
            # Make sure the object is visible in both viewport and render
            window_obj.hide_viewport = False
            window_obj.hide_render = False
            window_obj.hide_set(False)
            
            # Set up viewport display for transparency
            window_obj.show_transparent = True
            
            # Do not add solidify: keep exact wall thickness to fit cutout
            
            # Ensure object is in the right collection and view layer
            if window_obj.name not in coll_windows.objects:
                coll_windows.objects.link(window_obj)
            if window_obj.name not in bpy.context.view_layer.objects:
                bpy.context.view_layer.active_layer_collection.collection.objects.link(window_obj)
            
            # Ensure the object is visible and selectable
            window_obj.hide_set(False)
            window_obj.hide_viewport = False
            window_obj.hide_render = False

            window_obj.hide_select = False
            
            # Add small text label above the window
            bpy.ops.object.text_add(location=(x_world, y_world, wall_h + 0.1))
            text_obj = bpy.context.active_object
            text_obj.name = f"window_label_{i}"
            text_obj.data.body = f"W{i}"  # Shorter label
            text_obj.data.size = 0.1
            text_obj.data.align_x = 'CENTER'
            
            # Make text face the camera
            text_obj.rotation_euler = (1.5708, 0, 1.5708)  # Rotate to face up
            
            # Make text smaller and less obtrusive
            text_obj.scale = (0.4, 0.4, 0.4)
            # Ensure label is always visible in viewport
            try:
                text_obj.show_in_front = True
            except Exception:
                pass
            
            # Apply debug material to text
            debug_material = bpy.data.materials.get("DebugMaterial")
            if debug_material:
                text_obj.data.materials.append(debug_material)
            
        except Exception as e:
            logger.error(f"Failed to create window {i}: {str(e)}")
            import traceback
            logger.error(traceback.format_exc())

    # Helper: get 2D AABB in world space for an object (XY only)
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

    # Apply boolean Difference assigning each opening to its best matching wall,
    # and size each opening based on the overlap with the wall length axis.
    if opening_objs:
        # Helper to compute world center and sizes from bound_box
        def center_size_xy(obj):
            xs, ys = [], []
            for v in obj.bound_box:
                co = obj.matrix_world @ Vector((v[0], v[1], v[2]))
                xs.append(co.x)
                ys.append(co.y)
            min_x, max_x = min(xs), max(xs)
            min_y, max_y = min(ys), max(ys)
            return ((min_x + max_x) * 0.5, (min_y + max_y) * 0.5, max_x - min_x, max_y - min_y)

        # Default/Minimum opening lengths along the wall (meters)
        door_default_len = 0.90
        door_min_len = 0.70
        window_default_len = 1.20
        window_min_len = 0.50

        # Gather wall info
        wall_infos = []
        for _wall in wall_objs:
            cx, cy, sx, sy = center_size_xy(_wall)
            wall_infos.append({
                'obj': _wall,
                'is_horizontal': bool(_wall.get('is_horizontal', True)),
                'cx': cx, 'cy': cy, 'sx': sx, 'sy': sy
            })

        # Assign openings
        assignments = {wi['obj']: [] for wi in wall_infos}
        for op in opening_objs:
            ocx, ocy, osx, osy = center_size_xy(op)
            open_is_horizontal = (osx >= osy)
            best = None
            best_dist = 1e9
            # First pass: only walls with matching orientation and axis overlap
            for wi in wall_infos:
                if wi['is_horizontal'] != open_is_horizontal:
                    continue
                # Axis overlap along the wall length axis
                if open_is_horizontal:
                    # Check X overlap
                    wa = (wi['cx'] - wi['sx']*0.5, wi['cx'] + wi['sx']*0.5)
                    oa = (ocx - osx*0.5, ocx + osx*0.5)
                    overlap = not (oa[1] < wa[0] or oa[0] > wa[1])
                    if not overlap:
                        continue
                    # Perpendicular distance in Y
                    dist = abs(ocy - wi['cy'])
                    thresh = (wi['sy']*0.5 + osy*0.5 + 0.02)
                else:
                    # Check Y overlap
                    wa = (wi['cy'] - wi['sy']*0.5, wi['cy'] + wi['sy']*0.5)
                    oa = (ocy - osy*0.5, ocy + osy*0.5)
                    overlap = not (oa[1] < wa[0] or oa[0] > wa[1])
                    if not overlap:
                        continue
                    # Perpendicular distance in X
                    dist = abs(ocx - wi['cx'])
                    thresh = (wi['sx']*0.5 + osx*0.5 + 0.02)
                if dist <= thresh and dist < best_dist:
                    best = wi
                    best_dist = dist

            # Fallback: pick nearest wall of matching orientation by perpendicular distance
            if best is None:
                for wi in wall_infos:
                    if wi['is_horizontal'] != open_is_horizontal:
                        continue
                    dist = abs((ocy - wi['cy']) if open_is_horizontal else (ocx - wi['cx']))
                    if dist < best_dist:
                        best = wi
                        best_dist = dist

            if best is not None:
                assignments[best['obj']].append(op)

        # Apply the assigned booleans using per-wall cutters sized to overlap
        assigned_names = set()
        for wi in wall_infos:
            _wall = wi['obj']
            if _wall not in assignments or not assignments[_wall]:
                continue
            cx, cy, sx, sy = wi['cx'], wi['cy'], wi['sx'], wi['sy']
            is_h = wi['is_horizontal']
            wa_x1, wa_x2 = cx - sx*0.5, cx + sx*0.5
            wa_y1, wa_y2 = cy - sy*0.5, cy + sy*0.5
            # Backup original mesh before destructive booleans
            try:
                _wall_backup_mesh = _wall.data.copy()
            except Exception:
                _wall_backup_mesh = None

            for op in assignments[_wall]:
                ocx, ocy, osx, osy = center_size_xy(op)
                name = op.name
                is_window = name.startswith("window_opening_")
                is_door = name.startswith("door_opening_")
                assigned_names.add(name)
                # Determine desired length along wall
                if is_h:
                    oa_x1, oa_x2 = ocx - osx*0.5, ocx + osx*0.5
                    overlap_len = max(0.0, min(wa_x2, oa_x2) - max(wa_x1, oa_x1))
                    new_len = overlap_len
                    if is_door:
                        if new_len < door_min_len: new_len = door_default_len
                    else:
                        if new_len < window_min_len: new_len = window_default_len
                    # Clamp opening length to wall length to avoid removing the whole wall
                    wall_len = sx
                    max_len = max(0.05, wall_len - 2.0*open_length_margin - 0.02)
                    if new_len > max_len:
                        logger.debug(f"Clamped opening length from {new_len:.3f} to {max_len:.3f} for {_wall.name}")
                        new_len = max_len
                    new_thk = sy  # wall thickness along Y
                    cut_cx = min(max(ocx, wa_x1), wa_x2)
                    cut_cy = cy
                    if LEGACY_MODE:
                        dim_x = new_len + 2.0*0.01
                        dim_y = new_thk
                    else:
                        dim_x = new_len + 2.0*open_length_margin
                        dim_y = new_thk + 2.0*open_thickness_margin
                else:
                    oa_y1, oa_y2 = ocy - osy*0.5, ocy + osy*0.5
                    overlap_len = max(0.0, min(wa_y2, oa_y2) - max(wa_y1, oa_y1))
                    new_len = overlap_len
                    if is_door:
                        if new_len < door_min_len: new_len = door_default_len
                    else:
                        if new_len < window_min_len: new_len = window_default_len
                    # Clamp opening length to wall length to avoid removing the whole wall
                    wall_len = sy
                    max_len = max(0.05, wall_len - 2.0*open_length_margin - 0.02)
                    if new_len > max_len:
                        logger.debug(f"Clamped opening length from {new_len:.3f} to {max_len:.3f} for {_wall.name}")
                        new_len = max_len
                    new_thk = sx  # wall thickness along X
                    cut_cx = cx
                    cut_cy = min(max(ocy, wa_y1), wa_y2)
                    if LEGACY_MODE:
                        dim_x = new_thk
                        dim_y = new_len + 2.0*0.01
                    else:
                        dim_x = new_thk + 2.0*open_thickness_margin
                        dim_y = new_len + 2.0*open_length_margin

                # Vertical extents
                if is_window:
                    z0, z1 = window_sill, window_head
                else:
                    z0, z1 = 0.0, door_height
                z_h = (z1 - z0) if LEGACY_MODE else (z1 - z0) + 2.0*z_cut_margin
                cut_cz = z0 + (z1 - z0)*0.5

                # Build a dedicated cutter (replace coarse op for accuracy)
                cut = make_box(f"cut_{name}", cut_cx, cut_cy, max(1e-6, dim_x), max(1e-6, dim_y), max(1e-6, z_h))
                cut.location.z = cut_cz
                # Make cutters unobtrusive
                try:
                    cut.display_type = 'WIRE'
                except Exception:
                    pass
                cut.hide_render = True
                coll_openings.objects.link(cut)

                logger.info(f"Cut {name} -> wall { _wall.name } len={new_len:.3f} thk={new_thk:.3f} at ({cut_cx:.3f},{cut_cy:.3f}) z=({z0:.2f}-{z1:.2f})")
                # Record opening debug data
                try:
                    rec = {
                        'opening_name': name,
                        'type': ('door' if is_door else 'window'),
                        'open_id': name.split('_', 2)[-1],
                        'assigned_wall': _wall.name,
                        'wall_is_horizontal': bool(is_h),
                        'wall_center': [float(cx), float(cy)],
                        'wall_size': [float(sx), float(sy)],
                        'opening_center': [float(ocx), float(ocy)],
                        'opening_size': [float(osx), float(osy)],
                        'overlap_len': float(overlap_len),
                        'target_len': float(new_len),
                        'target_thickness': float(new_thk),
                        'cut_center': [float(cut_cx), float(cut_cy), float(cut_cz)],
                        'cut_dims': [float(dim_x), float(dim_y), float(z_h)],
                        'vertical': {'z0': float(z0), 'z1': float(z1)}
                    }
                except Exception:
                    rec = None

                if USE_ALIGN_VISUALS:
                    # Disabled for legacy revert; keep visuals as originally placed
                    pass
                # Attach visual info to debug record
                try:
                    if rec is not None:
                        if is_door and vis is not None:
                            rec['visual'] = {
                                'name': vis.name,
                                'location': [float(cut_cx), float(cut_cy), float((z0 + z1) * 0.5)],
                                'rotation_z_deg': 0.0,
                                'scale_xy': [float(vis.scale.x), float(vis.scale.y)],
                                'height_m': float(z1 - z0)
                            }
                        elif is_window and vis is not None:
                            rec['visual'] = {
                                'name': vis.name,
                                'location': [float(cut_cx), float(cut_cy), float(z0 + (z1 - z0) * 0.5)],
                                'rotation_z_deg': 0.0,
                                'scale_xy': [float(vis.scale.x), float(vis.scale.y)],
                                'height_m': float(z1 - z0)
                            }
                except Exception:
                    pass
                # Append record
                try:
                    if rec is not None:
                        debug_data['openings'].append(rec)
                except Exception:
                    pass

                # Apply boolean with EXACT/FAST or keep as non-destructive modifier
                pre_v = len(_wall.data.vertices)
                pre_f = len(_wall.data.polygons)
                bool_mod = _wall.modifiers.new(name=f"Cut_{name}", type='BOOLEAN')
                bool_mod.operation = 'DIFFERENCE'
                try:
                    bool_mod.solver = 'EXACT'
                except Exception:
                    bool_mod.solver = 'FAST'
                bool_mod.object = cut
                # Safer boolean options (if available in this Blender version)
                for attr, val in (('use_hole_tolerant', True), ('use_self', False)):
                    try:
                        setattr(bool_mod, attr, val)
                    except Exception:
                        pass

                if APPLY_BOOLEANS:
                    # Ensure correct selection and mode for applying modifier
                    try:
                        bpy.ops.object.select_all(action='DESELECT')
                    except Exception:
                        pass
                    try:
                        _wall.select_set(True)
                    except Exception:
                        pass
                    bpy.context.view_layer.objects.active = _wall
                    try:
                        bpy.ops.object.mode_set(mode='OBJECT')
                    except Exception:
                        pass
                    # Ensure depsgraph is up-to-date
                    try:
                        bpy.context.view_layer.update()
                    except Exception:
                        pass
                    exact_ok = True
                    try:
                        bpy.ops.object.modifier_apply(modifier=bool_mod.name)
                    except Exception as e:
                        exact_ok = False
                        logger.warning(f"EXACT boolean failed on {_wall.name}: {e}")
                    post_v = len(_wall.data.vertices)
                    post_f = len(_wall.data.polygons)
                    if not exact_ok or (post_v == pre_v and post_f == pre_f):
                        logger.info(f"Boolean EXACT made no change on {_wall.name}; trying FAST solver")
                        try:
                            fb = _wall.modifiers.new(name=f"CutFAST_{name}", type='BOOLEAN')
                            fb.operation = 'DIFFERENCE'
                            try:
                                fb.solver = 'FAST'
                            except Exception:
                                pass
                            fb.object = cut
                            for attr, val in (('use_hole_tolerant', True), ('use_self', False)):
                                try:
                                    setattr(fb, attr, val)
                                except Exception:
                                    pass
                            try:
                                bpy.ops.object.select_all(action='DESELECT')
                            except Exception:
                                pass
                            try:
                                _wall.select_set(True)
                            except Exception:
                                pass
                            bpy.context.view_layer.objects.active = _wall
                            try:
                                bpy.ops.object.mode_set(mode='OBJECT')
                            except Exception:
                                pass
                            # Ensure depsgraph is up-to-date
                            try:
                                bpy.context.view_layer.update()
                            except Exception:
                                pass
                            bpy.ops.object.modifier_apply(modifier=fb.name)
                            logger.info(f"Boolean FAST applied on {_wall.name}")
                        except Exception as e:
                            logger.error(f"FAST boolean failed on {_wall.name}: {e}")
                    # Remove cutter to avoid confusion
                    try:
                        coll_openings.objects.unlink(cut)
                    except Exception:
                        pass
                    try:
                        bpy.data.objects.remove(cut, do_unlink=True)
                    except Exception:
                        pass
                else:
                    # Non-destructive: keep modifier and cutter; just hide cutter
                    try:
                        cut.hide_set(True)
                        cut.hide_render = True
                    except Exception:
                        pass

                # Optional viewport-only overlay to visualize openings in top view
                if use_opening_overlays:
                    try:
                        overlay_name = f"ovr_{name}"
                        # Place overlay ABOVE wall top so it renders clearly in top view
                        bpy.ops.mesh.primitive_plane_add(size=1.0, location=(cut_cx, cut_cy, wall_h + 0.01))
                        ovr = bpy.context.active_object
                        ovr.name = overlay_name
                        # Scale to match the plan opening footprint
                        ovr.scale = (max(1e-6, dim_x * 0.5), max(1e-6, dim_y * 0.5), 1.0)
                        # Draw in front to ensure visibility in viewport
                        try:
                            ovr.show_in_front = True
                        except Exception:
                            pass
                        try:
                            ovr.display_type = 'SOLID'
                        except Exception:
                            pass
                        # Assign bright emissive material so it pops in render
                        try:
                            mat_name = 'DoorOverlayMat' if is_door else 'WindowOverlayMat'
                            mat = bpy.data.materials.get(mat_name)
                            if mat is None:
                                mat = bpy.data.materials.new(mat_name)
                                mat.use_nodes = True
                                nodes = mat.node_tree.nodes
                                links = mat.node_tree.links
                                nodes.clear()
                                out = nodes.new('ShaderNodeOutputMaterial')
                                emis = nodes.new('ShaderNodeEmission')
                                emis.inputs['Strength'].default_value = 3.0
                                emis.inputs['Color'].default_value = ((1.0, 0.2, 0.2, 1.0) if is_door else (0.1, 0.6, 1.0, 1.0))
                                links.new(emis.outputs['Emission'], out.inputs['Surface'])
                                try:
                                    mat.blend_method = 'OPAQUE'
                                    mat.shadow_method = 'NONE'
                                except Exception:
                                    pass
                            if ovr.data.materials:
                                ovr.data.materials.clear()
                            ovr.data.materials.append(mat)
                        except Exception:
                            pass
                        # Ensure visible in both viewport and render
                        ovr.hide_render = False
                        try:
                            ovr.hide_set(False)
                        except Exception:
                            pass
                        # Link overlay into Doors/Windows collection so it recenters with them
                        try:
                            target_coll = coll_doors if is_door else coll_windows
                            if ovr.name not in target_coll.objects:
                                target_coll.objects.link(ovr)
                        except Exception:
                            pass
                    except Exception as _e:
                        logger.debug(f"Overlay creation failed for {name}: {_e}")

                # Optional: Cut a very thin notch on the top face so the opening is visible from top view
                if CREATE_PLAN_GAP:
                    try:
                        notch_h = 0.05  # 5 cm deep notch for clear top-view visibility
                        notch = make_box(f"plan_gap_{name}", cut_cx, cut_cy, max(1e-6, dim_x), max(1e-6, dim_y), notch_h)
                        notch.location.z = wall_h - notch_h * 0.5
                        # Apply boolean for notch
                        gap_mod = _wall.modifiers.new(name=f"PlanGap_{name}", type='BOOLEAN')
                        gap_mod.operation = 'DIFFERENCE'
                        try:
                            gap_mod.solver = 'EXACT'
                        except Exception:
                            gap_mod.solver = 'FAST'
                        gap_mod.object = notch
                        try:
                            bpy.ops.object.select_all(action='DESELECT')
                        except Exception:
                            pass
                        try:
                            _wall.select_set(True)
                        except Exception:
                            pass
                        bpy.context.view_layer.objects.active = _wall
                        try:
                            bpy.ops.object.mode_set(mode='OBJECT')
                        except Exception:
                            pass
                        try:
                            bpy.ops.object.modifier_apply(modifier=gap_mod.name)
                        except Exception as e:
                            logger.warning(f"Plan gap boolean failed for {_wall.name}: {e}")
                        # Remove notch cube
                        try:
                            bpy.data.objects.remove(notch, do_unlink=True)
                        except Exception:
                            pass
                    except Exception as _e:
                        logger.debug(f"Plan gap creation failed for {name}: {_e}")

                # Remove the cutter to avoid clutter and skewing viewport framing
                try:
                    bpy.data.objects.remove(cut, do_unlink=True)
                except Exception:
                    try:
                        cut.hide_set(True)
                        cut.hide_render = True
                    except Exception:
                        pass

            # Validate wall did not disappear after booleans; restore backup if needed
            try:
                post_faces = len(_wall.data.polygons)
                if post_faces == 0:
                    logger.warning(f"Wall {_wall.name} lost all faces after booleans; restoring backup")
                    if _wall_backup_mesh is not None:
                        _wall.data = _wall_backup_mesh
                        _wall_backup_mesh = None
                else:
                    # Check bbox area change; if collapsed too much, restore
                    _, _, post_sx, post_sy = center_size_xy(_wall)
                    pre_area = max(1e-6, sx * sy)
                    post_area = max(0.0, post_sx * post_sy)
                    if post_area < min(0.01, pre_area * 0.2):
                        logger.warning(f"Wall {_wall.name} collapsed after booleans (area {post_area:.4f} vs {pre_area:.4f}); restoring backup")
                        if _wall_backup_mesh is not None:
                            _wall.data = _wall_backup_mesh
                            _wall_backup_mesh = None
                    else:
                        # If backup not used, free it
                        if _wall_backup_mesh is not None:
                            try:
                                bpy.data.meshes.remove(_wall_backup_mesh)
                            except Exception:
                                pass
            except Exception as _e:
                logger.debug(f"Post-boolean validation failed for {_wall.name}: {_e}")

        # Record any unassigned openings
        try:
            assigned = assigned_names
            for op in opening_objs:
                if op.name in assigned:
                    continue
                ocx, ocy, osx, osy = center_size_xy(op)
                k = 'door' if op.name.startswith('door_opening_') else 'window'
                debug_data['openings'].append({
                    'opening_name': op.name,
                    'type': k,
                    'open_id': op.name.split('_', 2)[-1],
                    'assigned_wall': None,
                    'opening_center': [float(ocx), float(ocy)],
                    'opening_size': [float(osx), float(osy)],
                    'unassigned': True
                })
        except Exception:
            pass

        # Hide coarse opening solids
        for op in opening_objs:
            op.hide_set(True)
            op.hide_render = True

    # Optional: add simple material to walls
    mat = bpy.data.materials.new(name="WallMat")
    mat.diffuse_color = (0.8, 0.8, 0.8, 1.0)
    for _wall in wall_objs:
        if _wall.data.materials:
            _wall.data.materials[0] = mat
        else:
            _wall.data.materials.append(mat)

    # Geometry cleanup: merge close verts, recalc normals on each wall
    for _wall in wall_objs:
        bpy.ops.object.select_all(action='DESELECT')
        _wall.select_set(True)
        bpy.context.view_layer.objects.active = _wall
        try:
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_all(action='SELECT')
            # A small threshold in meters
            try:
                bpy.ops.mesh.remove_doubles(threshold=0.0001)
            except Exception:
                bpy.ops.mesh.merge_by_distance(distance=0.0001)
            bpy.ops.mesh.normals_make_consistent(inside=False)
        finally:
            bpy.ops.object.mode_set(mode='OBJECT')

    # Compute bounds across all walls to center scene, add ground, lights, and camera
    xs = []
    ys = []
    for _wall in wall_objs:
        mw = _wall.matrix_world
        for v in _wall.data.vertices:
            co = mw @ v.co
            xs.append(co.x)
            ys.append(co.y)
    min_x = min(xs); max_x = max(xs)
    min_y = min(ys); max_y = max(ys)
    cx = 0.5 * (min_x + max_x)
    cy = 0.5 * (min_y + max_y)
    size_x = max_x - min_x
    size_y = max_y - min_y
    pad = max(size_x, size_y) * 0.1 + 0.5
    # Store recentring offset for debugging
    try:
        debug_data['recentering_offset'] = {'x': float(cx), 'y': float(cy)}
        debug_data['scene_bounds'] = {'min_x': float(min_x), 'min_y': float(min_y), 'max_x': float(max_x), 'max_y': float(max_y)}
    except Exception:
        pass

    # Move all walls to center XY around origin
    for _wall in wall_objs:
        _wall.location.x -= cx
        _wall.location.y -= cy
    # Also shift Doors/Windows/Lights (visual objects) if present
    for coll in (coll_doors, coll_windows, coll_lights):
        for obj in list(coll.objects):
            obj.location.x -= cx
            obj.location.y -= cy
    # Shift opening solids (if any remain hidden) and all debug markers/labels
    for coll in (coll_openings, debug_coll):
        try:
            for obj in list(coll.objects):
                obj.location.x -= cx
                obj.location.y -= cy
        except Exception:
            pass
    # Shift debug grid if it exists
    try:
        grid.location.x -= cx
        grid.location.y -= cy
    except Exception:
        pass

    # Remove any old Ground objects to avoid duplicates
    try:
        for obj in list(bpy.data.objects):
            if obj.type == 'MESH' and obj.name.startswith('Ground'):
                for coll in list(obj.users_collection):
                    coll.objects.unlink(obj)
                bpy.data.objects.remove(obj, do_unlink=True)
    except Exception:
        pass

    # Ground plane aligned using a smart approach: use inner faces of outermost walls
    # After recentering, compute inner extents from the most extreme horizontal/vertical walls
    def _center_size_xy(obj):
        xs, ys = [], []
        for v in obj.bound_box:
            co = obj.matrix_world @ Vector((v[0], v[1], v[2]))
            xs.append(co.x)
            ys.append(co.y)
        min_x_, max_x_ = min(xs), max(xs)
        min_y_, max_y_ = min(ys), max(ys)
        return (0.5 * (min_x_ + max_x_), 0.5 * (min_y_ + max_y_), max_x_ - min_x_, max_y_ - min_y_)

    min_horiz_y = float('inf'); min_horiz_thick = None
    max_horiz_y = -float('inf'); max_horiz_thick = None
    min_vert_x = float('inf');  min_vert_thick  = None
    max_vert_x = -float('inf'); max_vert_thick  = None
    # Also track global recentered bounds as fallback
    rec_min_x = float('inf'); rec_max_x = -float('inf')
    rec_min_y = float('inf'); rec_max_y = -float('inf')
    for _w in wall_objs:
        cxw, cyw, sxw, syw = _center_size_xy(_w)
        # Update global bounds
        rec_min_x = min(rec_min_x, cxw - sxw * 0.5)
        rec_max_x = max(rec_max_x, cxw + sxw * 0.5)
        rec_min_y = min(rec_min_y, cyw - syw * 0.5)
        rec_max_y = max(rec_max_y, cyw + syw * 0.5)
        # Determine orientation by longer axis
        if sxw >= syw:  # horizontal wall (longer in X, thin in Y)
            if cyw < min_horiz_y:
                min_horiz_y = cyw
                min_horiz_thick = syw
            if cyw > max_horiz_y:
                max_horiz_y = cyw
                max_horiz_thick = syw
        else:  # vertical wall (longer in Y, thin in X)
            if cxw < min_vert_x:
                min_vert_x = cxw
                min_vert_thick = sxw
            if cxw > max_vert_x:
                max_vert_x = cxw
                max_vert_thick = sxw

    # Compute inner faces from extremes; fall back to recentered bounds if needed
    wt = wall_thickness_m
    inner_min_x = (min_vert_x + (min_vert_thick if min_vert_thick is not None else wt) * 0.5) if min_vert_x < float('inf') else (rec_min_x + wt)
    inner_max_x = (max_vert_x - (max_vert_thick if max_vert_thick is not None else wt) * 0.5) if max_vert_x > -float('inf') else (rec_max_x - wt)
    inner_min_y = (min_horiz_y + (min_horiz_thick if min_horiz_thick is not None else wt) * 0.5) if min_horiz_y < float('inf') else (rec_min_y + wt)
    inner_max_y = (max_horiz_y - (max_horiz_thick if max_horiz_thick is not None else wt) * 0.5) if max_horiz_y > -float('inf') else (rec_max_y - wt)

    # Inside (inner faces) sizes and center
    inside_size_x = max(0.1, inner_max_x - inner_min_x)
    inside_size_y = max(0.1, inner_max_y - inner_min_y)
    inside_cx = 0.5 * (inner_min_x + inner_max_x)
    inside_cy = 0.5 * (inner_min_y + inner_max_y)

    # Outer footprint (covers under walls) sizes and center
    outer_size_x = max(0.1, rec_max_x - rec_min_x)
    outer_size_y = max(0.1, rec_max_y - rec_min_y)
    outer_cx = 0.5 * (rec_min_x + rec_max_x)
    outer_cy = 0.5 * (rec_min_y + rec_max_y)

    # Choose floor placement based on FLOOR_MODE
    if FLOOR_MODE == 'inside':
        sel_cx, sel_cy = inside_cx, inside_cy
        sel_sx, sel_sy = inside_size_x, inside_size_y
    elif FLOOR_MODE == 'outer':
        sel_cx, sel_cy = outer_cx, outer_cy
        sel_sx, sel_sy = outer_size_x, outer_size_y
    else:  # smart
        area_inside = inside_size_x * inside_size_y
        area_outer = outer_size_x * outer_size_y
        # Prefer the larger plausible area to avoid a tiny central floor
        if area_inside <= area_outer:
            sel_cx, sel_cy = outer_cx, outer_cy
            sel_sx, sel_sy = outer_size_x, outer_size_y
        else:
            sel_cx, sel_cy = inside_cx, inside_cy
            sel_sx, sel_sy = inside_size_x, inside_size_y

    # Enlarge selected footprint by the same pad used for camera framing
    try:
        floor_margin = float(pad)
    except Exception:
        floor_margin = 0.5
    sel_sx = max(0.1, sel_sx + 2.0 * floor_margin)
    sel_sy = max(0.1, sel_sy + 2.0 * floor_margin)

    # Expand to square covering full camera view so floor never appears "small"
    try:
        view_span = max(size_x, size_y) + 2.0 * pad
    except Exception:
        view_span = max(sel_sx, sel_sy)
    sel_sx = max(sel_sx, view_span)
    sel_sy = max(sel_sy, view_span)
    # Apply optional extra scaling factor
    try:
        sel_sx *= float(FLOOR_EXTRA_SCALE)
        sel_sy *= float(FLOOR_EXTRA_SCALE)
    except Exception:
        pass

    # Place floor at origin so it stays aligned with recentered walls
    bpy.ops.mesh.primitive_plane_add(size=1.0, location=(0.0, 0.0, -0.001))
    ground = bpy.context.active_object
    ground.name = "Ground"
    # Compute a camera-required view width based on aspect so the floor fills the frame
    try:
        aspect = max(0.1, bpy.context.scene.render.resolution_x / bpy.context.scene.render.resolution_y)
    except Exception:
        aspect = 16/9
    try:
        cam_required_width = max(sel_sx, sel_sy * aspect) * 1.06
    except Exception:
        cam_required_width = max(sel_sx, sel_sy) * 1.06
    cam_required_height = cam_required_width / aspect
    # Scale ground to completely fill the camera view
    ground.scale = (0.5 * cam_required_width, 0.5 * cam_required_height, 1.0)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    # Create/assign floor material (prefer PBR if available, else neutral procedural)
    if "FloorMaterial" in bpy.data.materials:
        floor_mat = bpy.data.materials["FloorMaterial"]
    else:
        if materials_root and (materials_root / 'floor').exists():
            floor_mat = bpy.data.materials.new(name="FloorMaterial")
            try:
                setup_pbr_nodes(floor_mat, materials_root / 'floor', uv_scale=2.0)
            except Exception:
                floor_mat = build_procedural_floor("FloorMaterial")
        else:
            floor_mat = build_procedural_floor("FloorMaterial")
    if ground.data.materials:
        ground.data.materials[0] = floor_mat
    else:
        ground.data.materials.append(floor_mat)
    # Debug record of floor placement
    try:
        debug_data['floor'] = {
            'mode': FLOOR_MODE,
            'chosen_center': [float(sel_cx), float(sel_cy)],
            'anchored_center': [0.0, 0.0],
            'size': [float(sel_sx), float(sel_sy)],
            'cam_fill_size': [float(cam_required_width), float(cam_required_height)],
            'view_span': float(view_span) if 'view_span' in locals() else None,
            'pad': float(pad) if 'pad' in locals() else None,
            'extra_scale': float(FLOOR_EXTRA_SCALE)
        }
    except Exception:
        pass

    # World background: HDRI for cinematic, else physical sky
    world = bpy.context.scene.world
    if not world:
        world = bpy.data.worlds.new("World")
        bpy.context.scene.world = world
    world.use_nodes = True
    try:
        wnodes = world.node_tree.nodes
        wlinks = world.node_tree.links
        wnodes.clear()
        wout = wnodes.new('ShaderNodeOutputWorld')
        # Auto-discover an HDRI in assets/hdri if cinematic is on and --hdri wasn't given
        auto_hdri = None
        if cinematic and not hdri:
            try:
                from pathlib import Path as _Path
                _base = _Path(__file__).resolve()
                candidates = [
                    _base.parent / 'assets' / 'hdri',
                    _base.parent.parent / 'assets' / 'hdri'
                ]
                for _folder in candidates:
                    if _folder.exists():
                        for _ext in ('*.hdr', '*.exr'):
                            _files = sorted(_folder.glob(_ext))
                            if _files:
                                auto_hdri = str(_files[0])
                                break
                    if auto_hdri:
                        break
            except Exception:
                auto_hdri = None

        use_hdri = bool(cinematic and (hdri or auto_hdri))
        if use_hdri:
            import os
            env = wnodes.new('ShaderNodeTexEnvironment')
            _hdri_path = hdri or auto_hdri
            if _hdri_path and os.path.exists(_hdri_path):
                env.image = bpy.data.images.load(_hdri_path)
            bg = wnodes.new('ShaderNodeBackground')
            # Strong strength to drive interior lighting from HDRI
            bg.inputs['Strength'].default_value = 3.5
            wlinks.new(env.outputs['Color'], bg.inputs['Color'])
            wlinks.new(bg.outputs['Background'], wout.inputs['Surface'])
        else:
            bg = wnodes.new('ShaderNodeBackground')
            sky = wnodes.new('ShaderNodeTexSky')
            sky.sky_type = 'NISHITA'
            sky.sun_elevation = 0.9
            sky.air_density = 1.0
            sky.dust_density = 0.1
            sky.ozone_density = 0.3
            # Strong sky to improve interior illumination when no HDRI is used
            bg.inputs['Strength'].default_value = 3.0
            wlinks.new(sky.outputs['Color'], bg.inputs['Color'])
            wlinks.new(bg.outputs['Background'], wout.inputs['Surface'])
        # Optional: add subtle volumetric atmosphere
        if cinematic and volumetric:
            try:
                vol = wnodes.new('ShaderNodeVolumePrincipled')
                # Lower density to avoid over-darkening interiors
                vol.inputs['Density'].default_value = 0.003
                vol.inputs['Anisotropy'].default_value = 0.2
                wlinks.new(vol.outputs['Volume'], wout.inputs['Volume'])
            except Exception:
                pass
    except Exception:
        pass

    # Lighting: sun + area
    # Sun light
    light_data = bpy.data.lights.new(name="Sun", type='SUN')
    # Stronger key light for interiors
    light_data.energy = 12.0 if cinematic else 8.0
    light_obj = bpy.data.objects.new(name="Sun", object_data=light_data)
    coll_lights.objects.link(light_obj)
    light_obj.location = (10, -10, wall_h * 2.0 + 2.0)
    # Point sun towards the scene center for consistent interior lighting
    try:
        _aim_at(light_obj, (0.0, 0.0, wall_h * 0.5))
    except Exception:
        light_obj.rotation_euler = (math.radians(50), math.radians(0), math.radians(35))
    # Cinematic: soften sun shadows via angle / soft size
    try:
        light_data.angle = math.radians(max(0.1, float(sun_angle)))
    except Exception:
        try:
            light_data.shadow_soft_size = max(0.1, float(sun_angle))
        except Exception:
            pass

    # Area light above
    area_data = bpy.data.lights.new(name="Area", type='AREA')
    # Brighter fill from above; scaled up in cinematic
    area_data.energy = 30000 if cinematic else 12000
    area_data.shape = 'RECTANGLE'
    area_obj = bpy.data.objects.new(name="Area", object_data=area_data)
    coll_lights.objects.link(area_obj)
    area_obj.location = (0, 0, wall_h * 2.5)
    # Set physical size on the light to avoid a huge viewport rectangle and confusion with the floor
    try:
        area_data.size = max(1.0, size_x * 1.5)
        area_data.size_y = max(1.0, size_y * 1.5)
    except Exception:
        pass
    area_obj.scale = (1.0, 1.0, 1.0)
    # Keep the overhead area light visible in viewport so Rendered preview matches final
    try:
        area_obj.hide_viewport = False
    except Exception:
        pass
    # Aim area light at the interior center
    try:
        _aim_at(area_obj, (0.0, 0.0, wall_h * 0.5))
    except Exception:
        area_obj.rotation_euler = (0.0, 0.0, 0.0)

    # Camera: orthographic top-down
    cam_data = bpy.data.cameras.new(name="OrthoCam")
    cam_data.type = 'ORTHO'
    cam_obj = bpy.data.objects.new("OrthoCam", cam_data)
    coll_cameras.objects.link(cam_obj)
    cam_obj.location = (0, 0, max(wall_h * 2.0, 10.0))
    # Look straight down (-Z forward) for a true plan view
    cam_obj.rotation_euler = (0.0, 0.0, 0.0)
    # Ortho scale to fit the enlarged floor footprint with aspect ratio accounted for
    try:
        aspect = max(0.1, scene.render.resolution_x / scene.render.resolution_y)
        required_width = max(sel_sx, sel_sy * aspect)
        cam_data.ortho_scale = required_width * 1.04
    except Exception:
        # Fallback to previous heuristic
        cam_data.ortho_scale = max(size_x, size_y) + pad * 2
    bpy.context.scene.camera = cam_obj

    # Render settings (prefer Cycles + GPU + denoise)
    scene = bpy.context.scene
    engine_set = False
    for eng in ('CYCLES', 'BLENDER_EEVEE_NEXT', 'BLENDER_EEVEE'):
        try:
            scene.render.engine = eng
            engine_set = True
            break
        except Exception:
            continue
    # Color management
    try:
        scene.view_settings.view_transform = 'Filmic'
        scene.view_settings.look = 'High Contrast'
        # Modest exposure lift for cinematic preset to help interior brightness
        scene.view_settings.exposure = 1.0 if cinematic else 0.2
        scene.view_settings.gamma = 1.0
    except Exception:
        pass
    # Cycles quality
    if scene.render.engine == 'CYCLES':
        try:
            prefs = bpy.context.preferences.addons['cycles'].preferences
            # Try to use GPU if available
            for dev_type in ('OPTIX', 'CUDA', 'HIP', 'METAL', 'NONE'):
                try:
                    prefs.compute_device_type = dev_type
                    break
                except Exception:
                    continue
        except Exception:
            pass
        try:
            scene.cycles.device = 'GPU'
        except Exception:
            pass
        # Increase samples for cinematic preset
        scene.cycles.samples = int(samples if cinematic else 384)
        scene.cycles.preview_samples = 64
        try:
            scene.cycles.use_adaptive_sampling = True
        except Exception:
            pass
        # Improve light sampling and reduce fireflies
        try:
            scene.cycles.use_light_tree = True
        except Exception:
            pass
        try:
            scene.cycles.sample_clamp_direct = 1.0
            scene.cycles.sample_clamp_indirect = 0.5
        except Exception:
            pass
        # Further reduce fireflies
        try:
            scene.cycles.caustics_reflective = False
            scene.cycles.caustics_refractive = False
        except Exception:
            pass
        try:
            scene.cycles.filter_glossy = 0.5
        except Exception:
            pass
        # Denoise
        try:
            bpy.context.view_layer.cycles.use_denoising = True
        except Exception:
            try:
                scene.cycles.use_denoising = True
            except Exception:
                pass
        scene.cycles.max_bounces = 12
        scene.cycles.diffuse_bounces = 5
        scene.cycles.glossy_bounces = 4
        scene.cycles.transmission_bounces = 8
        scene.cycles.transparent_max_bounces = 8
    else:
        # Eevee tweaks
        try:
            scene.eevee.taa_samples = 64
            scene.eevee.use_bloom = True
            scene.eevee.use_ssr = True
            scene.eevee.use_gtao = True
            scene.eevee.gtao_distance = 0.5
        except Exception:
            pass
    scene.render.resolution_x = 1920
    scene.render.resolution_y = 1080
    scene.render.film_transparent = False

    # Still: top-down plan view (fills frame)
    try:
        preview_path = out_blend.with_suffix('.png')
        scene.camera = cam_obj
        scene.render.filepath = str(preview_path)
        bpy.ops.render.render(write_still=True)
        print(f"[info] Plan view saved: {preview_path}")
    except Exception as e:
        print(f"[warn] Plan view render failed: {e}")

    # Add an isometric camera and render second preview
    try:
        iso_cam = bpy.data.cameras.new(name="IsoCam")
        iso_cam_obj = bpy.data.objects.new("IsoCam", iso_cam)
        coll_cameras.objects.link(iso_cam_obj)
        # Place at a 3/4 angle
        dist = max(size_x, size_y) * 1.2 + wall_h * 1.5
        iso_cam_obj.location = (dist * 0.6, -dist * 0.6, dist)
        # Aim camera directly at interior center for consistent framing
        try:
            _aim_at(iso_cam_obj, (0.0, 0.0, wall_h * 0.5))
        except Exception:
            iso_cam_obj.rotation_euler = (math.radians(60), 0, math.radians(45))
        # Cinematic: enable depth of field on iso camera
        if cinematic:
            try:
                # Blender 3.x
                iso_cam.dof.use_dof = True
                iso_cam.dof.aperture_fstop = float(dof_fstop)
                iso_cam.dof.focus_distance = max(1.0, float(dist * 0.8))
            except Exception:
                try:
                    # Blender 4.x alternative properties
                    iso_cam.dof.use_dof = True
                    iso_cam.dof.aperture_fstop = float(dof_fstop)
                except Exception:
                    pass
        bpy.context.scene.camera = iso_cam_obj
        scene.render.filepath = str(out_blend.with_name(out_blend.stem + "_iso.png"))
        bpy.ops.render.render(write_still=True)
        print(f"[info] Iso view saved: {scene.render.filepath}")
        # Restore ortho cam as active
        bpy.context.scene.camera = cam_obj
    except Exception as e:
        print(f"[warn] Iso render failed: {e}")

    # Extra stills: orbit views around the plan and top-down zooms
    try:
        print("\n[stills] Rendering extra views (orbit + plan zooms)...")
        # Orbit 4 angles
        orbit_radius = max(size_x, size_y) * 1.2 + wall_h * 1.5
        elev_deg = 55.0
        for idx, deg in enumerate((0, 90, 180, 270)):
            ang = math.radians(float(deg))
            elev = math.radians(elev_deg)
            x = math.cos(ang) * orbit_radius * math.cos(elev)
            y = math.sin(ang) * orbit_radius * math.cos(elev)
            z = math.sin(elev) * orbit_radius
            ocam = bpy.data.cameras.new(name=f"OrbitCam_{deg:03d}")
            oobj = bpy.data.objects.new(f"OrbitCam_{deg:03d}", ocam)
            coll_cameras.objects.link(oobj)
            oobj.location = (x, y, z)
            try:
                _aim_at(oobj, (0.0, 0.0, wall_h * 0.5))
            except Exception:
                oobj.rotation_euler = (math.radians(60), 0, 0)
            scene.camera = oobj
            scene.render.filepath = str(out_blend.with_name(f"view_orbit_{deg:03d}.png"))
            bpy.ops.render.render(write_still=True)
            print(f"[info] Orbit view {deg:03d} saved: {scene.render.filepath}")

        # Plan zooms using ortho camera
        scene.camera = cam_obj
        base_scale = float(cam_data.ortho_scale)
        for zf, tag in ((0.7, 'medium'), (0.45, 'close')):
            try:
                cam_data.ortho_scale = base_scale * zf
                scene.render.filepath = str(out_blend.with_name(f"view_plan_{tag}.png"))
                bpy.ops.render.render(write_still=True)
                print(f"[info] Plan {tag} saved: {scene.render.filepath}")
            except Exception as _e:
                print(f"[warn] Plan {tag} render failed: {_e}")
        cam_data.ortho_scale = base_scale
    except Exception as e:
        print(f"[warn] Extra stills failed: {e}")

    # Optional walkthrough animation (disabled by default)
    if walkthrough:
        try:
            print("\n[walkthrough] Setting up 3s 1080p walkthrough animation...")
            # Parameters
            walk_fps = 24
            walk_dur = 3.0
            f_start = 1
            f_end = f_start + int(walk_fps * walk_dur) - 1
            eye_h = max(1.6, wall_h * 0.55)
            # Compute start/end points across the plan
            sx = max(4.0, sel_sx * 0.35)
            sy = max(4.0, sel_sy * 0.35)
            start_pos = Vector((-sx, -sy, eye_h))
            end_pos   = Vector(( sx,  sy, eye_h))

            # Create target to look at near the center
            walk_target = bpy.data.objects.new("WalkTarget", None)
            coll_cameras.objects.link(walk_target)
            walk_target.location = (0.0, 0.0, max(1.2, eye_h * 0.9))

            # Create walkthrough camera
            walk_cam = bpy.data.cameras.new(name="WalkCam")
            walk_cam_obj = bpy.data.objects.new("WalkCam", walk_cam)
            coll_cameras.objects.link(walk_cam_obj)
            walk_cam_obj.location = start_pos
            # Track-to constraint so the camera looks at the interior while moving
            try:
                cns = walk_cam_obj.constraints.new(type='TRACK_TO')
                cns.target = walk_target
                cns.track_axis = 'TRACK_NEGATIVE_Z'
                cns.up_axis = 'UP_Y'
            except Exception:
                pass

            # Animate position
            walk_cam_obj.keyframe_insert(data_path="location", frame=f_start)
            walk_cam_obj.location = end_pos
            walk_cam_obj.keyframe_insert(data_path="location", frame=f_end)

            # Activate the walkthrough camera
            bpy.context.scene.camera = walk_cam_obj

            # Render settings for animation
            scene.frame_start = f_start
            scene.frame_end = f_end
            scene.render.resolution_x = 1920
            scene.render.resolution_y = 1080
            scene.render.fps = walk_fps
            scene.render.fps_base = 1.0

            # Render PNG frames with ETA logging
            frames_dir = out_blend.parent / "walkthrough_frames"
            frames_dir.mkdir(parents=True, exist_ok=True)
            prev_format = scene.render.image_settings.file_format
            prev_filepath = scene.render.filepath
            scene.render.image_settings.file_format = 'PNG'
            scene.render.filepath = str(frames_dir / "walk_")

            total = f_end - f_start + 1
            t0 = time.time()
            for i, f in enumerate(range(f_start, f_end + 1), start=1):
                scene.frame_set(f)
                bpy.ops.render.render(write_still=True)
                elapsed = time.time() - t0
                fps_est = (i / elapsed) if elapsed > 0.0 else 0.0
                remain = ((total - i) / fps_est) if fps_est > 0.0 else 0.0
                mm = int(remain // 60)
                ss = int(remain % 60)
                print(f"[walkthrough] Frame {i}/{total} saved. Elapsed {elapsed:5.1f}s | ETA {mm:02d}:{ss:02d} remaining")

            # Restore still settings
            scene.render.image_settings.file_format = prev_format
            scene.render.filepath = prev_filepath

            # Encode frames to MP4 (no re-render) using the VSE
            print("[walkthrough] Encoding frames to MP4...")
            if not scene.sequence_editor:
                scene.sequence_editor_create()
            else:
                # Clear any existing strips
                try:
                    for s in list(scene.sequence_editor.sequences_all):
                        scene.sequence_editor.sequences.remove(s)
                except Exception:
                    pass

            files = []
            import os as _os
            for name in sorted([n for n in _os.listdir(frames_dir) if n.lower().endswith('.png')]):
                files.append({'name': name})
            scene.sequence_editor.sequences.new_image(
                name="WalkFrames",
                directory=str(frames_dir) + _os.sep,
                files=files,
                channel=1,
                frame_start=f_start,
            )
            scene.frame_start = f_start
            scene.frame_end = f_end
            scene.render.image_settings.file_format = 'FFMPEG'
            scene.render.ffmpeg.format = 'MPEG4'
            scene.render.ffmpeg.codec = 'H264'
            scene.render.ffmpeg.constant_rate_factor = 'LOWEST'
            scene.render.ffmpeg.ffmpeg_preset = 'GOOD'
            scene.render.ffmpeg.gopsize = 12
            scene.render.filepath = str(out_blend.with_name("walkthrough.mp4"))
            bpy.ops.render.render(animation=True)
            print(f"[walkthrough] Video saved: {scene.render.filepath}")

            # Restore ortho camera as active for further tasks
            bpy.context.scene.camera = cam_obj
        except Exception as e:
            print(f"[walkthrough] Walkthrough failed: {e}")
    else:
        print("[walkthrough] Skipped (disabled)")

    # Cinematic polish: bevel wall edges for highlights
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

    # Final cleanup and save
    print("\n[6/6] Finalizing scene...")
    # Write structured debug JSON next to the blend
    try:
        debug_json_path = out_blend.with_name(f"{out_blend.stem}_debug.json")
        with open(debug_json_path, 'w', encoding='utf-8') as _f:
            json.dump(debug_data, _f, indent=2)
        print(f"[info] Debug JSON written: {debug_json_path}")
    except Exception as e:
        print(f"[warn] Failed to write debug JSON: {e}")
    # Log counts of visuals actually linked to collections for visibility verification
    try:
        print(f"[info] Doors in collection: {len(coll_doors.objects)} -> {[obj.name for obj in coll_doors.objects]}")
        print(f"[info] Windows in collection: {len(coll_windows.objects)} -> {[obj.name for obj in coll_windows.objects]}")
    except Exception:
        pass
    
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
    
    # Save the final scene
    try:
        # Ensure the output directory exists
        out_blend.parent.mkdir(parents=True, exist_ok=True)
        
        # Save the main file
        bpy.ops.wm.save_as_mainfile(filepath=str(out_blend))
        
        # Save a debug version with all objects visible (optional)
        if 'SAVE_DEBUG_BLEND' in globals() and globals().get('SAVE_DEBUG_BLEND'):
            debug_path = out_blend.with_name(f"{out_blend.stem}_debug{out_blend.suffix}")
            bpy.ops.wm.save_as_mainfile(filepath=str(debug_path))
        else:
            debug_path = out_blend
        
        elapsed = time.time() - start_time
        print(f"\n=== Build Complete ===")
        print(f"Scene saved to: {out_blend}")
        print(f"Debug version: {debug_path}")
        print(f"Total time: {elapsed:.2f} seconds")
        
    except Exception as e:
        print(f"[error] Failed to save scene: {e}")

def main(argv=None):
    """Main function that can be called from both Blender and Python."""
    # Parse command line arguments
    parser = argparse.ArgumentParser(description="Build a 3D Blender scene from a combined floor SVG (walls/doors/windows)")
    
    # Get default paths relative to the script location
    script_dir = Path(__file__).resolve().parent
    project_root = script_dir.parent
    
    # Set up argument defaults
    default_svg = project_root / "combined_snapped.svg"
    default_out = project_root / "floorplan.blend"
    
    # Add arguments
    parser.add_argument("--svg", 
                       default=str(default_svg), 
                       help=f"Path to combined_snapped.svg (default: {default_svg})")
    parser.add_argument("--out", 
                       default=str(default_out), 
                       help=f"Path to output .blend file (default: {default_out})")
    parser.add_argument("--wall_h", 
                       type=float, 
                       default=3.0, 
                       help="Wall height in meters (default: 3.0)")
    parser.add_argument("--px_to_m", 
                       type=float, 
                       default=0.01, 
                       help="Meters per SVG pixel (default: 0.01)")
    parser.add_argument("--door_depth", 
                       type=float, 
                       default=0.02, 
                       help="Extra depth for door cutting solids (default: 0.02)")
    parser.add_argument("--window_depth", 
                       type=float, 
                       default=0.02, 
                       help="Extra depth for window cutting solids (default: 0.02)")
    parser.add_argument("--door_height",
                       type=float,
                       default=2.1,
                       help="Door opening height in meters (default: 2.1)")
    parser.add_argument("--window_sill",
                       type=float,
                       default=1.0,
                       help="Window sill height from floor in meters (default: 1.0)")
    parser.add_argument("--window_head",
                       type=float,
                       default=2.1,
                       help="Window head height from floor in meters (default: 2.1)")
    # Cinematic / render options
    parser.add_argument("--cinematic", type=int, default=0, help="Enable cinematic preset (1=yes)")
    parser.add_argument("--hdri", type=str, default="", help="Path to HDRI .hdr/.exr for environment lighting")
    parser.add_argument("--sun_angle", type=float, default=0.8, help="Sun angular size in degrees (soft shadows)")
    parser.add_argument("--dof_fstop", type=float, default=4.0, help="F-Stop for isometric camera depth of field")
    parser.add_argument("--volumetric", type=int, default=0, help="Enable subtle world volume (1=yes)")
    parser.add_argument("--samples", type=int, default=1024, help="Cycles samples when cinematic preset is on")
    # Materials
    parser.add_argument("--materials_dir", type=str, default="", help="Root folder containing PBR materials subfolders (e.g., floor/, wall/, door/, windowframe/)")
    parser.add_argument("--mat_style", type=str, default="modern", help="Fallback style when PBR textures are not provided: modern|warm|scandi|dark")
    parser.add_argument("--walkthrough", type=int, default=0, help="Also render a short 3s walkthrough video (1=yes). Default 0 (stills only)")
    
    # Handle different ways the script might be called
    if "--" in sys.argv:
        # Called from Blender with --python script.py -- args...
        idx = sys.argv.index("--")
        args = parser.parse_args(sys.argv[idx+1:])
    else:
        # Called directly with python script.py args...
        args = parser.parse_args(argv)
    
    # Convert paths to Path objects
    svg_path = Path(args.svg).resolve()
    out_blend = Path(args.out).resolve()
    
    # Create output directory if it doesn't exist
    out_blend.parent.mkdir(parents=True, exist_ok=True)
    
    # Check if input file exists
    if not svg_path.exists():
        print(f"[error] Input SVG file not found: {svg_path}")
        return 1
    
    # Build the scene
    try:
        build_scene(
            svg_path=svg_path,
            out_blend=out_blend,
            wall_h=args.wall_h,
            px_to_m=args.px_to_m,
            door_depth=args.door_depth,
            window_depth=args.window_depth,
            door_height=args.door_height,
            window_sill=args.window_sill,
            window_head=args.window_head,
            cinematic=bool(args.cinematic),
            hdri=args.hdri,
            sun_angle=args.sun_angle,
            dof_fstop=args.dof_fstop,
            volumetric=bool(args.volumetric),
            samples=args.samples,
            materials_dir=args.materials_dir,
            mat_style=args.mat_style,
            walkthrough=bool(args.walkthrough),
        )
        return 0
    except Exception as e:
        print(f"[error] Failed to build scene: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    # When run directly with Python, launch Blender with this script
    if not BLENDER_AVAILABLE:
        run_outside_blender()
    else:
        # Running inside Blender
        sys.exit(main() or 0)



