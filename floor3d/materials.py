from __future__ import annotations

from pathlib import Path
from typing import Optional


def init_materials_root(*, materials_dir: str | None) -> Optional[Path]:
    materials_root = None
    try:
        _md = str(materials_dir or "").strip()
        if _md:
            _p = Path(_md)
            if _p.exists() and _p.is_dir():
                materials_root = _p
                print(f"[info] PBR materials enabled from: {materials_root}")
            else:
                print(f"[warn] materials_dir does not exist: {_p} (falling back to procedural materials)")
    except Exception as e:
        print(f"[warn] Could not initialize materials_dir '{materials_dir}': {e} (falling back to procedural materials)")
    return materials_root


def _first_existing(paths) -> str:
    for p in paths:
        if p and Path(p).exists():
            return str(Path(p))
    return ""


def _find_tex(folder: Path, names: list[str]) -> str:
    if not folder or not folder.exists():
        return ""
    candidates = []
    for stem in names:
        for suf in [".png", ".jpg", ".jpeg", ".tif", ".tiff", ".exr", ".hdr"]:
            candidates.append(folder / f"{stem}{suf}")
    return _first_existing(candidates)


def setup_pbr_nodes(*, bpy, mat, folder: Path, uv_scale: float = 1.0):
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    out = nodes.new('ShaderNodeOutputMaterial')
    bsdf = nodes.new('ShaderNodeBsdfPrincipled')
    links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])

    def _load_img(p: str, non_color: bool = False):
        img = bpy.data.images.load(p)
        try:
            if non_color:
                img.colorspace_settings.name = 'Non-Color'
        except Exception:
            pass
        try:
            img.pack()
        except Exception:
            pass
        return img

    tex_coord = nodes.new('ShaderNodeTexCoord')
    mapping = nodes.new('ShaderNodeMapping')
    try:
        mapping.inputs['Scale'].default_value[0] = uv_scale
        mapping.inputs['Scale'].default_value[1] = uv_scale
    except Exception:
        pass
    links.new(tex_coord.outputs['UV'], mapping.inputs['Vector'])

    base = _find_tex(folder, ["basecolor", "albedo", "diffuse", "color"])
    rough = _find_tex(folder, ["roughness", "rough"])
    metal = _find_tex(folder, ["metallic", "metalness", "metal"])
    norm = _find_tex(folder, ["normal_gl", "normal", "norm"])
    disp = _find_tex(folder, ["displacement", "height", "disp", "bump"])
    ao = _find_tex(folder, ["ao", "ambientocclusion"])

    tex_base = None
    if base:
        tex_base = nodes.new('ShaderNodeTexImage')
        tex_base.image = _load_img(base, non_color=False)
        links.new(mapping.outputs['Vector'], tex_base.inputs['Vector'])
        links.new(tex_base.outputs['Color'], bsdf.inputs['Base Color'])
    if rough:
        tex_r = nodes.new('ShaderNodeTexImage')
        tex_r.image = _load_img(rough, non_color=True)
        links.new(mapping.outputs['Vector'], tex_r.inputs['Vector'])
        links.new(tex_r.outputs['Color'], bsdf.inputs['Roughness'])
    if metal:
        tex_m = nodes.new('ShaderNodeTexImage')
        tex_m.image = _load_img(metal, non_color=True)
        links.new(mapping.outputs['Vector'], tex_m.inputs['Vector'])
        links.new(tex_m.outputs['Color'], bsdf.inputs['Metallic'])
    if norm:
        tex_n = nodes.new('ShaderNodeTexImage')
        tex_n.image = _load_img(norm, non_color=True)
        nrm = nodes.new('ShaderNodeNormalMap')
        links.new(mapping.outputs['Vector'], tex_n.inputs['Vector'])
        links.new(tex_n.outputs['Color'], nrm.inputs['Color'])
        links.new(nrm.outputs['Normal'], bsdf.inputs['Normal'])
    if ao and tex_base is not None:
        tex_ao = nodes.new('ShaderNodeTexImage')
        tex_ao.image = _load_img(ao, non_color=True)
        mix = nodes.new('ShaderNodeMixRGB')
        mix.blend_type = 'MULTIPLY'
        mix.inputs['Fac'].default_value = 1.0
        links.new(mapping.outputs['Vector'], tex_ao.inputs['Vector'])
        try:
            for l in list(bsdf.inputs['Base Color'].links):
                mat.node_tree.links.remove(l)
        except Exception:
            pass
        links.new(tex_base.outputs['Color'], mix.inputs['Color1'])
        links.new(tex_ao.outputs['Color'], mix.inputs['Color2'])
        links.new(mix.outputs['Color'], bsdf.inputs['Base Color'])
    if disp:
        tex_d = nodes.new('ShaderNodeTexImage')
        tex_d.image = _load_img(disp, non_color=True)
        dispn = nodes.new('ShaderNodeDisplacement')
        links.new(mapping.outputs['Vector'], tex_d.inputs['Vector'])
        links.new(tex_d.outputs['Color'], dispn.inputs['Height'])
        try:
            dispn.inputs['Scale'].default_value = 0.02
        except Exception:
            pass
        links.new(dispn.outputs['Displacement'], out.inputs['Displacement'])


def build_procedural_plaster(*, bpy, mat_name: str, cinematic: bool, wall_color: str):
    if mat_name in bpy.data.materials:
        return bpy.data.materials[mat_name]
    m = bpy.data.materials.new(mat_name)
    m.use_nodes = True
    nodes = m.node_tree.nodes
    links = m.node_tree.links
    nodes.clear()
    out = nodes.new('ShaderNodeOutputMaterial')
    bsdf = nodes.new('ShaderNodeBsdfPrincipled')
    links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    noise = nodes.new('ShaderNodeTexNoise')
    noise.inputs['Scale'].default_value = 30.0
    noise.inputs['Detail'].default_value = 8.0
    bump = nodes.new('ShaderNodeBump')
    bump.inputs['Strength'].default_value = 0.05
    links.new(noise.outputs['Fac'], bump.inputs['Height'])
    links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])

    if cinematic and wall_color:
        try:
            rgb_values = [float(x) for x in wall_color.split(',')]
            light_wall_color = (rgb_values[0], rgb_values[1], rgb_values[2], 1.0)
            print(f"[FORCE] Setting wall to custom light color: {light_wall_color[:3]}")
        except Exception:
            light_wall_color = (0.98, 0.98, 0.98, 1.0)
            print(f"[FORCE] Setting wall to default light color")
    elif cinematic:
        light_wall_color = (0.98, 0.98, 0.98, 1.0)
        print(f"[FORCE] Setting wall to cinematic light color")
    else:
        light_wall_color = (0.98, 0.98, 0.98, 1.0)

    bsdf.inputs['Base Color'].default_value = light_wall_color
    bsdf.inputs['Roughness'].default_value = 0.9 if cinematic else 0.7
    return m


def build_procedural_floor(*, bpy, mat_name: str, cinematic: bool, floor_color: str):
    if mat_name in bpy.data.materials:
        return bpy.data.materials[mat_name]
    m = bpy.data.materials.new(mat_name)
    m.use_nodes = True
    nodes = m.node_tree.nodes
    links = m.node_tree.links
    nodes.clear()
    out = nodes.new('ShaderNodeOutputMaterial')
    bsdf = nodes.new('ShaderNodeBsdfPrincipled')
    links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])

    noise = nodes.new('ShaderNodeTexNoise')
    noise.inputs['Scale'].default_value = 8.0
    noise.inputs['Detail'].default_value = 3.0
    bump = nodes.new('ShaderNodeBump')
    bump.inputs['Strength'].default_value = 0.08
    links.new(noise.outputs['Fac'], bump.inputs['Height'])
    links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])

    floor_color_to_use = (0.40, 0.40, 0.40, 1.0)
    if cinematic and floor_color:
        try:
            rgb_values = [float(x) for x in floor_color.split(',')]
            if len(rgb_values) == 3:
                floor_color_to_use = (rgb_values[0], rgb_values[1], rgb_values[2], 1.0)
                print(f"[FLOOR] Using custom floor color: {floor_color_to_use[:3]}")
            else:
                print("[FLOOR] Invalid custom floor color format, using default")
        except Exception as e:
            print(f"[FLOOR] Error parsing custom floor color: {e}, using default")

    bsdf.inputs['Base Color'].default_value = floor_color_to_use
    bsdf.inputs['Metallic'].default_value = 0.752
    bsdf.inputs['Roughness'].default_value = 0.973
    bsdf.inputs['IOR'].default_value = 1.0
    bsdf.inputs['Alpha'].default_value = 1.0

    print(f"[FLOOR] Created floor material with properties:")
    print(f"[FLOOR]   - Color: {floor_color_to_use[:3]}")
    print(f"[FLOOR]   - Metallic: 0.752")
    print(f"[FLOOR]   - Roughness: 0.973")
    print(f"[FLOOR]   - IOR: 1.0")
    print(f"[FLOOR]   - Alpha: 1.0")

    return m


def ensure_wall_material(*, bpy, materials_root: Optional[Path], mat_style: str, cinematic: bool, wall_color: str):
    wall_material_name = "WallMaterial"
    if wall_material_name in bpy.data.materials:
        wall_material = bpy.data.materials[wall_material_name]
    else:
        if materials_root and (materials_root / 'wall').exists():
            wall_material = bpy.data.materials.new(name=wall_material_name)
            try:
                setup_pbr_nodes(bpy=bpy, mat=wall_material, folder=materials_root / 'wall', uv_scale=1.0)
            except Exception:
                wall_material = build_procedural_plaster(
                    bpy=bpy,
                    mat_name=wall_material_name,
                    cinematic=cinematic,
                    wall_color=wall_color,
                )
        else:
            wall_material = build_procedural_plaster(
                bpy=bpy,
                mat_name=wall_material_name,
                cinematic=cinematic,
                wall_color=wall_color,
            )

        try:
            if not any(n.type == 'TEX_IMAGE' for n in wall_material.node_tree.nodes):
                for n in wall_material.node_tree.nodes:
                    if n.type == 'BSDF_PRINCIPLED':
                        if wall_color:
                            try:
                                rgb = [float(x) for x in wall_color.split(',')]
                                n.inputs['Base Color'].default_value = (rgb[0], rgb[1], rgb[2], 1.0)
                            except Exception:
                                pass
                        elif str(mat_style or '').lower() in ('warm', 'scandi', 'cozy'):
                            n.inputs['Base Color'].default_value = (0.96, 0.95, 0.92, 1.0)
                            n.inputs['Roughness'].default_value = 0.75
                        elif str(mat_style or '').lower() in ('modern-dark', 'dark'):
                            n.inputs['Base Color'].default_value = (0.75, 0.75, 0.75, 1.0)
                            n.inputs['Roughness'].default_value = 0.7
                        else:
                            n.inputs['Base Color'].default_value = (1.0, 1, 1, 1.0)  # Pure White
                            n.inputs['Roughness'].default_value = 0.7
                        break
        except Exception:
            pass

    # Ensure Solid Viewport color matches the intended white/light color
    if hasattr(wall_material, 'diffuse_color'):
        wall_material.diffuse_color = (1.0, 1.0, 1.0, 1.0)

    return wall_material


def ensure_door_material(*, bpy, materials_root: Optional[Path]):
    if "DoorMaterial" not in bpy.data.materials:
        door_material = bpy.data.materials.new("DoorMaterial")
        door_material.use_nodes = True
        nodes = door_material.node_tree.nodes
        links = door_material.node_tree.links
        nodes.clear()
        used_pbr = False
        if materials_root and (materials_root / 'door').exists():
            try:
                setup_pbr_nodes(bpy=bpy, mat=door_material, folder=materials_root / 'door', uv_scale=1.0)
                used_pbr = True
            except Exception:
                used_pbr = False
        if not used_pbr:
            out = nodes.new('ShaderNodeOutputMaterial')
            bsdf = nodes.new('ShaderNodeBsdfPrincipled')
            bsdf.inputs['Base Color'].default_value = (0.80, 0.25, 0.15, 1.0)
            bsdf.inputs['Roughness'].default_value = 0.4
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
    return door_material


def ensure_window_material(*, bpy):
    if "WindowMaterial" not in bpy.data.materials:
        window_material = bpy.data.materials.new("WindowMaterial")
        window_material.use_nodes = True
        nodes = window_material.node_tree.nodes
        links = window_material.node_tree.links
        nodes.clear()
        out = nodes.new('ShaderNodeOutputMaterial')
        glass = nodes.new('ShaderNodeBsdfGlass')
        glass.inputs['Color'].default_value = (0.70, 0.85, 1.0, 1.0)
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
    return window_material


def ensure_debug_material(*, bpy):
    if "DebugMaterial" not in bpy.data.materials:
        debug_material = bpy.data.materials.new("DebugMaterial")
        debug_material.use_nodes = True
        nodes = debug_material.node_tree.nodes
        nodes.clear()
        emission = nodes.new('ShaderNodeEmission')
        emission.inputs[0].default_value = (1.0, 0.8, 0.0, 1.0)
        emission.inputs[1].default_value = 2.0
        output = nodes.new('ShaderNodeOutputMaterial')
        debug_material.node_tree.links.new(emission.outputs[0], output.inputs[0])
        debug_material.use_backface_culling = False
        debug_material.blend_method = 'BLEND'
    return bpy.data.materials.get("DebugMaterial")


def create_floor_material(*, bpy, materials_root: Optional[Path], cinematic: bool, floor_color: str):
    if "FloorMaterial" in bpy.data.materials:
        floor_mat = bpy.data.materials["FloorMaterial"]
    else:
        floor_mat = build_procedural_floor(
            bpy=bpy,
            mat_name="FloorMaterial",
            cinematic=cinematic,
            floor_color=floor_color,
        )

    floor_color_to_use = None
    if cinematic and floor_color:
        try:
            rgb_values = [float(x) for x in floor_color.split(',')]
            floor_color_to_use = (rgb_values[0], rgb_values[1], rgb_values[2], 1.0)
            print(f"[FLOOR] Using custom floor color: {floor_color_to_use[:3]}")
        except Exception as e:
            print(f"[FLOOR] Error parsing custom floor color: {e}")
            floor_color_to_use = None

    if floor_color_to_use and hasattr(floor_mat, 'node_tree'):
        try:
            for node in floor_mat.node_tree.nodes:
                if node.type == 'BSDF_PRINCIPLED':
                    node.inputs['Base Color'].default_value = floor_color_to_use
                    print(f"[FLOOR] Applied custom color to floor material!")
                    break
        except Exception as e:
            print(f"[FLOOR] Could not apply custom color to floor material: {e}")

    return floor_mat
