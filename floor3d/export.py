from __future__ import annotations


def save_scene_and_optional_export(
    *,
    out_blend,
    cam_obj,
    walkthrough: bool,
    generate_fast_walkthrough,
    glb_out=None,
    save_debug_blend: bool = False,
):
    import bpy
    from pathlib import Path

    out_blend.parent.mkdir(parents=True, exist_ok=True)

    try:
        bpy.ops.file.pack_all()
        print("[info] Packed external files into .blend")
    except Exception as _pack_err:
        print(f"[warn] Could not pack external files: {_pack_err}")

    bpy.ops.wm.save_as_mainfile(filepath=str(out_blend))

    if walkthrough:
        print("[walkthrough] Generating fast walkthrough video...")
        generate_fast_walkthrough(out_blend)

    bpy.context.scene.camera = cam_obj

    if save_debug_blend:
        debug_path = out_blend.with_name(f"{out_blend.stem}_debug{out_blend.suffix}")
        bpy.ops.wm.save_as_mainfile(filepath=str(debug_path))
    else:
        debug_path = out_blend

    if glb_out:
        try:
            glb_out = Path(glb_out).resolve()
            glb_out.parent.mkdir(parents=True, exist_ok=True)
            print(f"[info] Exporting glTF to {glb_out}")

            # Ensure glTF addon is enabled (some installs have it disabled)
            try:
                prefs = bpy.context.preferences
                if 'io_scene_gltf2' not in prefs.addons:
                    try:
                        bpy.ops.wm.addon_enable(module='io_scene_gltf2')
                        print("[info] Enabled io_scene_gltf2 addon for glTF export")
                    except Exception as _e:
                        print(f"[warn] Could not enable io_scene_gltf2 addon: {_e}")
            except Exception as _e:
                print(f"[warn] glTF addon check failed: {_e}")

            # Perform export (Blender 4.5 glTF exporter - no export_colors kw)
            bpy.ops.export_scene.gltf(
                filepath=str(glb_out),
                export_format='GLB',
                export_yup=True,
                export_apply=True,
                export_texcoords=True,
                export_normals=True,
                export_materials='EXPORT',
            )
            print(f"[info] glTF export completed: {glb_out}")
        except Exception as glb_err:
            print(f"[warn] Failed to export glTF: {glb_err}")

    return debug_path
