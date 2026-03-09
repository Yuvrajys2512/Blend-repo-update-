from __future__ import annotations


def setup_cameras_and_render_stills(
    *,
    bpy,
    math,
    out_blend,
    wall_h: float,
    sel_sx: float,
    sel_sy: float,
    size_x: float,
    size_y: float,
    pad: float,
    window_sill: float,
    cinematic: bool,
    dof_fstop: float,
    samples: int,
    coll_cameras,
    aim_at,
    configure_render_settings,
    render_standard_walkthrough,
    walkthrough: bool,
    disable_rendering: bool,
):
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
        aspect = max(
            0.1,
            bpy.context.scene.render.resolution_x / bpy.context.scene.render.resolution_y,
        )
        required_width = max(sel_sx, sel_sy * aspect)
        cam_data.ortho_scale = required_width * 1.04
    except Exception:
        cam_data.ortho_scale = max(size_x, size_y) + float(pad or 0.0) * 2
    bpy.context.scene.camera = cam_obj

    # Render settings (prefer Cycles + GPU + denoise)
    scene = bpy.context.scene
    configure_render_settings(
        bpy=bpy,
        scene=scene,
        cinematic=cinematic,
        samples=samples,
    )

    # Still: top-down plan view (fills frame)
    print(f"[debug] DISABLE_RENDERING = {disable_rendering}, cinematic = {cinematic}")
    if not disable_rendering:
        try:
            preview_path = out_blend.with_suffix('.png')
            scene.camera = cam_obj
            scene.render.filepath = str(preview_path)
            print(f"[info] Rendering Plan view to: {preview_path}")
            bpy.ops.render.render(write_still=True)
            print(f"[info] Plan view saved: {preview_path}")
        except Exception as e:
            print(f"[warn] Plan view render failed: {e}")
    else:
        print("[info] Plan view rendering DISABLED")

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
            aim_at(iso_cam_obj, (0.0, 0.0, max(window_sill + 1.0, wall_h * 0.6)))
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
        if not disable_rendering:
            scene.render.filepath = str(out_blend.with_name(out_blend.stem + "_iso.png"))
            bpy.ops.render.render(write_still=True)
            print(f"[info] Iso view saved: {scene.render.filepath}")
        else:
            print("[info] Iso view rendering DISABLED")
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
        orbit_degs = (0, 90, 180, 270)
        orbit_objs = []
        for deg in orbit_degs:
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
                aim_at(oobj, (0.0, 0.0, wall_h * 0.5))
            except Exception:
                oobj.rotation_euler = (math.radians(60), 0, 0)
            orbit_objs.append((oobj, deg))

        if not disable_rendering:
            for oobj, deg in orbit_objs:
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
        else:
            print("[stills] Extra stills rendering DISABLED")
    except Exception as e:
        print(f"[warn] Extra stills failed: {e}")

    # Optional walkthrough animation (disabled by default)
    if walkthrough and not disable_rendering:
        render_standard_walkthrough(
            out_blend=out_blend,
            sel_sx=float(sel_sx),
            sel_sy=float(sel_sy),
            wall_h=float(wall_h),
            cam_obj=cam_obj,
            cam_data=cam_data,
            coll_cameras=coll_cameras,
        )
    elif walkthrough and disable_rendering:
        print("[walkthrough] Walkthrough DISABLED by rendering flag")
    else:
        print("[walkthrough] Skipped (disabled)")

    return cam_obj, cam_data
