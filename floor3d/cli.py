import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path


def get_arg_parser(*, script_path: Path):
    parser = argparse.ArgumentParser(
        description="Build a 3D Blender scene from a combined floor SVG (walls/doors/windows)"
    )
    script_dir = script_path.resolve().parent
    project_root = script_dir.parent
    default_svg = project_root / "combined_snapped.svg"
    default_out = project_root / "floorplan.blend"
    parser.add_argument(
        "--svg",
        default=str(default_svg),
        help=f"Path to combined_snapped.svg (default: {default_svg})",
    )
    parser.add_argument(
        "--out",
        default=str(default_out),
        help=f"Path to output .blend file (default: {default_out})",
    )
    parser.add_argument(
        "--wall_h", type=float, default=3.0, help="Wall height in meters (default: 3.0)"
    )
    parser.add_argument(
        "--wall_scale",
        type=float,
        default=1.0,
        help="Wall height scale factor (1.0 = default smart height)",
    )
    parser.add_argument(
        "--px_to_m", type=float, default=0.01, help="Meters per SVG pixel (default: 0.01)"
    )
    parser.add_argument(
        "--xy_scale",
        type=float,
        default=1.0,
        help="Scale floorplan in X/Y (spaciousness). 1.0 = original.",
    )
    parser.add_argument(
        "--door_depth",
        type=float,
        default=0.02,
        help="Extra depth for door cutting solids (default: 0.02)",
    )
    parser.add_argument(
        "--window_depth",
        type=float,
        default=0.02,
        help="Extra depth for window cutting solids (default: 0.02)",
    )
    parser.add_argument(
        "--door_height",
        type=float,
        default=2.1,
        help="Door opening height in meters (default: 2.1)",
    )
    parser.add_argument(
        "--window_sill",
        type=float,
        default=1.0,
        help="Window sill height from floor in meters (default: 1.0)",
    )
    parser.add_argument(
        "--window_head",
        type=float,
        default=2.1,
        help="Window head height from floor in meters (default: 2.1)",
    )
    parser.add_argument("--cinematic", type=int, default=0, help="Enable cinematic preset (1=yes)")
    parser.add_argument(
        "--hdri",
        type=str,
        default="",
        help="Path to HDRI .hdr/.exr for environment lighting",
    )
    parser.add_argument(
        "--sun_angle",
        type=float,
        default=0.8,
        help="Sun angular size in degrees (soft shadows)",
    )
    parser.add_argument(
        "--dof_fstop",
        type=float,
        default=4.0,
        help="F-Stop for isometric camera depth of field",
    )
    parser.add_argument(
        "--volumetric", type=int, default=0, help="Enable subtle world volume (1=yes)"
    )
    parser.add_argument(
        "--samples", type=int, default=1024, help="Cycles samples when cinematic preset is on"
    )
    parser.add_argument(
        "--materials_dir",
        type=str,
        default="",
        help="Root folder containing PBR materials subfolders (e.g., floor/, wall/, door/, windowframe/)",
    )
    parser.add_argument(
        "--mat_style",
        type=str,
        default="modern",
        help="Fallback style when PBR textures are not provided: modern|warm|scandi|dark",
    )
    parser.add_argument(
        "--floor_color",
        type=str,
        default="",
        help="Custom floor color as R,G,B values (0-1 range)",
    )
    parser.add_argument(
        "--wall_color",
        type=str,
        default="",
        help="Custom wall color as R,G,B values (0-1 range)",
    )
    parser.add_argument(
        "--walkthrough",
        type=int,
        default=0,
        help="Also render a short 3s walkthrough video (1=yes). Default 0 (stills only)",
    )
    parser.add_argument(
        "--glb", type=str, default="", help="Optional path to export a GLB/glTF file for web preview"
    )
    return parser


def run_outside_blender(*, argv=None, script_path: Path):
    parser = get_arg_parser(script_path=script_path)
    if argv is None:
        argv = sys.argv[1:]
    args = parser.parse_args(argv)

    print("\n[info] Running outside of Blender, launching Blender...")

    script_path = script_path.resolve()
    project_root = script_path.parents[1]

    svg_path = Path(args.svg).resolve()
    out_path = Path(args.out).resolve()
    glb_path = Path(args.glb).resolve() if getattr(args, "glb", "") else None

    blender_exe = None

    program_files = os.environ.get("ProgramFiles", "C:\\Program Files")
    program_files_x86 = os.environ.get("ProgramFiles(x86)", "C:\\Program Files (x86)")

    blender_paths = [
        Path(program_files) / "Blender Foundation" / "Blender 4.5" / "blender.exe",
        Path(program_files) / "Blender Foundation" / "Blender 4.4" / "blender.exe",
        Path(program_files) / "Blender Foundation" / "Blender 4.0" / "blender.exe",
        Path(program_files) / "Blender Foundation" / "Blender" / "blender.exe",
        Path(program_files_x86) / "Blender Foundation" / "Blender 4.5" / "blender.exe",
        Path(program_files_x86) / "Blender Foundation" / "Blender 4.4" / "blender.exe",
        Path(program_files_x86) / "Blender Foundation" / "Blender 4.0" / "blender.exe",
        Path(program_files_x86) / "Blender Foundation" / "Blender" / "blender.exe",
    ]

    blender_in_path = shutil.which("blender")
    if blender_in_path:
        blender_paths.insert(0, Path(blender_in_path))

    if "BLENDER_EXE" in os.environ:
        blender_paths.insert(0, Path(os.environ["BLENDER_EXE"]))

    for path in blender_paths:
        if path.exists():
            blender_exe = path
            break

    if not blender_exe:
        print("\n[error] Could not find Blender installation. Please do one of the following:")
        print("1. Install Blender from https://www.blender.org/download/")
        print("2. Add Blender to your system PATH")
        print("3. Set the BLENDER_EXE environment variable to point to your Blender executable")
        print("\nExample (Command Prompt):")
        print('  setx BLENDER_EXE "C:\\Program Files\\Blender Foundation\\Blender 4.5\\blender.exe"')
        print("\nExample (PowerShell):")
        print(
            '  [System.Environment]::SetEnvironmentVariable("BLENDER_EXE", "C:\\Program Files\\Blender Foundation\\Blender 4.5\\blender.exe", [System.EnvironmentVariableTarget]::User)'
        )
        return 1

    print(f"[info] Found Blender at: {blender_exe}")

    materials_default = project_root / "assets" / "materials"
    if not materials_default.exists():
        alt = project_root / "materials"
        if alt.exists():
            materials_default = alt

    cmd = [
        str(blender_exe),
        "--background",
        "--python",
        str(script_path),
        "--",
        "--svg",
        str(svg_path),
        "--out",
        str(out_path),
        "--wall_h",
        str(args.wall_h),
        "--wall_scale",
        str(getattr(args, "wall_scale", 1.0)),
        "--px_to_m",
        str(args.px_to_m),
        "--xy_scale",
        str(getattr(args, "xy_scale", 1.0)),
        "--door_depth",
        str(args.door_depth),
        "--window_depth",
        str(args.window_depth),
        "--door_height",
        str(args.door_height),
        "--window_sill",
        str(args.window_sill),
        "--window_head",
        str(args.window_head),
        "--cinematic",
        str(int(bool(args.cinematic))),
        "--samples",
        str(args.samples),
        "--volumetric",
        str(int(bool(args.volumetric))),
        "--sun_angle",
        str(args.sun_angle),
        "--dof_fstop",
        str(args.dof_fstop),
        "--materials_dir",
        str(args.materials_dir or (materials_default if materials_default.exists() else "")),
        "--mat_style",
        str(args.mat_style),
        "--floor_color",
        str(getattr(args, "floor_color", "")),
        "--wall_color",
        str(getattr(args, "wall_color", "")),
        "--walkthrough",
        str(int(bool(args.walkthrough))),
    ]
    if glb_path:
        cmd.extend(["--glb", str(glb_path)])

    print("\n[info] Running command:")
    print(" " + " ".join(f'"{arg}"' if ' ' in str(arg) else str(arg) for arg in cmd))

    try:
        with subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding='utf-8',
            errors='replace',
            bufsize=1,
        ) as proc:
            for line in proc.stdout:
                if not line:
                    continue
                print(f"[blender] {line.rstrip()}")
            ret = proc.wait()
        if ret == 0:
            print(f"\n[info] Success! Output saved to: {out_path}")
            if glb_path:
                print(f"[info] glTF exported to: {glb_path}")
        else:
            print(f"\n[error] Blender failed with exit code {ret}")
        return ret
    except Exception as e:
        print(f"\n[error] Failed to run Blender: {e}")
        print("Please make sure Blender is properly installed and the path is correct.")
        return 1
