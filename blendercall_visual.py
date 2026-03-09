import os
import sys

# Force visual-only openings mode
os.environ["OPENINGS_MODE"] = "visual"

from blendercall import main, run_outside_blender, BLENDER_AVAILABLE  # noqa: E402


if __name__ == "__main__":
    if not BLENDER_AVAILABLE:
        sys.exit(run_outside_blender(sys.argv[1:]) or 0)
    else:
        sys.exit(main() or 0)
