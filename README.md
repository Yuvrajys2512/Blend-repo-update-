# SVG to 3D Blender Repository

This repository contains tools for converting 2D SVGs (floor plans) into 3D models using Python and Blender. It also provides a Streamlit front-end for easy interactivity.

## Prerequisites

1. **Python 3.9+** (Make sure it is added to your PATH)
2. **Blender 4.0 or above** installed (Ideally in the default `C:\Program Files` location, or configure `.env`)
3. Git (to clone this repository)

## Setup Instructions

1. **Clone or Download the Repository**
   Make sure all files are present in your working directory.

2. **Configure Blender Path**
   By default, the tools will search for Blender in common Windows program files folders. 
   If your Blender is installed somewhere else, copy the `.env.example` file to `.env` and configure the `BLENDER_EXE` path:
   ```cmd
   copy .env.example .env
   ```
   Open `.env` and set it to your `blender.exe` path.

3. **Install Dependencies**
   Install the required Python packages for the Streamlit Front-End. Open a terminal/command prompt in the root of this repository:
   ```cmd
   pip install -r requirements.txt
   ```

## Running the Application

To start the simple Web Interface for uploading SVGs:

```cmd
python -m streamlit run svg_to_3d_app.py
```

This will open a browser window where you can upload an SVG file, configure 3D parameters, and generate a `.blend` file self-sustained by the python worker scripts inside this repo.

## Repository Structure Overview:
- `svg_to_3d_app.py`: Streamlit Front-End App. Run this to interact visually.
- `blendercall.py`: The core script that Blender executes headless to construct geometry.
- `requirements.txt`: Python package dependencies.
- `.env`: (User Created) Holds local configurations like the Blender Path.
