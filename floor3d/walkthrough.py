from __future__ import annotations


def render_standard_walkthrough(
    *,
    out_blend,
    sel_sx: float,
    sel_sy: float,
    wall_h: float,
    cam_obj,
    cam_data,
    coll_cameras,
):
    try:
        import bpy
        import math
        import time
        import os as _os
        from pathlib import Path
        from mathutils import Vector

        out_blend = Path(out_blend)
        scene = bpy.context.scene

        print("\n[walkthrough] Setting up 3s 1080p walkthrough animation...")
        walk_fps = 24
        walk_dur = 3.0
        f_start = 1
        f_end = f_start + int(walk_fps * walk_dur) - 1
        eye_h = max(1.6, wall_h * 0.55)

        sx = max(4.0, sel_sx * 0.35)
        sy = max(4.0, sel_sy * 0.35)
        start_pos = Vector((-sx, -sy, eye_h))
        end_pos = Vector((sx, sy, eye_h))

        walk_target = bpy.data.objects.new("WalkTarget", None)
        coll_cameras.objects.link(walk_target)
        walk_target.location = (0.0, 0.0, max(1.2, eye_h * 0.9))

        walk_cam = bpy.data.cameras.new(name="WalkCam")
        walk_cam_obj = bpy.data.objects.new("WalkCam", walk_cam)
        coll_cameras.objects.link(walk_cam_obj)
        walk_cam_obj.location = start_pos

        try:
            cns = walk_cam_obj.constraints.new(type='TRACK_TO')
            cns.target = walk_target
            cns.track_axis = 'TRACK_NEGATIVE_Z'
            cns.up_axis = 'UP_Y'
        except Exception:
            pass

        walk_cam_obj.keyframe_insert(data_path="location", frame=f_start)
        walk_cam_obj.location = end_pos
        walk_cam_obj.keyframe_insert(data_path="location", frame=f_end)

        bpy.context.scene.camera = walk_cam_obj

        scene.frame_start = f_start
        scene.frame_end = f_end
        scene.render.resolution_x = 1920
        scene.render.resolution_y = 1080
        scene.render.fps = walk_fps
        scene.render.fps_base = 1.0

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
            print(
                f"[walkthrough] Frame {i}/{total} saved. Elapsed {elapsed:5.1f}s | ETA {mm:02d}:{ss:02d} remaining"
            )

        scene.render.image_settings.file_format = prev_format
        scene.render.filepath = prev_filepath

        print("[walkthrough] Encoding frames to MP4...")
        if not scene.sequence_editor:
            scene.sequence_editor_create()
        else:
            try:
                for s in list(scene.sequence_editor.sequences_all):
                    scene.sequence_editor.sequences.remove(s)
            except Exception:
                pass

        files = []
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

        bpy.context.scene.camera = cam_obj
        return True

    except Exception as e:
        print(f"[walkthrough] Walkthrough failed: {e}")
        return False


def generate_fast_walkthrough(out_blend):
    """Generate a fast, low-quality walkthrough video for quick previews."""
    try:
        import bpy
        from pathlib import Path
        from mathutils import Vector

        out_blend = Path(out_blend)
        scene = bpy.context.scene
        coll_cameras = bpy.data.collections.get("Cameras")
        if not coll_cameras:
            coll_cameras = bpy.data.collections.new("Cameras")
            scene.collection.children.link(coll_cameras)

        walk_fps = 12
        walk_dur = 5.0
        f_start = 1
        f_end = f_start + int(walk_fps * walk_dur) - 1

        walls_coll = bpy.data.collections.get("Walls")
        if not walls_coll:
            print("[error] No Walls collection found")
            return False

        wall_objs = list(walls_coll.objects)
        if not wall_objs:
            print("[error] No walls found in Walls collection")
            return False

        min_x = min_y = float('inf')
        max_x = max_y = float('-inf')
        wall_h = 3.0

        for obj in wall_objs:
            if hasattr(obj, 'location') and hasattr(obj, 'dimensions'):
                min_x = min(min_x, obj.location.x - obj.dimensions.x / 2)
                max_x = max(max_x, obj.location.x + obj.dimensions.x / 2)
                min_y = min(min_y, obj.location.y - obj.dimensions.y / 2)
                max_y = max(max_y, obj.location.y + obj.dimensions.y / 2)

                if 'wall_height' in obj:
                    wall_h = obj['wall_height']
                elif 'wall_h' in scene:
                    wall_h = scene['wall_h']

        if (
            min_x == float('inf')
            or max_x == float('-inf')
            or min_y == float('inf')
            or max_y == float('-inf')
        ):
            min_x, min_y, max_x, max_y = -5, -5, 5, 5

        eye_h = max(1.6, wall_h * 0.55)

        start_pos = Vector((min_x, min_y, eye_h))
        end_pos = Vector((max_x, max_y, eye_h))

        walk_target = bpy.data.objects.get("WalkTarget")
        if not walk_target:
            walk_target = bpy.data.objects.new("WalkTarget", None)
            coll_cameras.objects.link(walk_target)
        walk_target.location = (
            (min_x + max_x) / 2,
            (min_y + max_y) / 2,
            max(1.2, eye_h * 0.9),
        )

        walk_cam_obj = bpy.data.objects.get("WalkCam")
        if not walk_cam_obj:
            walk_cam = bpy.data.cameras.new(name="WalkCam")
            walk_cam_obj = bpy.data.objects.new("WalkCam", walk_cam)
            coll_cameras.objects.link(walk_cam_obj)

        walk_cam = walk_cam_obj.data
        walk_cam.type = 'PERSP'
        walk_cam.lens = 35.0

        walk_cam_obj.location = start_pos

        cns = walk_cam_obj.constraints.get("Track To")
        if not cns:
            cns = walk_cam_obj.constraints.new(type='TRACK_TO')
        cns.target = walk_target
        cns.track_axis = 'TRACK_NEGATIVE_Z'
        cns.up_axis = 'UP_Y'

        walk_cam_obj.keyframe_insert(data_path="location", frame=f_start)
        walk_cam_obj.location = end_pos
        walk_cam_obj.keyframe_insert(data_path="location", frame=f_end)

        bpy.context.scene.camera = walk_cam_obj

        scene.frame_start = f_start
        scene.frame_end = f_end
        scene.render.resolution_x = 1280
        scene.render.resolution_y = 720
        scene.render.fps = walk_fps
        scene.render.fps_base = 1.0

        scene.render.engine = 'CYCLES'

        try:
            scene.cycles.device = 'GPU'
            scene.render.tile_x = 256
            scene.render.tile_y = 256
            scene.render.use_persistent_data = True
            scene.cycles.samples = 64
            scene.cycles.preview_samples = 32
            scene.cycles.use_adaptive_sampling = False
            try:
                bpy.context.view_layer.cycles.use_denoising = True
                bpy.context.view_layer.cycles.denoising_store_passes = False
            except Exception:
                pass
            print(
                "[info] Walkthrough: GPU-continuous Cycles rendering (64 samples, 256x256 tiles)"
            )
        except Exception as e:
            print(f"[warn] Could not configure GPU for walkthrough: {e}")

        scene.render.image_settings.file_format = 'FFMPEG'
        scene.render.ffmpeg.format = 'MPEG4'
        scene.render.ffmpeg.codec = 'H264'
        scene.render.ffmpeg.constant_rate_factor = 'HIGH'
        scene.render.ffmpeg.ffmpeg_preset = 'REALTIME'
        scene.render.filepath = str(out_blend.with_name("walkthrough_fast.mp4"))

        bpy.ops.render.render(animation=True)
        print(f"[walkthrough] Fast video saved: {scene.render.filepath}")

        return True

    except Exception as e:
        print(f"[walkthrough] Fast walkthrough failed: {e}")
        import traceback

        traceback.print_exc()
        return False
