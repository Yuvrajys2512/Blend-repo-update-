import sys
import subprocess
from pathlib import Path

# Act exactly like the streamlit run_blendercall does
SCRIPT_DIR = Path(r"c:\shared\Reconsstructions\belnd repo")
# Test parameters
if len(sys.argv) > 1:
    svg_path = Path(sys.argv[1])
else:
    svg_path = SCRIPT_DIR / "samples" / "sample_2.svg"
output_path = SCRIPT_DIR / "samples" / "test_out_stream.blend"
BLENDERCALL_PATH = SCRIPT_DIR / "blendercall.py"
BLENDER_EXE = r"C:\Program Files\Blender Foundation\Blender 5.0\blender.exe"

options = {
    "wall_height": 3.0,
    "px_to_m": 0.015,
    "door_height": 2.1,
    "window_sill": 1.0,
    "window_head": 2.1,
    "cinematic": False,
    "samples": 128
}

cmd = [
    str(BLENDER_EXE),
    "--background",
    "--python", str(BLENDERCALL_PATH),
    "--",
    "--svg", str(svg_path),
    "--out", str(output_path),
    "--wall_h", str(options.get("wall_height", 3.0)),
    "--px_to_m", str(options.get("px_to_m", 0.01)),
    "--door_height", str(options.get("door_height", 2.1)),
    "--window_sill", str(options.get("window_sill", 1.0)),
    "--window_head", str(options.get("window_head", 2.1)),
    "--cinematic", str(1 if options.get("cinematic", False) else 0),
    "--samples", str(options.get("samples", 128)),
]

print("Running command:", " ".join(cmd))

result = subprocess.run(
    cmd,
    capture_output=True,
    text=True,
    encoding='utf-8',
    errors='replace'
)

print(f"Return code: {result.returncode}")
print(f"Stdout:\n{result.stdout}")
if result.stderr:
    print(f"Stderr:\n{result.stderr}")
