"""
SVG to 3D Converter - Standalone Streamlit App
================================================
A debugging-friendly tool for converting floor plan SVGs to Blender 3D models.

Run with: streamlit run svg_to_3d_app.py
"""

import streamlit as st
import xml.etree.ElementTree as ET
import subprocess
import sys
import os
import json
import tempfile
import shutil
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Tuple, Optional, Any
from dotenv import load_dotenv

# ============================================================================
# CONFIGURATION
# ============================================================================

SCRIPT_DIR = Path(__file__).resolve().parent
BLENDERCALL_PATH = SCRIPT_DIR / "blendercall.py"
FLOOR3D_CLI_PATH = SCRIPT_DIR / "floor3d" / "cli.py"

# Load environment variables from .env file if present
load_dotenv(dotenv_path=SCRIPT_DIR / '.env', override=True)

# Try to find Blender
def find_blender() -> Optional[Path]:
    """Find Blender installation."""
    
    # Reload env vars inside function to ensure Streamlit runs pick it up
    env_path = SCRIPT_DIR / '.env'
    load_dotenv(dotenv_path=env_path, override=True)
    
    # Check environment variable first
    if "BLENDER_EXE" in os.environ:
        path = Path(os.environ["BLENDER_EXE"])
        if path.exists():
            return path
    
    # Check PATH
    blender_in_path = shutil.which("blender")
    if blender_in_path:
        return Path(blender_in_path)
    
    # Check common Windows locations
    program_files = os.environ.get('ProgramFiles', 'C:\\Program Files')
    for version in ["5.0", "4.5", "4.4", "4.3", "4.2", "4.1", "4.0", "3.6"]:
        path = Path(program_files) / "Blender Foundation" / f"Blender {version}" / "blender.exe"
        if path.exists():
            return path
    
    return None

BLENDER_EXE = find_blender()

# ============================================================================
# SVG VALIDATION FUNCTIONS
# ============================================================================

class SVGValidator:
    """Validates and analyzes SVG files for 3D conversion."""
    
    REQUIRED_GROUPS = ["wall"]
    OPTIONAL_GROUPS = ["door", "window", "furniture"]
    
    def __init__(self):
        self.errors: List[Dict] = []
        self.warnings: List[Dict] = []
        self.info: List[Dict] = []
        self.svg_data: Dict = {}
    
    def validate(self, svg_content: str) -> bool:
        """Validate SVG content and return True if valid."""
        self.errors = []
        self.warnings = []
        self.info = []
        self.svg_data = {}
        
        # Step 1: Parse XML
        try:
            root = ET.fromstring(svg_content)
            self.info.append({
                "step": "XML Parsing",
                "status": "✅ Success",
                "detail": "SVG is valid XML"
            })
        except ET.ParseError as e:
            self.errors.append({
                "step": "XML Parsing",
                "status": "❌ Failed",
                "detail": f"Invalid XML: {str(e)}",
                "fix": "Check for unclosed tags, invalid characters, or malformed attributes"
            })
            return False
        
        # Step 2: Check SVG root element
        if not root.tag.endswith('svg'):
            self.errors.append({
                "step": "SVG Check",
                "status": "❌ Failed",
                "detail": f"Root element is '{root.tag}', expected 'svg'",
                "fix": "Wrap content in <svg> tags"
            })
            return False
        
        self.info.append({
            "step": "SVG Root",
            "status": "✅ Valid",
            "detail": "Root element is <svg>"
        })
        
        # Step 3: Check dimensions
        self._check_dimensions(root)
        
        # Step 4: Find and validate groups
        groups_found = self._find_groups(root)
        
        # Step 5: Check for required groups
        wall_groups = []
        for group in self.REQUIRED_GROUPS:
             if group in groups_found:
                 wall_groups.extend(groups_found[group])
                 
        if not wall_groups and len(groups_found) == 0:
            self.warnings.append({
                "step": "Content",
                "status": "⚠️ Missing Groups",
                "detail": "No parseable elements found in known groups",
                "fix": "Ensure your SVG has groups with id containing 'wall', 'door', or 'window' and contains <rect>, <path>, or <polygon> elements."
            })
        
        self.svg_data = groups_found
        
        # Never block the user from trying unless it's literally not an SVG.
        return len(self.errors) == 0
    
    def _check_dimensions(self, root: ET.Element):
        """Check SVG dimensions."""
        width = root.attrib.get("width")
        height = root.attrib.get("height")
        viewbox = root.attrib.get("viewBox")
        
        if width and height:
            self.info.append({
                "step": "Dimensions",
                "status": "✅ Found",
                "detail": f"Width: {width}, Height: {height}"
            })
        elif viewbox:
            self.info.append({
                "step": "Dimensions",
                "status": "✅ ViewBox",
                "detail": f"ViewBox: {viewbox}"
            })
        else:
            self.warnings.append({
                "step": "Dimensions",
                "status": "⚠️ Missing",
                "detail": "No width/height or viewBox - dimensions will be calculated from content",
                "fix": "Add width='1920' height='1080' or viewBox='0 0 1920 1080'"
            })
    
    def _find_groups(self, root: ET.Element) -> Dict[str, List[Dict]]:
        """Find all element groups in SVG."""
        groups = {}
        
        # Find all groups
        for group in root.iter():
            tag_name = group.tag.split('}')[-1] if '}' in group.tag else group.tag
            if tag_name == 'g':
                group_id = group.get('id', '').lower()
                
                for known_group in self.REQUIRED_GROUPS + self.OPTIONAL_GROUPS:
                    if known_group in group_id:
                        elements = self._parse_elements(group, known_group)
                        groups[known_group] = elements
                        
                        if len(elements) > 0:
                            self.info.append({
                                "step": f"{known_group.title()} Group",
                                "status": "✅ Found",
                                "detail": f"{len(elements)} elements"
                            })
                        else:
                            self.warnings.append({
                                "step": f"{known_group.title()} Group",
                                "status": "⚠️ Empty",
                                "detail": f"Group exists but has no supported elements (rect, path, polygon, circle)"
                            })
        
        return groups
    
    def _parse_elements(self, group: ET.Element, group_type: str) -> List[Dict]:
        """Parse elements from a group (rects, paths, polygons)."""
        elements = []
        
        for el in group.iter():
            tag_name = el.tag.split('}')[-1] if '}' in el.tag else el.tag
            if tag_name in ['rect', 'path', 'polygon', 'circle']:
                try:
                    el_data = {
                        "id": el.get("id", f"{group_type}_unknown"),
                        "type": tag_name,
                        "data-type": el.get("data-type", ""),
                        "data-score": el.get("data-score", ""),
                        "fill": el.get("fill", "")
                    }
                    
                    if tag_name == 'rect':
                        el_data["x"] = float(el.get("x", 0))
                        el_data["y"] = float(el.get("y", 0))
                        el_data["width"] = float(el.get("width", 0))
                        el_data["height"] = float(el.get("height", 0))
                        
                        if el_data["width"] <= 0 or el_data["height"] <= 0:
                            self.warnings.append({
                                "step": f"Element Validation",
                                "status": "⚠️ Invalid",
                                "detail": f"{el_data['id']}: Zero or negative dimensions ({el_data['width']}x{el_data['height']})"
                            })
                            continue
                    
                    elements.append(el_data)
                    
                except (ValueError, TypeError) as e:
                    self.warnings.append({
                        "step": "Element Parsing",
                        "status": "⚠️ Error",
                        "detail": f"Could not parse element: {str(e)}"
                    })
        
        return elements


# ============================================================================
# 3D CONVERSION FUNCTIONS
# ============================================================================

def run_blendercall(svg_path: Path, output_path: Path, options: Dict) -> Tuple[bool, str, str]:
    """Run blendercall.py and return (success, stdout, stderr)."""
    
    if not BLENDER_EXE:
        return False, "", "Blender not found! Please install Blender or set BLENDER_EXE environment variable."
    
    if not BLENDERCALL_PATH.exists():
        return False, "", f"blendercall.py not found at {BLENDERCALL_PATH}"
    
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
    
    if options.get("floor_color"):
        cmd.extend(["--floor_color", options["floor_color"]])
    if options.get("wall_color"):
        cmd.extend(["--wall_color", options["wall_color"]])
    
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=600  # 10 minute timeout
        )
        
        return result.returncode == 0, result.stdout, result.stderr
        
    except subprocess.TimeoutExpired:
        return False, "", "Conversion timed out after 10 minutes"
    except Exception as e:
        return False, "", f"Error running blendercall: {str(e)}"


def run_floor3d(svg_path: Path, output_path: Path, options: Dict) -> Tuple[bool, str, str]:
    """Run floor3d/cli.py and return (success, stdout, stderr)."""
    
    if not BLENDER_EXE:
        return False, "", "Blender not found!"
    
    if not FLOOR3D_CLI_PATH.exists():
        return False, "", f"floor3d/cli.py not found at {FLOOR3D_CLI_PATH}"
    
    # floor3d cli needs these arguments
    cmd = [
        sys.executable, str(FLOOR3D_CLI_PATH),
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
    
    # Add optional args if present in CLI (checking floor3d/cli.py structure)
    if options.get("floor_color"):
        cmd.extend(["--floor_color", options["floor_color"]])
    if options.get("wall_color"):
        cmd.extend(["--wall_color", options["wall_color"]])

    # Set BLENDER_EXE for the CLI
    env = os.environ.copy()
    env["BLENDER_EXE"] = str(BLENDER_EXE)
    
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            env=env,
            timeout=1200  # 20 minute timeout for advanced pipeline
        )
        
        return result.returncode == 0, result.stdout, result.stderr
        
    except subprocess.TimeoutExpired:
        return False, "", "Advanced conversion timed out after 20 minutes"
    except Exception as e:
        return False, "", f"Error running advanced pipeline: {str(e)}"


# ============================================================================
# STREAMLIT UI
# ============================================================================

def main():
    st.set_page_config(
        page_title="SVG to 3D Converter",
        page_icon="🏠",
        layout="wide",
        initial_sidebar_state="expanded"
    )
    
    # Custom CSS
    st.markdown("""
    <style>
    .main-header {
        font-size: 2.5rem;
        font-weight: bold;
        color: #1f77b4;
        text-align: center;
        margin-bottom: 2rem;
    }
    .status-box {
        padding: 1rem;
        border-radius: 8px;
        margin: 0.5rem 0;
    }
    .error-box {
        background-color: #fee2e2;
        border-left: 4px solid #ef4444;
    }
    .warning-box {
        background-color: #fef3c7;
        border-left: 4px solid #f59e0b;
    }
    .success-box {
        background-color: #d1fae5;
        border-left: 4px solid #10b981;
    }
    .info-box {
        background-color: #dbeafe;
        border-left: 4px solid #3b82f6;
    }
    .debug-section {
        background-color: #f8fafc;
        padding: 1rem;
        border-radius: 8px;
        border: 1px solid #e2e8f0;
        font-family: monospace;
        font-size: 0.85rem;
    }
    </style>
    """, unsafe_allow_html=True)
    
    st.markdown('<h1 class="main-header">🏠 SVG to 3D Converter</h1>', unsafe_allow_html=True)
    st.markdown("Convert floor plan SVGs to Blender 3D models with full debugging")
    
    # Sidebar - Configuration
    with st.sidebar:
        st.header("⚙️ Configuration")
        
        # Blender Status
        if BLENDER_EXE:
            st.success(f"✅ Blender found: {BLENDER_EXE.name}")
        else:
            st.error("❌ Blender not found!")
            st.info("Set BLENDER_EXE environment variable or install Blender")
        
        st.divider()
        
        # Conversion Options
        st.subheader("3D Options")
        wall_height = st.slider("Wall Height (m)", 2.0, 5.0, 3.0, 0.1)
        px_to_m = st.number_input("Pixels to Meters", 0.001, 0.1, 0.01, format="%.3f")
        door_height = st.slider("Door Height (m)", 1.5, 2.5, 2.1, 0.1)
        window_sill = st.slider("Window Sill (m)", 0.5, 1.5, 1.0, 0.1)
        window_head = st.slider("Window Head (m)", 1.5, 2.5, 2.1, 0.1)
        
        st.divider()
        
        st.subheader("🎨 Colors")
        use_custom_colors = st.checkbox("Use Custom Colors")
        floor_color = ""
        wall_color = ""
        if use_custom_colors:
            floor_col = st.color_picker("Floor Color", "#3D3832")
            wall_col = st.color_picker("Wall Color", "#F5F2F0")
            # Convert hex to RGB (0-1 range)
            floor_color = f"{int(floor_col[1:3], 16)/255:.3f},{int(floor_col[3:5], 16)/255:.3f},{int(floor_col[5:7], 16)/255:.3f}"
            wall_color = f"{int(wall_col[1:3], 16)/255:.3f},{int(wall_col[3:5], 16)/255:.3f},{int(wall_col[5:7], 16)/255:.3f}"
        
        st.divider()
        
        st.subheader("🎬 Quality")
        use_advanced = st.checkbox("High-Quality Mode", help="Uses the advanced floor3d pipeline with 3D assets")
        if use_advanced:
            # Check if assets exist
            asset_dir = SCRIPT_DIR / "assets" / "architectural" / "door"
            has_assets = any(asset_dir.glob("*.blend")) or any(asset_dir.glob("*.glb"))
            if not has_assets:
                st.warning("⚠️ High-quality assets not found in /assets. Extraction might be required.")
        
        cinematic = st.checkbox("Cinematic Mode (higher quality)")
        samples = st.slider("Render Samples", 32, 512, 128)
    
    # Main Content
    col1, col2 = st.columns([1, 1])
    
    with col1:
        st.header("📤 Upload SVG")
        
        uploaded_file = st.file_uploader(
            "Choose an SVG file",
            type=["svg"],
            help="Upload a floor plan SVG with wall, door, window groups"
        )
        
        # Or paste SVG content
        with st.expander("📝 Or paste SVG content"):
            svg_text = st.text_area("Paste SVG content here", height=200)
    
    with col2:
        st.header("📋 Expected SVG Format")
        st.code("""<svg width="1920" height="1080" xmlns="...">
  <g id="wall">
    <rect id="wall-001" x="100" y="50" 
          width="500" height="10"/>
  </g>
  <g id="door">
    <rect id="door-001" x="200" y="50" 
          width="80" height="10"/>
  </g>
  <g id="window">
    <rect id="window-001" x="400" y="50" 
          width="100" height="10"/>
  </g>
  <g id="furniture">
    <rect id="bed_1" x="646" y="494" 
          width="180" height="200"
          data-type="bed" data-score="0.95"/>
  </g>
</svg>""", language="xml")
    
    # Process uploaded file
    svg_content = None
    if uploaded_file:
        svg_content = uploaded_file.read().decode('utf-8', errors='replace')
    elif svg_text.strip():
        svg_content = svg_text.strip()
    
    if svg_content:
        st.divider()
        
        # Validation Section
        st.header("🔍 Validation Results")
        
        validator = SVGValidator()
        is_valid = validator.validate(svg_content)
        
        # Display validation results in tabs
        tab1, tab2, tab3, tab4 = st.tabs(["✅ Status", "❌ Errors", "⚠️ Warnings", "📊 Parsed Data"])
        
        with tab1:
            for item in validator.info:
                st.markdown(f"""
                <div class="status-box info-box">
                    <strong>{item['step']}</strong>: {item['status']}<br>
                    <small>{item['detail']}</small>
                </div>
                """, unsafe_allow_html=True)
        
        with tab2:
            if validator.errors:
                for item in validator.errors:
                    st.error(f"**{item['step']}**: {item['detail']}")
                    if 'fix' in item:
                        st.info(f"💡 Fix: {item['fix']}")
            else:
                st.success("No errors found!")
        
        with tab3:
            if validator.warnings:
                for item in validator.warnings:
                    st.warning(f"**{item['step']}**: {item['detail']}")
                    if 'fix' in item:
                        st.info(f"💡 Fix: {item['fix']}")
            else:
                st.success("No warnings!")
        
        with tab4:
            if validator.svg_data:
                for group_name, rects in validator.svg_data.items():
                    with st.expander(f"📦 {group_name.upper()} ({len(rects)} items)", expanded=True):
                        if rects:
                            # Create a table view
                            table_data = []
                            for r in rects:
                                table_data.append({
                                    "ID": r["id"],
                                    "X": r["x"],
                                    "Y": r["y"],
                                    "Width": r["width"],
                                    "Height": r["height"],
                                    "Type": r.get("data-type", ""),
                                    "Score": r.get("data-score", "")
                                })
                            st.dataframe(table_data, use_container_width=True)
            else:
                st.info("No data parsed - check for errors")
        
        # Conversion Section
        st.divider()
        st.header("🔄 3D Conversion")
        
        if is_valid:
            st.success("✅ SVG is valid and ready for conversion!")
            
            if st.button("🚀 Convert to 3D", type="primary", use_container_width=True):
                
                # Create temp directory for processing
                with tempfile.TemporaryDirectory() as tmpdir:
                    svg_path = Path(tmpdir) / "input.svg"
                    output_path = Path(tmpdir) / "output.blend"
                    
                    # Save SVG
                    svg_path.write_text(svg_content, encoding='utf-8')
                    
                    # Store options for conversion
                    options = {
                        "wall_height": wall_height,
                        "px_to_m": px_to_m,
                        "door_height": door_height,
                        "window_sill": window_sill,
                        "window_head": window_head,
                        "cinematic": cinematic,
                        "samples": samples,
                        "floor_color": floor_color,
                        "wall_color": wall_color
                    }
                    
                    # Run conversion
                    with st.spinner(f"Converting to 3D using {'Advanced' if use_advanced else 'Basic'} pipeline..."):
                        if use_advanced:
                            success, stdout, stderr = run_floor3d(svg_path, output_path, options)
                        else:
                            success, stdout, stderr = run_blendercall(svg_path, output_path, options)
                    
                    # Show results
                    if success and output_path.exists():
                        st.success("✅ Conversion successful!")
                        
                        # Download button
                        with open(output_path, 'rb') as f:
                            blend_data = f.read()
                        
                        st.download_button(
                            label="⬇️ Download .blend file",
                            data=blend_data,
                            file_name=f"floorplan_{datetime.now().strftime('%Y%m%d_%H%M%S')}.blend",
                            mime="application/octet-stream",
                            use_container_width=True
                        )
                    else:
                        st.error("❌ Conversion failed!")
                    
                    # Show debug output
                    with st.expander("🔧 Debug Output", expanded=not success):
                        col1, col2 = st.columns(2)
                        with col1:
                            st.subheader("stdout")
                            st.code(stdout or "(empty)", language="text")
                        with col2:
                            st.subheader("stderr")
                            st.code(stderr or "(empty)", language="text")
        else:
            st.error("❌ SVG has errors - please fix them before converting")
            st.info("Check the Errors tab above for details")
    
    # Debug Info Footer
    st.divider()
    with st.expander("🛠️ System Debug Info"):
        st.json({
            "blender_found": BLENDER_EXE is not None,
            "blender_path": str(BLENDER_EXE) if BLENDER_EXE else None,
            "blendercall_path": str(BLENDERCALL_PATH),
            "blendercall_exists": BLENDERCALL_PATH.exists(),
            "python_version": sys.version,
            "working_directory": os.getcwd(),
        })


if __name__ == "__main__":
    main()
