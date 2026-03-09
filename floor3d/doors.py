def create_doors(
    *,
    bpy,
    math,
    logger,
    doors,
    px_to_m: float,
    xy_scale: float,
    svg_height: float,
    wall_h: float,
    door_default_len: float,
    open_length_margin: float,
    door_depth: float,
    door_height: float,
    wall_thickness_m: float,
    add_opening,
    place_asset_instance,
    coll_doors,
    ENABLE_DEBUG_GEOMETRY: bool,
    debug_coll,
    debug_data=None,
    DOOR_DEBUG: bool = False,
):
    # FIX: Deduplicate doors by (x, y) position to prevent 5 identical doors in one place
    seen_positions = set()
    unique_doors = []
    for door in doors:
        try:
            x = float(door.get('x', 0)) if isinstance(door, dict) else float(door[0]) if hasattr(door, '__getitem__') else 0
            y = float(door.get('y', 0)) if isinstance(door, dict) else float(door[1]) if hasattr(door, '__getitem__') else 0
            pos_key = (round(x, 2), round(y, 2))
            if pos_key not in seen_positions:
                seen_positions.add(pos_key)
                unique_doors.append(door)
            else:
                logger.debug(f"Skipping duplicate door at ({x:.2f}, {y:.2f})")
        except Exception as e:
            logger.debug(f"Could not deduplicate door: {e}")
            unique_doors.append(door)
    
    logger.info(f"[DOOR_DEDUP] Filtered {len(doors)} doors to {len(unique_doors)} unique doors")
    doors = unique_doors
    
    for i, door in enumerate(doors):
        try:
            logger.debug(f"Processing door {i}: {door}")

            if DOOR_DEBUG and isinstance(debug_data, dict):
                debug_data.setdefault('doors', [])

            x, y, w, h = 0, 0, 0.9, 2.1

            if isinstance(door, dict):
                x = float(door.get('x', 0))
                y = float(door.get('y', 0))
                w = float(door.get('w', door.get('width', 0.9)))
                h = float(door.get('h', door.get('height', 2.1)))
            elif hasattr(door, '__getitem__') and len(door) >= 2:
                x = float(door[0])
                y = float(door[1])
                if len(door) > 2:
                    w = float(door[2])
                if len(door) > 3:
                    h = float(door[3])
            else:
                logger.warning(f"Unexpected door format at index {i}: {door}")
                continue

            if w <= 0 or h <= 0:
                logger.warning(f"Invalid door dimensions at index {i}: {w}x{h}")
                continue

            x_world = (x + w / 2) * px_to_m * xy_scale
            y_world = (svg_height - (y + h / 2)) * px_to_m * xy_scale

            if abs(x_world) > 500.0 or abs(y_world) > 500.0:
                print(
                    f"[debug] Large door coords {i}: ({x_world:.2f}, {y_world:.2f}) from SVG ({x:.1f}, {y:.1f}) px_to_m={px_to_m:.6f}"
                )

            logger.info(
                f"Creating Door {i} at ({x_world:.3f}, {y_world:.3f}), size=({w*px_to_m:.3f}x{h*px_to_m:.3f})"
            )

            if DOOR_DEBUG and isinstance(debug_data, dict):
                try:
                    debug_data['doors'].append(
                        {
                            'index': int(i),
                            'svg': {
                                'id': str(door.get('id')) if isinstance(door, dict) else None,
                                'x': float(x),
                                'y': float(y),
                                'w': float(w),
                                'h': float(h),
                            },
                            'params': {
                                'px_to_m': float(px_to_m),
                                'xy_scale': float(xy_scale),
                                'svg_height': float(svg_height),
                                'door_height': float(door_height),
                                'door_depth': float(door_depth),
                                'open_length_margin': float(open_length_margin),
                                'wall_thickness_m': float(wall_thickness_m),
                            },
                            'world_before_opening': [float(x_world), float(y_world)],
                        }
                    )
                except Exception:
                    pass

            plan_len = max(w, h) * px_to_m * xy_scale
            base_len = max(plan_len, door_default_len)
            margin_x = 0.01
            visual_len = base_len + 2.0 * margin_x
            _ = visual_len

            open_id = str(door.get('id', f"door_{i}")) if isinstance(door, dict) else f"door_{i}"
            rot_z = 0.0 if w >= h else math.pi * 0.5

            # FIX: Create opening geometry for boolean cuts ONLY
            # Do NOT use the opening object's location to position the door
            _op = add_opening(
                door,
                "door_opening",
                0.0,
                door_height,
                plane_margin_x=open_length_margin,
                plane_margin_y=0.0,
                z_margin=door_depth,
            )
            # CRITICAL: Keep x_world and y_world from the original calculation!
            # The opening object is ONLY for boolean geometry, NOT for positioning

            if DOOR_DEBUG and isinstance(debug_data, dict):
                try:
                    debug_data['doors'][-1]['opening_obj'] = {
                        'created': bool(_op is not None),
                        'name': getattr(_op, 'name', None) if _op is not None else None,
                        'location': [float(getattr(_op.location, 'x', x_world)), float(getattr(_op.location, 'y', y_world))] if _op is not None else [float(x_world), float(y_world)],
                    }
                    debug_data['doors'][-1]['world_after_opening'] = [float(x_world), float(y_world)]
                except Exception:
                    pass

            desired_len = max(plan_len, door_default_len)
            desired_thk = max(0.01, wall_thickness_m + 0.002)
            desired_h = max(0.1, door_height)
            _seat_off = 0.0
            door_obj = place_asset_instance(
                'door',
                name=f"Door_{i:03d}",
                target_xy=(x_world, y_world),
                z_bottom=0.0,
                desired_len=desired_len,
                desired_thickness=desired_thk,
                desired_height=desired_h,
                rot_z=rot_z,
                open_id=open_id,
                seat_offset=_seat_off,
                z_align='bottom',
            )

            if DOOR_DEBUG and isinstance(debug_data, dict):
                try:
                    debug_data['doors'][-1]['asset'] = {
                        'created': bool(door_obj is not None),
                        'name': getattr(door_obj, 'name', None) if door_obj is not None else None,
                        'rot_z': float(rot_z),
                        'desired_len': float(desired_len),
                        'desired_thickness': float(desired_thk),
                        'desired_height': float(desired_h),
                    }
                except Exception:
                    pass
            if door_obj is not None:
                try:
                    coll_doors.objects.link(door_obj)
                except Exception:
                    pass

            if ENABLE_DEBUG_GEOMETRY:
                bpy.ops.object.text_add(location=(x_world, y_world, wall_h + 0.1))
                text_obj = bpy.context.active_object
                text_obj.name = f"door_label_{i}"
                text_obj.data.body = f"D{i}"
                text_obj.data.size = 0.1
                text_obj.data.align_x = 'CENTER'
                text_obj.rotation_euler = (1.5708, 0, 1.5708)
                text_obj.scale = (0.5, 0.5, 0.5)
                try:
                    text_obj.show_in_front = True
                except Exception:
                    pass
                try:
                    debug_coll.objects.link(text_obj)
                except Exception:
                    pass
                debug_material = bpy.data.materials.get("DebugMaterial")
                if debug_material:
                    text_obj.data.materials.append(debug_material)

        except Exception as e:
            if DOOR_DEBUG and isinstance(debug_data, dict):
                try:
                    debug_data.setdefault('doors', [])
                    debug_data['doors'].append({'index': int(i), 'error': str(e)})
                except Exception:
                    pass
            logger.error(f"Failed to create door {i}: {str(e)}")
            import traceback

            logger.error(traceback.format_exc())
