def apply_boolean_openings(
    *,
    bpy,
    Vector,
    wall_objs,
    opening_objs,
    coll_openings,
    coll_doors,
    coll_windows,
    make_box,
    logger,
    debug_data,
    # Settings
    CUT_OPENINGS: bool,
    APPLY_BOOLEANS: bool,
    LEGACY_MODE: bool,
    USE_ALIGN_VISUALS: bool,
    SAFE_END_MARGIN: float,
    open_length_margin: float,
    open_thickness_margin: float,
    z_cut_margin: float,
    door_height: float,
    window_sill: float,
    window_head: float,
    CREATE_PLAN_GAP: bool,
    use_opening_overlays: bool,
    wall_h: float,
):
    if not (opening_objs and CUT_OPENINGS):
        return

    # Debug: Log margin parameters
    logger.info(f"[BOOL_CUTOUT] Margins: length={open_length_margin}, thickness={open_thickness_margin}, z={z_cut_margin}")
    logger.info(f"[BOOL_CUTOUT] Window: sill={window_sill}, head={window_head}, door_h={door_height}")

    def center_size_xy(obj):
        """Get center and size of object in XY plane (world coordinates)."""
        # Handle edge cases
        if not hasattr(obj, 'bound_box') or not obj.bound_box:
            logger.warning(f"[BOOL_CUTOUT] {obj.name} has no bound_box, using location as fallback")
            return obj.location.x, obj.location.y, 0.01, 0.01
        
        xs, ys = [], []
        for v in obj.bound_box:
            co = obj.matrix_world @ Vector((v[0], v[1], v[2]))
            xs.append(co.x)
            ys.append(co.y)
        
        if not xs or not ys:
            logger.warning(f"[BOOL_CUTOUT] {obj.name} has empty bounds")
            return obj.location.x, obj.location.y, 0.01, 0.01
        
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        cx = (min_x + max_x) * 0.5
        cy = (min_y + max_y) * 0.5
        sx = max_x - min_x
        sy = max_y - min_y
        
        # Sanity check for degenerate sizes
        if sx < 0.01 or sy < 0.01:
            logger.warning(f"[BOOL_CUTOUT] {obj.name} has tiny dimensions: {sx:.3f} x {sy:.3f}m")
        
        return cx, cy, sx, sy

    door_default_len = 0.90
    door_min_len = 0.70
    window_default_len = 1.20
    window_min_len = 0.50

    wall_infos = []
    for _wall in wall_objs:
        cx, cy, sx, sy = center_size_xy(_wall)
        wall_infos.append(
            {
                'obj': _wall,
                'is_horizontal': bool(_wall.get('is_horizontal', True)),
                'cx': cx,
                'cy': cy,
                'sx': sx,
                'sy': sy,
            }
        )

    assignments = {wi['obj']: [] for wi in wall_infos}
    for op in opening_objs:
        name = op.name
        is_door = name.startswith('door_opening_')
        ocx, ocy, osx, osy = center_size_xy(op)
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

        if best is None and is_door:
            for wi in wall_infos:
                if wi['is_horizontal'] != open_is_horizontal:
                    continue
                dist = abs((ocy - wi['cy']) if open_is_horizontal else (ocx - wi['cx']))
                if dist < best_dist:
                    best = wi
                    best_dist = dist

        if best is not None:
            assignments[best['obj']].append(op)

    assigned_names = set()
    for wi in wall_infos:
        _wall = wi['obj']
        if _wall not in assignments or not assignments[_wall]:
            continue

        cx, cy, sx, sy = wi['cx'], wi['cy'], wi['sx'], wi['sy']
        is_h = wi['is_horizontal']
        wa_x1, wa_x2 = cx - sx * 0.5, cx + sx * 0.5
        wa_y1, wa_y2 = cy - sy * 0.5, cy + sy * 0.5

        try:
            _wall_backup_mesh = _wall.data.copy()
        except Exception:
            _wall_backup_mesh = None

        for op in assignments[_wall]:
            ocx, ocy, osx, osy = center_size_xy(op)
            name = op.name
            is_window = name.startswith('window_opening_')
            is_door = name.startswith('door_opening_')
            assigned_names.add(name)

            if is_h:
                oa_x1, oa_x2 = ocx - osx * 0.5, ocx + osx * 0.5
                overlap_len = max(0.0, min(wa_x2, oa_x2) - max(wa_x1, oa_x1))
                new_len = overlap_len
                if is_door:
                    if new_len < door_min_len:
                        new_len = door_default_len
                else:
                    if new_len < window_min_len:
                        new_len = window_default_len
                wall_len = sx
                safe_max_len = max(0.05, wall_len - 2.0 * SAFE_END_MARGIN)
                if new_len > safe_max_len:
                    logger.debug(
                        f"[bool] {_wall.name} H: clamp opening from {new_len:.3f} to {safe_max_len:.3f} (wall_len={wall_len:.3f}, end_margin={SAFE_END_MARGIN:.3f})"
                    )
                    new_len = safe_max_len
                # FIX: Use wall thickness + margin to ensure cut penetrates fully
                new_thk = sy + 0.01  # Add 1cm to ensure clean cut through both sides
                cut_cx = min(max(ocx, wa_x1), wa_x2)
                cut_cy = cy  # Use wall CENTER (important for alignment)
                if LEGACY_MODE:
                    dim_x = new_len + 2.0 * 0.001  # 1mm margin for numerical stability
                    dim_y = new_thk
                else:
                    # FIX: Cap margins at 5mm max to prevent oversizing
                    margin_len = max(0.001, min(0.005, open_length_margin))
                    margin_thk = max(0.001, min(0.005, open_thickness_margin))
                    dim_x = new_len + 2.0 * margin_len
                    dim_y = new_thk + 2.0 * margin_thk
            else:
                oa_y1, oa_y2 = ocy - osy * 0.5, ocy + osy * 0.5
                overlap_len = max(0.0, min(wa_y2, oa_y2) - max(wa_y1, oa_y1))
                new_len = overlap_len
                if is_door:
                    if new_len < door_min_len:
                        new_len = door_default_len
                else:
                    if new_len < window_min_len:
                        new_len = window_default_len
                wall_len = sy
                safe_max_len = max(0.05, wall_len - 2.0 * SAFE_END_MARGIN)
                if new_len > safe_max_len:
                    logger.debug(
                        f"[bool] {_wall.name} V: clamp opening from {new_len:.3f} to {safe_max_len:.3f} (wall_len={wall_len:.3f}, end_margin={SAFE_END_MARGIN:.3f})"
                    )
                    new_len = safe_max_len
                # FIX: Use wall thickness + margin to ensure cut penetrates fully
                new_thk = sx + 0.01  # Add 1cm to ensure clean cut through both sides
                cut_cx = cx  # Use wall CENTER (important for alignment)
                cut_cy = min(max(ocy, wa_y1), wa_y2)
                if LEGACY_MODE:
                    dim_x = new_thk
                    dim_y = new_len + 2.0 * 0.001  # 1mm margin for numerical stability
                else:
                    # FIX: Cap margins at 5mm max to prevent oversizing
                    margin_thk = max(0.001, min(0.005, open_thickness_margin))
                    margin_len = max(0.001, min(0.005, open_length_margin))
                    dim_x = new_thk + 2.0 * margin_thk
                    dim_y = new_len + 2.0 * margin_len

            if is_window:
                z0, z1 = window_sill, window_head
            else:
                z0, z1 = 0.0, door_height
            
            # FIX: Use EXACT height for the opening (no large margin)
            # The cut should be exactly the height of the opening
            z_h = z1 - z0
            
            # Add only a small numerical tolerance if needed
            z_tolerance = 0.001  # 1mm tolerance for numerical stability
            if not LEGACY_MODE and z_tolerance > 0:
                z_h = z_h + z_tolerance * 2  # Add to both sides
            
            # Z-position: center of the opening
            cut_cz = (z0 + z1) * 0.5

            cut = make_box(
                f"cut_{name}",
                cut_cx,
                cut_cy,
                max(1e-6, dim_x),
                max(1e-6, dim_y),
                max(1e-6, z_h),
            )
            cut.location.z = cut_cz
            try:
                cut.display_type = 'WIRE'
            except Exception:
                pass
            cut.hide_render = True
            coll_openings.objects.link(cut)

            # DETAILED DEBUG LOG
            logger.info(f"\n{'='*80}")
            logger.info(f"[BOOL_DEBUG] Processing: {name}")
            logger.info(f"[BOOL_DEBUG] Opening -> Wall: {_wall.name}")
            logger.info(f"[BOOL_DEBUG] Opening size (XY): {osx:.3f}m x {osy:.3f}m at ({ocx:.3f}, {ocy:.3f})")
            logger.info(f"[BOOL_DEBUG] Wall size (XY):    {sx:.3f}m x {sy:.3f}m at ({cx:.3f}, {cy:.3f})")
            logger.info(f"[BOOL_DEBUG] Wall bounds X: [{wa_x1:.3f}, {wa_x2:.3f}], Y: [{wa_y1:.3f}, {wa_y2:.3f}]")
            logger.info(f"[BOOL_DEBUG] Opening overlap: {overlap_len:.3f}m -> clamped to {new_len:.3f}m")
            logger.info(f"[BOOL_DEBUG] Wall thickness: {sy:.3f}m (H) / {sx:.3f}m (V) -> cut uses {new_thk:.3f}m")
            if not LEGACY_MODE:
                logger.info(f"[BOOL_DEBUG] Margins applied: length={margin_len:.4f}m, thickness={margin_thk:.4f}m")
            logger.info(f"[BOOL_DEBUG] Final cut dimensions: X={max(1e-6, dim_x):.3f}m, Y={max(1e-6, dim_y):.3f}m, Z={max(1e-6, z_h):.3f}m")
            logger.info(f"[BOOL_DEBUG] Cut position (XYZ): ({cut_cx:.3f}, {cut_cy:.3f}, {cut_cz:.3f})")
            logger.info(f"[BOOL_DEBUG] Z-range: {z0:.3f}m (sill) to {z1:.3f}m (head) = {z_h:.3f}m height")
            logger.info(f"{'='*80}\n")

            try:
                debug_data['openings'].append(
                    {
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
                        'vertical': {'z0': float(z0), 'z1': float(z1)},
                    }
                )
            except Exception:
                pass

            pre_v = len(_wall.data.vertices)
            pre_f = len(_wall.data.polygons)

            bool_mod = _wall.modifiers.new(name=f"Cut_{name}", type='BOOLEAN')
            bool_mod.operation = 'DIFFERENCE'
            try:
                bool_mod.solver = 'EXACT'
            except Exception:
                bool_mod.solver = 'FAST'
            bool_mod.object = cut
            for attr, val in (('use_hole_tolerant', True), ('use_self', False)):
                try:
                    setattr(bool_mod, attr, val)
                except Exception:
                    pass

            if APPLY_BOOLEANS:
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
                        try:
                            bpy.context.view_layer.update()
                        except Exception:
                            pass
                        bpy.ops.object.modifier_apply(modifier=fb.name)
                        logger.info(f"Boolean FAST applied on {_wall.name}")
                    except Exception as e:
                        logger.error(f"FAST boolean failed on {_wall.name}: {e}")
            else:
                try:
                    cut.hide_set(True)
                    cut.hide_render = True
                except Exception:
                    pass

            # If we applied booleans, we can safely remove cutter objects.
            if APPLY_BOOLEANS:
                try:
                    coll_openings.objects.unlink(cut)
                except Exception:
                    pass
                try:
                    bpy.data.objects.remove(cut, do_unlink=True)
                except Exception:
                    pass

            if use_opening_overlays:
                try:
                    overlay_name = f"ovr_{name}"
                    bpy.ops.mesh.primitive_plane_add(size=1.0, location=(cut_cx, cut_cy, wall_h + 0.01))
                    ovr = bpy.context.active_object
                    ovr.name = overlay_name
                    ovr.scale = (max(1e-6, dim_x * 0.5), max(1e-6, dim_y * 0.5), 1.0)
                    try:
                        ovr.show_in_front = True
                    except Exception:
                        pass
                    try:
                        ovr.display_type = 'SOLID'
                    except Exception:
                        pass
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
                            emis.inputs['Color'].default_value = (
                                (1.0, 0.2, 0.2, 1.0) if is_door else (0.1, 0.6, 1.0, 1.0)
                            )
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
                    ovr.hide_render = False
                    try:
                        ovr.hide_set(False)
                    except Exception:
                        pass
                    try:
                        target_coll = coll_doors if is_door else coll_windows
                        if ovr.name not in target_coll.objects:
                            target_coll.objects.link(ovr)
                    except Exception:
                        pass
                except Exception as _e:
                    logger.debug(f"Overlay creation failed for {name}: {_e}")

            if CREATE_PLAN_GAP:
                try:
                    notch_h = 0.05
                    notch = make_box(
                        f"plan_gap_{name}",
                        cut_cx,
                        cut_cy,
                        max(1e-6, dim_x),
                        max(1e-6, dim_y),
                        notch_h,
                    )
                    notch.location.z = wall_h - notch_h * 0.5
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
                    try:
                        bpy.data.objects.remove(notch, do_unlink=True)
                    except Exception:
                        pass
                except Exception as _e:
                    logger.debug(f"Plan gap creation failed for {name}: {_e}")

        try:
            post_faces = len(_wall.data.polygons)
            if post_faces == 0:
                logger.warning(f"Wall {_wall.name} lost all faces after booleans; restoring backup")
                if _wall_backup_mesh is not None:
                    _wall.data = _wall_backup_mesh
                    _wall_backup_mesh = None
            else:
                _, _, post_sx, post_sy = center_size_xy(_wall)
                pre_area = max(1e-6, sx * sy)
                post_area = max(0.0, post_sx * post_sy)
                if post_area < min(0.01, pre_area * 0.2):
                    logger.warning(
                        f"Wall {_wall.name} collapsed after booleans (area {post_area:.4f} vs {pre_area:.4f}); restoring backup"
                    )
                    if _wall_backup_mesh is not None:
                        _wall.data = _wall_backup_mesh
                        _wall_backup_mesh = None
                else:
                    if _wall_backup_mesh is not None:
                        try:
                            bpy.data.meshes.remove(_wall_backup_mesh)
                        except Exception:
                            pass
        except Exception as _e:
            logger.debug(f"Post-boolean validation failed for {_wall.name}: {_e}")

    try:
        assigned = assigned_names
        for op in opening_objs:
            if op.name in assigned:
                continue
            ocx, ocy, osx, osy = center_size_xy(op)
            k = 'door' if op.name.startswith('door_opening_') else 'window'
            open_id = op.name.split('_', 2)[-1]
            debug_data['openings'].append(
                {
                    'opening_name': op.name,
                    'type': k,
                    'open_id': open_id,
                    'assigned_wall': None,
                    'opening_center': [float(ocx), float(ocy)],
                    'opening_size': [float(osx), float(osy)],
                    'unassigned': True,
                }
            )
            try:
                target_coll = coll_doors if k == 'door' else coll_windows
                for _obj in list(target_coll.objects):
                    try:
                        if str(_obj.get('open_id', '')) == str(open_id):
                            _obj.hide_set(True)
                            try:
                                _obj.hide_viewport = True
                            except Exception:
                                pass
                            _obj.hide_render = True
                            _obj.hide_select = True
                            break
                    except Exception:
                        continue
            except Exception:
                pass
    except Exception:
        pass

    for op in opening_objs:
        op.hide_set(True)
        op.hide_render = True
