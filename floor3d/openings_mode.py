import os
from typing import Tuple


def resolve_openings_flags(
    *,
    default_cut_openings: bool,
    default_apply_booleans: bool,
    use_direct_openings: bool,
) -> Tuple[bool, bool]:
    """Resolve opening-cut behavior.

    Precedence matches existing blendercall.py behavior:
    1) CUT_OPENINGS / APPLY_BOOLEANS env overrides
    2) OPENINGS_MODE=visual|boolean override
    3) USE_DIRECT_OPENINGS forces both off

    Returns:
        (cut_openings, apply_booleans)
    """

    cut_openings = bool(default_cut_openings)
    apply_booleans = bool(default_apply_booleans)

    try:
        cut_openings = str(os.getenv("CUT_OPENINGS", cut_openings)).lower() in ("1", "true", "yes")
    except Exception:
        pass

    try:
        apply_booleans = str(os.getenv("APPLY_BOOLEANS", apply_booleans)).lower() in ("1", "true", "yes")
    except Exception:
        pass

    try:
        mode = str(os.getenv("OPENINGS_MODE", "")).strip().lower()
    except Exception:
        mode = ""

    if mode in ("visual", "v"):
        cut_openings = False
        apply_booleans = False
    elif mode in ("boolean", "bool", "b"):
        cut_openings = True
        apply_booleans = True

    if use_direct_openings:
        cut_openings = False
        apply_booleans = False

    return cut_openings, apply_booleans
