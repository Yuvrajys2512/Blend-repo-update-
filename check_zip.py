import zipfile

zip_path = r'c:\Users\Yuvraj Srivastava\Desktop\Struck ai\FILES\belnd repo\clips\drive-download-20260226T120806Z-1-001.zip'

with zipfile.ZipFile(zip_path, 'r') as zip_ref:
    print("Files in zip:")
    for i, name in enumerate(zip_ref.namelist()[:20]):
        print(f"  {name}")
    print(f"Total files: {len(zip_ref.namelist())}")
