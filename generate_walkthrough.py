"""
Generate a fast walkthrough video from an existing .blend file.

Usage:
    blender scene.blend --background --python generate_walkthrough.py
"""

import sys
import bpy
import time
from pathlib import Path
from mathutils import Vector


def generate_walkthrough():
    """Generate a fast walkthrough video from the current scene."""
    print("\n[walkthrough] Starting fast walkthrough generation...")
    
    scene = bpy.context.scene
    
    # Get output path from blend file
    blend_path = Path(bpy.data.filepath)
    if not blend_path.exists():
        print("[error] Blend file not saved, cannot determine output path")
        return False
    
    output_dir = blend_path.parent
    
    # Get or create Cameras collection
    coll_cameras = bpy.data.collections.get("Cameras")
    if not coll_cameras:
        coll_cameras = bpy.data.collections.new("Cameras")
        scene.collection.children.link(coll_cameras)
    
    # Parameters for better quality rendering
    walk_fps = 24  # Standard FPS for smooth video
    walk_dur = 10.0  # 10 seconds for better showcase
    f_start = 1
    f_end = f_start + int(walk_fps * walk_dur) - 1
    
    print(f"[walkthrough] Video settings: {walk_dur}s at {walk_fps} FPS = {f_end - f_start + 1} frames")
    
    # Find existing walls to determine scene size
    walls_coll = bpy.data.collections.get("Walls")
    if not walls_coll or len(walls_coll.objects) == 0:
        print("[error] No Walls collection found or no walls in scene")
        return False
    
    wall_objs = list(walls_coll.objects)
    print(f"[walkthrough] Found {len(wall_objs)} walls in scene")
    
    # Calculate scene bounds
    min_x = min_y = float('inf')
    max_x = max_y = float('-inf')
    wall_h = 3.0  # Default wall height
    
    for obj in wall_objs:
        if hasattr(obj, 'location') and hasattr(obj, 'dimensions'):
            # Use object bounds
            min_x = min(min_x, obj.location.x - obj.dimensions.x/2)
            max_x = max(max_x, obj.location.x + obj.dimensions.x/2)
            min_y = min(min_y, obj.location.y - obj.dimensions.y/2)
            max_y = max(max_y, obj.location.y + obj.dimensions.y/2)
            
            # Try to get wall height
            if obj.dimensions.z > 0:
                wall_h = max(wall_h, obj.dimensions.z)
    
    # Fallback if no valid bounds
    if min_x == float('inf') or max_x == float('-inf'):
        print("[warning] Could not determine scene bounds, using defaults")
        min_x, min_y, max_x, max_y = -5, -5, 5, 5
    
    print(f"[walkthrough] Scene bounds: X({min_x:.2f} to {max_x:.2f}), Y({min_y:.2f} to {max_y:.2f}), wall_h={wall_h:.2f}m")
    
    # Calculate scene dimensions
    scene_width = max_x - min_x
    scene_depth = max_y - min_y
    scene_diag = (scene_width**2 + scene_depth**2)**0.5
    
    # Camera height - higher for better overview
    eye_h = max(wall_h * 1.5, 4.0)  # Higher camera for better view
    
    # Compute camera path - orbit around the scene at a distance
    # Start at one corner, elevated and pulled back
    orbit_distance = scene_diag * 0.75  # Distance from center (more zoomed out)
    start_angle = -45  # degrees
    end_angle = 315  # degrees (almost full orbit)
    
    import math
    center_x = (min_x + max_x) / 2
    center_y = (min_y + max_y) / 2
    
    # Start position
    start_rad = math.radians(start_angle)
    start_pos = Vector((
        center_x + orbit_distance * math.cos(start_rad),
        center_y + orbit_distance * math.sin(start_rad),
        eye_h
    ))
    
    # End position
    end_rad = math.radians(end_angle)
    end_pos = Vector((
        center_x + orbit_distance * math.cos(end_rad),
        center_y + orbit_distance * math.sin(end_rad),
        eye_h
    ))
    
    print(f"[walkthrough] Camera path: {start_pos} -> {end_pos}")
    
    # Create or get target object for camera to look at
    walk_target = bpy.data.objects.get("WalkTarget")
    if walk_target:
        bpy.data.objects.remove(walk_target, do_unlink=True)
    
    walk_target = bpy.data.objects.new("WalkTarget", None)
    coll_cameras.objects.link(walk_target)
    # Target center of the house at mid-height
    walk_target.location = (center_x, center_y, wall_h * 0.5)
    
    # Create or get walkthrough camera
    walk_cam_obj = bpy.data.objects.get("WalkCam")
    if walk_cam_obj:
        # Remove existing camera
        bpy.data.objects.remove(walk_cam_obj, do_unlink=True)
    
    walk_cam_data = bpy.data.cameras.new(name="WalkCam")
    walk_cam_obj = bpy.data.objects.new("WalkCam", walk_cam_data)
    coll_cameras.objects.link(walk_cam_obj)
    
    # Set camera properties for faster rendering
    walk_cam_data.type = 'PERSP'
    walk_cam_data.lens = 35.0
    
    # Position camera at start
    walk_cam_obj.location = start_pos
    
    # Track-to constraint so camera looks at the interior while moving
    cns = walk_cam_obj.constraints.new(type='TRACK_TO')
    cns.target = walk_target
    cns.track_axis = 'TRACK_NEGATIVE_Z'
    cns.up_axis = 'UP_Y'
    
    # Clear existing animation data
    if walk_cam_obj.animation_data:
        walk_cam_obj.animation_data_clear()
    
    # Create smooth orbital animation with multiple keyframes
    import math
    num_keyframes = 8  # More keyframes for smoother motion
    for i in range(num_keyframes + 1):
        frame = f_start + int((f_end - f_start) * i / num_keyframes)
        
        # Interpolate angle
        angle_progress = i / num_keyframes
        current_angle = start_angle + (end_angle - start_angle) * angle_progress
        current_rad = math.radians(current_angle)
        
        # Height variation with dramatic rise to top at the end
        if angle_progress < 0.7:
            # Normal wave motion for first 70%
            height_variation = math.sin(angle_progress * math.pi) * (wall_h * 0.3)
            current_height = eye_h + height_variation
        else:
            # Dramatic rise to top view in last 30%
            end_progress = (angle_progress - 0.7) / 0.3
            # Smooth acceleration to top
            rise_factor = end_progress ** 1.5
            top_height = scene_diag * 1.2  # Very high for top-down view
            current_height = eye_h + (top_height - eye_h) * rise_factor
        
        # Add radial variation - move in and out as camera orbits
        # Reduce variation in last portion as we go up
        if angle_progress < 0.7:
            radial_variation = math.cos(angle_progress * 4 * math.pi) * 0.25  # +/- 25% variation
        else:
            # Zoom out as we rise to top
            radial_variation = 0.15 + (angle_progress - 0.7) * 0.5  # Gradually zoom out
        current_distance = orbit_distance * (1.0 + radial_variation)
        
        # Calculate position with varying distance
        pos = Vector((
            center_x + current_distance * math.cos(current_rad),
            center_y + current_distance * math.sin(current_rad),
            current_height
        ))
        
        walk_cam_obj.location = pos
        walk_cam_obj.keyframe_insert(data_path="location", frame=frame)
        
        if i == 0 or i == num_keyframes:
            print(f"[walkthrough] Keyframe {i}: angle={current_angle:.1f}°, distance={current_distance:.2f}m, height={current_height:.2f}m")
    
    # Set interpolation to smooth
    if walk_cam_obj.animation_data and walk_cam_obj.animation_data.action:
        for fcurve in walk_cam_obj.animation_data.action.fcurves:
            for keyframe in fcurve.keyframe_points:
                keyframe.interpolation = 'BEZIER'
                keyframe.handle_left_type = 'AUTO_CLAMPED'
                keyframe.handle_right_type = 'AUTO_CLAMPED'
    
    print(f"[walkthrough] Camera animation set: frames {f_start} to {f_end}")
    
    # Activate the walkthrough camera
    scene.camera = walk_cam_obj
    
    # Reduce lighting intensity to avoid overexposure
    try:
        # Reduce all light sources
        for obj in scene.objects:
            if obj.type == 'LIGHT':
                if hasattr(obj.data, 'energy'):
                    obj.data.energy *= 0.4  # Reduce to 40% of original
                    print(f"[walkthrough] Reduced light {obj.name} energy to {obj.data.energy}")
        
        # Adjust world lighting
        if scene.world and scene.world.node_tree:
            for node in scene.world.node_tree.nodes:
                if node.type == 'BACKGROUND':
                    # Reduce background strength
                    try:
                        node.inputs['Strength'].default_value *= 0.5
                        print(f"[walkthrough] Reduced world background strength")
                    except:
                        pass
    except Exception as e:
        print(f"[walkthrough] Could not adjust lighting: {e}")
    
    # Render settings for better quality
    scene.frame_start = f_start
    scene.frame_end = f_end
    scene.render.resolution_x = 1920  # Full HD resolution
    scene.render.resolution_y = 1080
    scene.render.fps = walk_fps
    scene.render.fps_base = 1.0
    
    # Fast render settings - Use Eevee for speed
    # Try different engine names for different Blender versions
    eevee_engines = ['BLENDER_EEVEE_NEXT', 'BLENDER_EEVEE', 'CYCLES']
    for engine in eevee_engines:
        try:
            scene.render.engine = engine
            print(f"[walkthrough] Using render engine: {engine}")
            break
        except TypeError:
            continue
    
    # Better quality settings (works for both EEVEE and EEVEE_NEXT)
    if scene.render.engine in ['BLENDER_EEVEE', 'BLENDER_EEVEE_NEXT']:
        try:
            scene.eevee.taa_samples = 64  # Better quality samples
            scene.eevee.use_bloom = True  # Enable bloom for better visuals
            scene.eevee.use_ssr = True  # Enable screen space reflections
            scene.eevee.use_gtao = True  # Enable ambient occlusion
            scene.eevee.gtao_distance = 0.5
            print("[walkthrough] Eevee settings applied: 64 samples, effects enabled")
        except AttributeError:
            print("[warning] Could not set Eevee settings, using defaults")
    elif scene.render.engine == 'CYCLES':
        # Fallback to Cycles with reasonable samples
        print("[walkthrough] Using Cycles with medium quality")
        scene.cycles.samples = 128
        scene.cycles.preview_samples = 32
        try:
            scene.cycles.use_denoising = True
        except:
            pass
    
    print(f"[walkthrough] Render engine: {scene.render.engine}")
    print(f"[walkthrough] Resolution: {scene.render.resolution_x}x{scene.render.resolution_y}")
    
    # Adjust color management to reduce brightness
    try:
        scene.view_settings.exposure = -0.5  # Reduce exposure
        scene.view_settings.gamma = 1.0
        print("[walkthrough] Reduced scene exposure for better color balance")
    except Exception as e:
        print(f"[walkthrough] Could not adjust color management: {e}")
    
    # Render to MP4 with better quality encoding
    scene.render.image_settings.file_format = 'FFMPEG'
    scene.render.ffmpeg.format = 'MPEG4'
    scene.render.ffmpeg.codec = 'H264'
    scene.render.ffmpeg.constant_rate_factor = 'MEDIUM'  # Better quality
    scene.render.ffmpeg.ffmpeg_preset = 'GOOD'  # Better quality preset
    scene.render.ffmpeg.gopsize = 18  # GOP size for smooth playback
    
    output_path = output_dir / "walkthrough_fast.mp4"
    scene.render.filepath = str(output_path)
    
    print(f"[walkthrough] Output path: {output_path}")
    print(f"[walkthrough] Starting render...")
    
    # Render animation
    start_time = time.time()
    bpy.ops.render.render(animation=True)
    elapsed = time.time() - start_time
    
    print(f"[walkthrough] Rendering complete in {elapsed:.1f} seconds")
    
    if output_path.exists():
        print(f"[walkthrough] ✅ Video saved successfully: {output_path}")
        print(f"[walkthrough] File size: {output_path.stat().st_size / (1024*1024):.2f} MB")
        return True
    else:
        print(f"[walkthrough] ❌ Video file not found at: {output_path}")
        return False


if __name__ == "__main__":
    try:
        success = generate_walkthrough()
        sys.exit(0 if success else 1)
    except Exception as e:
        print(f"[walkthrough] ❌ Failed: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
