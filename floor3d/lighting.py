def setup_world_background(*, bpy, cinematic: bool, hdri: str, volumetric: bool, script_path, logger):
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
        auto_hdri = None
        if cinematic and not hdri:
            try:
                from pathlib import Path as _Path

                _base = _Path(str(script_path)).resolve()
                candidates = [
                    _base.parent / 'assets' / 'hdri',
                    _base.parent.parent / 'assets' / 'hdri',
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
            bg.inputs['Strength'].default_value = 3.0
            wlinks.new(sky.outputs['Color'], bg.inputs['Color'])
            wlinks.new(bg.outputs['Background'], wout.inputs['Surface'])

        if cinematic and volumetric:
            try:
                vol = wnodes.new('ShaderNodeVolumePrincipled')
                vol.inputs['Density'].default_value = 0.003
                vol.inputs['Anisotropy'].default_value = 0.2
                wlinks.new(vol.outputs['Volume'], wout.inputs['Volume'])
            except Exception:
                pass
    except Exception:
        pass


def setup_sun_and_area_lights(
    *,
    bpy,
    math,
    coll_lights,
    wall_h: float,
    cinematic: bool,
    sun_angle: float,
    size_x: float,
    size_y: float,
    aim_at,
):
    light_data = bpy.data.lights.new(name="Sun", type='SUN')
    light_data.energy = 12.0 if cinematic else 8.0
    light_obj = bpy.data.objects.new(name="Sun", object_data=light_data)
    coll_lights.objects.link(light_obj)
    light_obj.location = (10, -10, wall_h * 2.0 + 2.0)
    try:
        aim_at(light_obj, (0.0, 0.0, wall_h * 0.5))
    except Exception:
        light_obj.rotation_euler = (math.radians(50), math.radians(0), math.radians(35))
    try:
        light_data.angle = math.radians(max(0.1, float(sun_angle)))
    except Exception:
        try:
            light_data.shadow_soft_size = max(0.1, float(sun_angle))
        except Exception:
            pass

    area_data = bpy.data.lights.new(name="Area", type='AREA')
    area_data.energy = 30000 if cinematic else 12000
    area_data.shape = 'RECTANGLE'
    area_obj = bpy.data.objects.new(name="Area", object_data=area_data)
    coll_lights.objects.link(area_obj)
    area_obj.location = (0, 0, wall_h * 2.5)
    try:
        area_data.size = max(1.0, size_x * 1.5)
        area_data.size_y = max(1.0, size_y * 1.5)
    except Exception:
        pass
    area_obj.scale = (1.0, 1.0, 1.0)
    try:
        area_obj.hide_viewport = False
    except Exception:
        pass
    try:
        aim_at(area_obj, (0.0, 0.0, wall_h * 0.5))
    except Exception:
        area_obj.rotation_euler = (0.0, 0.0, 0.0)

    return light_obj, area_obj


def configure_render_settings(*, bpy, scene, cinematic: bool, samples: int):
    engine_set = False
    for eng in ('CYCLES', 'BLENDER_EEVEE_NEXT', 'BLENDER_EEVEE'):
        try:
            scene.render.engine = eng
            engine_set = True
            break
        except Exception:
            continue

    try:
        scene.view_settings.view_transform = 'Filmic'
        scene.view_settings.look = 'High Contrast'
        scene.view_settings.exposure = 1.0 if cinematic else 0.2
        scene.view_settings.gamma = 1.0
    except Exception:
        pass

    if scene.render.engine == 'CYCLES':
        try:
            prefs = bpy.context.preferences.addons['cycles'].preferences
            for dev_type in ('OPTIX', 'CUDA', 'HIP', 'METAL', 'NONE'):
                try:
                    prefs.compute_device_type = dev_type
                    print(f"[info] GPU Compute Device: {dev_type}")
                    break
                except Exception:
                    continue

            try:
                prefs.get_devices()
                for device in prefs.devices:
                    if device.type in ('CUDA', 'OPTIX', 'HIP', 'METAL'):
                        device.use = True
                        print(f"[info] Enabled GPU: {device.name}")
                    elif device.type == 'CPU':
                        device.use = False
                        print(f"[info] Disabled CPU hybrid rendering")
            except Exception as e:
                print(f"[warn] Could not configure GPU devices: {e}")
        except Exception:
            pass

        try:
            scene.cycles.device = 'GPU'
        except Exception:
            pass

        try:
            scene.render.tile_x = 256
            scene.render.tile_y = 256
            print(f"[info] Render tiles set to 256x256 for GPU efficiency")
        except Exception:
            pass

        try:
            scene.render.use_persistent_data = True
            print(f"[info] Persistent data enabled - reduces CPU→GPU pipeline stalls")
        except Exception:
            pass

        scene.cycles.samples = int(samples if cinematic else 384)
        scene.cycles.preview_samples = 64
        try:
            scene.cycles.use_adaptive_sampling = True
            scene.cycles.adaptive_threshold = 0.01
        except Exception:
            pass

        try:
            scene.cycles.use_light_tree = True
        except Exception:
            pass

        try:
            scene.cycles.sample_clamp_direct = 1.0
            scene.cycles.sample_clamp_indirect = 0.5
        except Exception:
            pass

        try:
            scene.cycles.caustics_reflective = False
            scene.cycles.caustics_refractive = False
        except Exception:
            pass

        try:
            scene.cycles.filter_glossy = 0.5
        except Exception:
            pass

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
