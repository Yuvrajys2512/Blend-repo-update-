def apply_direct_openings(*, bpy, Vector, wall_objs, opening_objs, make_wall_with_openings, make_box, walls_coll, wall_material, logger, wall_h):
    if not opening_objs:
        return wall_objs, opening_objs

    def _center_size_xy(obj):
        xs, ys = [], []
        for v in obj.bound_box:
            co = obj.matrix_world @ Vector((v[0], v[1], v[2]))
            xs.append(co.x)
            ys.append(co.y)
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        return ((min_x + max_x) * 0.5, (min_y + max_y) * 0.5, max_x - min_x, max_y - min_y)

    wall_infos = []
    for _wall in wall_objs:
        wcx, wcy, wsx, wsy = _center_size_xy(_wall)
        wall_infos.append({
            'obj': _wall,
            'is_horizontal': bool(_wall.get('is_horizontal', True)),
            'cx': wcx,
            'cy': wcy,
            'sx': wsx,
            'sy': wsy,
        })

    assignments = {wi['obj']: [] for wi in wall_infos}
    for op in opening_objs:
        try:
            _aw = op.get('assigned_wall', None)
        except Exception:
            _aw = None

        if _aw:
            ocx, ocy, osx, osy = _center_size_xy(op)
            open_is_horizontal = (osx >= osy)
            if open_is_horizontal:
                o_start, o_end = (ocx - osx * 0.5), (ocx + osx * 0.5)
            else:
                o_start, o_end = (ocy - osy * 0.5), (ocy + osy * 0.5)

            assigned_any = False
            for wi in wall_infos:
                if wi['is_horizontal'] != open_is_horizontal:
                    continue
                if open_is_horizontal:
                    w_start, w_end = (wi['cx'] - wi['sx'] * 0.5), (wi['cx'] + wi['sx'] * 0.5)
                    overlap = not (o_end < w_start or o_start > w_end)
                    if not overlap:
                        continue
                    dist = abs(ocy - wi['cy'])
                    thresh = (wi['sy'] * 0.5 + osy * 0.5 + 0.02)
                else:
                    w_start, w_end = (wi['cy'] - wi['sy'] * 0.5), (wi['cy'] + wi['sy'] * 0.5)
                    overlap = not (o_end < w_start or o_start > w_end)
                    if not overlap:
                        continue
                    dist = abs(ocx - wi['cx'])
                    thresh = (wi['sx'] * 0.5 + osx * 0.5 + 0.02)
                if dist <= thresh:
                    assignments[wi['obj']].append(op)
                    assigned_any = True

            if assigned_any:
                continue

        ocx, ocy, osx, osy = _center_size_xy(op)
        open_is_horizontal = (osx >= osy)

        best = None
        best_dist = 1e9
        for wi in wall_infos:
            if wi['is_horizontal'] != open_is_horizontal:
                continue
            if open_is_horizontal:
                wa = (wi['cx'] - wi['sx'] * 0.5, wi['cx'] + wi['sx'] * 0.5)
                oa = (ocx - osx * 0.5, ocx + osx * 0.5)
                overlap = not (oa[1] < wa[0] or oa[0] > wa[1])
                if not overlap:
                    continue
                dist = abs(ocy - wi['cy'])
                thresh = (wi['sy'] * 0.5 + osy * 0.5 + 0.02)
            else:
                wa = (wi['cy'] - wi['sy'] * 0.5, wi['cy'] + wi['sy'] * 0.5)
                oa = (ocy - osy * 0.5, ocy + osy * 0.5)
                overlap = not (oa[1] < wa[0] or oa[0] > wa[1])
                if not overlap:
                    continue
                dist = abs(ocx - wi['cx'])
                thresh = (wi['sx'] * 0.5 + osx * 0.5 + 0.02)
            if dist <= thresh and dist < best_dist:
                best = wi
                best_dist = dist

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

    new_wall_objs = []
    for wi in wall_infos:
        _old = wi['obj']
        is_h = wi['is_horizontal']
        wcx, wcy, wsx, wsy = wi['cx'], wi['cy'], wi['sx'], wi['sy']
        length_m = wsx if is_h else wsy
        thickness_m = wsy if is_h else wsx

        openings_for_wall = []
        for op in assignments.get(_old, []):
            ocx, ocy, osx, osy = _center_size_xy(op)
            axis_c = ocx if is_h else ocy
            wall_axis_c = wcx if is_h else wcy
            pos = (axis_c - (wall_axis_c - length_m * 0.5)) / max(1e-6, length_m)
            try:
                pos = max(0.0, min(1.0, float(pos)))
            except Exception:
                pos = float(pos)
            width = osx if is_h else osy
            try:
                z0 = float(op.get('z_bottom', 0.0))
                z1 = float(op.get('z_top', wall_h))
            except Exception:
                z0, z1 = 0.0, wall_h
            openings_for_wall.append({
                'pos': float(pos),
                'width': float(width),
                'z_bottom': float(z0),
                'z_top': float(z1),
                'type': ('window' if op.name.startswith('window_opening_') else 'door'),
            })

        new_wall = make_wall_with_openings(_old.name, wcx, wcy, length_m, thickness_m, wall_h, is_h, openings_for_wall)
        try:
            new_wall['is_horizontal'] = bool(is_h)
        except Exception:
            pass
        for k in ('wall_id', 'wall_svg_id', 'original_x', 'original_y', 'original_w', 'original_h', 'original_width', 'original_height'):
            try:
                if k in _old:
                    new_wall[k] = _old[k]
            except Exception:
                pass

        try:
            if wall_material:
                new_wall.data.materials.clear() # CRITICAL: Remove preexisting SVG materials (usually black)
                new_wall.data.materials.append(wall_material)
        except Exception:
            pass

        try:
            walls_coll.objects.link(new_wall)
        except Exception:
            pass
        new_wall_objs.append(new_wall)

        try:
            for coll in list(_old.users_collection):
                coll.objects.unlink(_old)
        except Exception:
            pass
        try:
            bpy.data.objects.remove(_old, do_unlink=True)
        except Exception:
            pass

    wall_objs = new_wall_objs
    try:
        bpy.context.view_layer.update()
    except Exception:
        pass

    try:
        for _op_obj in list(opening_objs):
            try:
                for _c in list(_op_obj.users_collection):
                    try:
                        _c.objects.unlink(_op_obj)
                    except Exception:
                        pass
            except Exception:
                pass
            try:
                bpy.data.objects.remove(_op_obj, do_unlink=True)
            except Exception:
                pass
    except Exception:
        pass

    return wall_objs, []
