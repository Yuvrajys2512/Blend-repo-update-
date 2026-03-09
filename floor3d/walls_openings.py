from __future__ import annotations


def make_wall_with_openings(
    name: str,
    cx: float,
    cy: float,
    length: float,
    thickness: float,
    height: float,
    is_horizontal: bool,
    openings: list,
):
    import bpy

    # Sort openings by position along wall
    openings = sorted(openings, key=lambda o: o.get('pos', 0))

    # Build vertices and faces
    verts = []
    faces = []

    half_len = length / 2
    half_thk = thickness / 2

    # For each segment between openings, create wall geometry
    # Wall runs from -half_len to +half_len along its main axis

    segments = []  # List of (start, end) along wall length axis
    current_pos = -half_len

    for op in openings:
        op_center = (op.get('pos', 0.5) - 0.5) * length  # Convert 0-1 to -half_len to +half_len
        op_width = op.get('width', 0.9)
        op_start = op_center - op_width / 2
        op_end = op_center + op_width / 2

        # Clamp to wall bounds
        op_start = max(-half_len + 0.02, min(half_len - 0.02, op_start))
        op_end = max(-half_len + 0.02, min(half_len - 0.02, op_end))

        if op_start > current_pos + 0.01:  # There's a solid segment before this opening
            segments.append(
                {
                    'type': 'solid',
                    'start': current_pos,
                    'end': op_start,
                    'z_bottom': 0,
                    'z_top': height,
                }
            )

        # The opening itself (we need geometry above and below it)
        z_bot = op.get('z_bottom', 0)
        z_top = op.get('z_top', height)

        # Below opening (if door, this is empty; if window, there's a sill)
        if z_bot > 0.01:
            segments.append(
                {
                    'type': 'solid',
                    'start': op_start,
                    'end': op_end,
                    'z_bottom': 0,
                    'z_top': z_bot,
                }
            )

        # Above opening (lintel)
        if z_top < height - 0.01:
            segments.append(
                {
                    'type': 'solid',
                    'start': op_start,
                    'end': op_end,
                    'z_bottom': z_top,
                    'z_top': height,
                }
            )

        current_pos = op_end

    # Final segment after last opening
    if current_pos < half_len - 0.01:
        segments.append(
            {
                'type': 'solid',
                'start': current_pos,
                'end': half_len,
                'z_bottom': 0,
                'z_top': height,
            }
        )

    # If no openings, just one solid segment
    if not segments:
        segments.append(
            {
                'type': 'solid',
                'start': -half_len,
                'end': half_len,
                'z_bottom': 0,
                'z_top': height,
            }
        )

    # Build mesh from segments
    vert_idx = 0
    for seg in segments:
        s_start = seg['start']
        s_end = seg['end']
        s_zbot = seg['z_bottom']
        s_ztop = seg['z_top']

        if is_horizontal:
            # Wall along X, thickness along Y
            v = [
                (s_start, -half_thk, s_zbot),  # 0: front-left-bottom
                (s_end, -half_thk, s_zbot),  # 1: front-right-bottom
                (s_end, half_thk, s_zbot),  # 2: back-right-bottom
                (s_start, half_thk, s_zbot),  # 3: back-left-bottom
                (s_start, -half_thk, s_ztop),  # 4: front-left-top
                (s_end, -half_thk, s_ztop),  # 5: front-right-top
                (s_end, half_thk, s_ztop),  # 6: back-right-top
                (s_start, half_thk, s_ztop),  # 7: back-left-top
            ]
        else:
            # Wall along Y, thickness along X
            v = [
                (-half_thk, s_start, s_zbot),  # 0
                (-half_thk, s_end, s_zbot),  # 1
                (half_thk, s_end, s_zbot),  # 2
                (half_thk, s_start, s_zbot),  # 3
                (-half_thk, s_start, s_ztop),  # 4
                (-half_thk, s_end, s_ztop),  # 5
                (half_thk, s_end, s_ztop),  # 6
                (half_thk, s_start, s_ztop),  # 7
            ]

        verts.extend(v)

        # Faces for this box segment (indices offset by vert_idx)
        i = vert_idx
        f = [
            (i + 0, i + 1, i + 2, i + 3),  # bottom
            (i + 4, i + 5, i + 6, i + 7),  # top
            (i + 0, i + 1, i + 5, i + 4),  # front
            (i + 2, i + 3, i + 7, i + 6),  # back
            (i + 0, i + 3, i + 7, i + 4),  # left
            (i + 1, i + 2, i + 6, i + 5),  # right
        ]
        faces.extend(f)
        vert_idx += 8

    # Create mesh
    mesh = bpy.data.meshes.new(name=name)
    mesh.from_pydata(verts, [], faces)
    mesh.update(calc_edges=True)

    # Create object and position it
    obj = bpy.data.objects.new(name, mesh)
    obj.location = (cx, cy, 0)

    # Clean up mesh (remove doubles, recalc normals)
    try:
        bpy.context.collection.objects.link(obj)
        bpy.context.view_layer.objects.active = obj
        obj.select_set(True)
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.mesh.remove_doubles(threshold=0.001)
        bpy.ops.mesh.normals_make_consistent(inside=False)
        bpy.ops.object.mode_set(mode='OBJECT')
        obj.select_set(False)
        bpy.context.collection.objects.unlink(obj)
    except Exception:
        pass

    return obj
