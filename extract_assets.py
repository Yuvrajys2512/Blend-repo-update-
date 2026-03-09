import zipfile
import os
from pathlib import Path

zip_path = r'c:\Users\Yuvraj Srivastava\Desktop\Struck ai\FILES\belnd repo\clips\drive-download-20260226T120806Z-1-001.zip'
dest_path = r'c:\Users\Yuvraj Srivastava\Desktop\Struck ai\FILES\belnd repo\assets'

print(f"Extracting {zip_path} to {dest_path}...")

os.makedirs(dest_path, exist_ok=True)

with zipfile.ZipFile(zip_path, 'r') as zip_ref:
    # Get total number of files for progress tracking
    total_files = len(zip_ref.namelist())
    print(f"Total files to extract: {total_files}")
    
    for i, file in enumerate(zip_ref.namelist()):
        zip_ref.extract(file, dest_path)
        if i % 100 == 0:
            print(f"Progress: {i}/{total_files} files extracted ({i/total_files*100:.1f}%)")

print("Extraction complete!")
