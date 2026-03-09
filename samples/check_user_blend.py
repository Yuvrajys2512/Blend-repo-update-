import bpy
import sys

# Load the file
bpy.ops.wm.open_mainfile(filepath=sys.argv[-1])

print(f"\n--- Checking {sys.argv[-1]} ---")
objects = bpy.context.scene.objects
print(f"Total Objects in Scene: {len(objects)}")

meshes = [o for o in objects if o.type == 'MESH']
print(f"Total Meshes: {len(meshes)}")

walls = [o for o in meshes if 'wall' in o.name.lower()]
print(f"Total Wall Meshes: {len(walls)}")

for w in walls:
    print(f"  {w.name}: Dims({w.dimensions.x:.2f}, {w.dimensions.y:.2f}, {w.dimensions.z:.2f})")

print("\nAll Meshes:")
for m in meshes:
     print(f"  {m.name}: Dims({m.dimensions.x:.2f}, {m.dimensions.y:.2f}, {m.dimensions.z:.2f})")
