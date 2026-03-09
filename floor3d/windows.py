def create_windows(
    *,
    bpy,
    math,
    logger,
    windows,
    px_to_m: float,
    xy_scale: float,
    svg_height: float,
    wall_h: float,
    window_sill: float,
    window_head: float,
    window_default_len: float,
    open_length_margin: float,
    window_depth: float,
    wall_thickness_m: float,
    fit_gap_window: float,
    seat_sign_window: float,
    cinematic: bool,
    add_opening,
    place_asset_instance,
    coll_windows,
    coll_lights,
    ENABLE_DEBUG_GEOMETRY: bool,
    debug_coll,
):
    # FIX: Deduplicate windows by (x, y) position to prevent duplicates
    seen_positions = set()
    unique_windows = []
    for window in windows:
        try:
            x = float(window.get('x', 0)) if isinstance(window, dict) else float(window[0]) if hasattr(window, '__getitem__') else 0
            y = float(window.get('y', 0)) if isinstance(window, dict) else float(window[1]) if hasattr(window, '__getitem__') else 0
            pos_key = (round(x, 2), round(y, 2))
            if pos_key not in seen_positions:
                seen_positions.add(pos_key)
                unique_windows.append(window)
            else:
                logger.debug(f"Skipping duplicate window at ({x:.2f}, {y:.2f})")
        except Exception as e:
            logger.debug(f"Could not deduplicate window: {e}")
            unique_windows.append(window)
    
    logger.info(f"[WINDOW_DEDUP] Filtered {len(windows)} windows to {len(unique_windows)} unique windows")
    windows = unique_windows
    
    for i, window in enumerate(windows):
        try:
            logger.debug(f"Processing window {i}: {window}")

            x, y, w, h = 0, 0, 1.2, 1.0

            if isinstance(window, dict):
                x = float(window.get('x', 0))
                y = float(window.get('y', 0))
                w = float(window.get('w', window.get('width', 1.2)))
                h = float(window.get('h', window.get('height', 1.0)))
            elif hasattr(window, '__getitem__') and len(window) >= 2:
                x = float(window[0])
                y = float(window[1])
                if len(window) > 2:
                    w = float(window[2])
                if len(window) > 3:
                    h = float(window[3])
            else:
                logger.warning(f"Unexpected window format at index {i}: {window}")
                continue

            if w <= 0 or h <= 0:
                logger.warning(f"Invalid window dimensions at index {i}: {w}x{h}")
                continue

            x_world = (x + w / 2) * px_to_m * xy_scale
            y_world = (svg_height - (y + h / 2)) * px_to_m * xy_scale

            if abs(x_world) > 500.0 or abs(y_world) > 500.0:
                print(
                    f"[debug] Large window coords {i}: ({x_world:.2f}, {y_world:.2f}) from SVG ({x:.1f}, {y:.1f}) px_to_m={px_to_m:.6f}"
                )

            logger.info(
                f"Creating Window {i} at ({x_world:.3f}, {y_world:.3f}), size=({w*px_to_m:.3f}x{h*px_to_m:.3f})"
            )

            plan_len = max(w, h) * px_to_m * xy_scale
            base_len = max(plan_len, window_default_len)
            margin_x = 0.01
            visual_len = base_len + 2.0 * margin_x

            open_id = str(window.get('id', f"window_{i}")) if isinstance(window, dict) else f"window_{i}"
            rot_z = 0.0 if w >= h else math.pi * 0.5

            z_bottom_eff = float(window_sill)
            z_top_eff = float(window_head)
            opening_h_eff = max(0.20, z_top_eff - z_bottom_eff)
            try:
                ceiling_margin = 0.25
                if float(z_top_eff) > float(wall_h) - float(ceiling_margin):
                    z_bottom_eff = max(0.15, (float(wall_h) - opening_h_eff) * 0.5)
                    z_top_eff = z_bottom_eff + opening_h_eff
            except Exception:
                pass
            try:
                z_bottom_eff = max(0.05, min(float(wall_h) - 0.25, float(z_bottom_eff)))
                z_top_eff = max(z_bottom_eff + 0.20, min(float(wall_h) - 0.05, float(z_top_eff)))
            except Exception:
                pass

            _op = add_opening(
                window,
                "window_opening",
                z_bottom_eff,
                z_top_eff,
                plane_margin_x=open_length_margin,
                plane_margin_y=0.0,
                z_margin=window_depth,
            )
            # CRITICAL FIX: Keep x_world and y_world from original calculation!
            # The opening object is ONLY for boolean geometry
            z_bottom_use = float(z_bottom_eff)
            z_top_use = float(z_top_eff)
            if _op is not None:
                try:
                    z_bottom_use = float(_op.get('z_bottom', z_bottom_eff))
                    z_top_use = float(_op.get('z_top', z_top_eff))
                except Exception:
                    z_bottom_use = float(z_bottom_eff)
                    z_top_use = float(z_top_eff)

            window_height_m = max(0.01, float(z_top_use) - float(z_bottom_use))

            desired_len = max(plan_len, window_default_len)
            desired_thk = max(0.01, wall_thickness_m - 2.0 * fit_gap_window)
            desired_h = max(0.1, window_height_m)
            try:
                _seat_off = max(0.0, 0.5 * (float(wall_thickness_m) - float(desired_thk))) * float(seat_sign_window)
            except Exception:
                _seat_off = 0.0

            window_obj = place_asset_instance(
                'window',
                name=f"Window_{i:03d}",
                target_xy=(x_world, y_world),
                z_bottom=z_bottom_use,
                desired_len=desired_len,
                desired_thickness=desired_thk,
                desired_height=desired_h,
                rot_z=rot_z,
                open_id=open_id,
                seat_offset=_seat_off,
                z_align='bottom',
            )
            if window_obj is not None:
                try:
                    coll_windows.objects.link(window_obj)
                except Exception:
                    pass

            try:
                fill_data = bpy.data.lights.new(name=f"WinFill_{i:03d}", type='AREA')
                fill_data.shape = 'RECTANGLE'
                fill_data.energy = 3500.0 if cinematic else 1200.0
                fill_obj = bpy.data.objects.new(name=f"WinFill_{i:03d}", object_data=fill_data)
                coll_lights.objects.link(fill_obj)
                fill_obj.location = (x_world, y_world, max(window_head + 0.2, wall_h * 0.8))
                try:
                    fill_data.size = max(1.0, visual_len)
                    fill_data.size_y = 0.35
                except Exception:
                    pass
                fill_obj.rotation_euler = (math.radians(90), 0, 0)
                try:
                    fill_obj.hide_viewport = False
                except Exception:
                    pass
            except Exception:
                pass

            if window_obj is not None:
                try:
                    window_obj.hide_set(False)
                    window_obj.hide_viewport = False
                    window_obj.hide_render = False
                    window_obj.hide_select = False
                except Exception:
                    pass

            if ENABLE_DEBUG_GEOMETRY:
                bpy.ops.object.text_add(location=(x_world, y_world, wall_h + 0.1))
                text_obj = bpy.context.active_object
                text_obj.name = f"window_label_{i}"
                text_obj.data.body = f"W{i}"
                text_obj.data.size = 0.1
                text_obj.data.align_x = 'CENTER'
                text_obj.rotation_euler = (1.5708, 0, 1.5708)
                text_obj.scale = (0.4, 0.4, 0.4)
                try:
                    text_obj.show_in_front = True
                except Exception:
                    pass
                debug_material = bpy.data.materials.get("DebugMaterial")
                if debug_material:
                    text_obj.data.materials.append(debug_material)

        except Exception as e:
            logger.error(f"Failed to create window {i}: {str(e)}")
            import traceback

            logger.error(traceback.format_exc())
