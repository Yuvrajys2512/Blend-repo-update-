@echo off
pushd "%~dp0"
echo ===================================================
echo 🏠 SVG to 3D Converter - Debug Tool
echo ===================================================
echo.
echo Launching Streamlit App...
echo.
echo If this fails, make sure you have installed streamlit:
echo pip install streamlit
echo.

cd /d "%~dp0"
python -m streamlit run svg_to_3d_app.py

pause
