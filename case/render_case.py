"""Adds the board, a monitor and a cable for illustration, saves the Blender file and renders the pictures.

    blender --background --factory-startup --python case/render_case.py -- [samples]
"""
import math
import sys
from pathlib import Path

import addon_utils
import bpy
from mathutils import Matrix, Vector

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build_case as c  # noqa: E402

SAMPLES = int(sys.argv[-1]) if sys.argv[-1].isdigit() else 64


def material(name, color, rough=0.5, metal=0.0, image=None, glow=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    s = m.node_tree.nodes["Principled BSDF"]
    s.inputs["Base Color"].default_value = (*color, 1)
    s.inputs["Roughness"].default_value = rough
    s.inputs["Metallic"].default_value = metal
    if image:
        t = m.node_tree.nodes.new("ShaderNodeTexImage")
        t.image = bpy.data.images.load(str(image))
        t.interpolation = "Closest"
        m.node_tree.links.new(t.outputs["Color"], s.inputs["Emission Color"])
        s.inputs["Emission Strength"].default_value = glow
    m.diffuse_color = (*color, 1)
    return m


def paint(o, m, matrix=None, name=None):
    o.data.materials.clear()
    o.data.materials.append(m)
    if matrix is not None:
        o.matrix_world = matrix
    if name:
        o.name = name
    return o


def main():
    addon_utils.enable("cycles")
    front, rear, mount, leg = parts = c.build()
    scene = bpy.context.scene
    body, dark = material("Case", (0.035, 0.038, 0.045), 0.55), material("Black", (0.01, 0.01, 0.012), 0.25)
    accent = material("Mount", (0.05, 0.055, 0.065), 0.55)
    steel, yellow = material("Steel", (0.6, 0.6, 0.62), 0.3, 1), material("Board", (0.75, 0.38, 0.02), 0.5)
    tilt, legm = c.case_matrix(c.TILT), c.leg_matrix(c.leg_angle(c.MONITOR_T))
    for o in (front, rear):
        paint(o, body, tilt)
    paint(mount, accent)
    paint(leg, accent, legm)

    b = c.BOARD_Y
    extra = [paint(c.slab([(b, 0), (b + 1.6, 0)], c.BOARD_W, c.BOARD_H, 4), yellow, tilt, "Board"),
             paint(c.box(-33.8, 35.7, b - 4.0, b, -25.1, 25.1), dark, tilt, "Display")]
    # The picture: 57.6 x 43.2 mm
    mesh = bpy.data.meshes.new("Picture")
    y, x0, x1, z = b - 4.02, -31.1, 26.5, 21.6
    mesh.from_pydata([(x0, y, -z), (x1, y, -z), (x1, y, z), (x0, y, z)], [], [(0, 1, 2, 3)])
    uv = mesh.uv_layers.new()
    for i, p in enumerate(((0, 0), (1, 0), (1, 1), (0, 1))):
        uv.data[i].uv = p
    picture = bpy.data.objects.new("Picture", mesh)
    scene.collection.objects.link(picture)
    extra.append(paint(picture, material("Picture", (0, 0, 0), 0.3, image=HERE.parent / "docs/screenshot.png", glow=1.6), tilt))
    usb_y = c.BOARD_BACK + 1.6
    extra.append(paint(c.slab([(-11, 0), (11, 0)], 6.5, 11, 2.5), dark, tilt @ Matrix.Translation((56, usb_y, c.USB_Z))
                       @ Matrix.Rotation(math.pi / 2, 4, "Z") @ Matrix(), "USB-C plug"))
    for m, axis in ((Matrix(), c.TILT_AXIS), (Matrix(), c.LEG_AXIS)):
        outer = c.SLOT / 2 + c.LUG
        extra.append(paint(c.union(c.rod_x(5.5, -outer + 0.2, -outer + 3, axis.y, axis.z), c.rod_x(3, -outer + 2.5, 9.2, axis.y, axis.z)), steel, m, "Screw M3x16"))
    # Cable from the plug down into the channel of the leg
    curve = bpy.data.curves.new("Cable", "CURVE")
    curve.dimensions, curve.bevel_depth, curve.bevel_resolution = "3D", 1.9, 6
    cy = c.HINGE_R - 1 - c.CABLE_D / 2
    points = [tilt @ Vector((66, usb_y, c.USB_Z)), tilt @ Vector((78, usb_y + 4, c.USB_Z - 3)), Vector((62, 40, 6)),
              Vector((30, 38, -4)), legm @ Vector((c.CABLE_X, cy, -5)), legm @ Vector((c.CABLE_X, cy, -48)), Vector((10, 16, -150))]
    s = curve.splines.new("BEZIER")
    s.bezier_points.add(len(points) - 1)
    for p, co in zip(s.bezier_points, points):
        p.co, p.handle_left_type, p.handle_right_type = co, "AUTO", "AUTO"
    cable = bpy.data.objects.new("Cable", curve)
    scene.collection.objects.link(cable)
    cable.data.materials.append(dark)
    extra.append(cable)
    monitor = paint(c.box(-150, 150, 0, c.MONITOR_T, -210, 0), material("Monitor", (0.28, 0.28, 0.3), 0.4), name="Monitor")
    glass = paint(c.box(-149, 149, -0.3, 0, -210, -0.5), dark, name="Monitor glass")
    screen = paint(c.box(-140, 140, -0.4, -0.3, -210, -10), material("Monitor picture", (0.05, 0.12, 0.25), 0.3), name="Monitor picture")
    extra += [monitor, glass, screen]
    for name, objects in (("Printed parts", parts), ("Illustration", extra)):
        coll = bpy.data.collections.new(name)
        scene.collection.children.link(coll)
        for o in objects:
            scene.collection.objects.unlink(o)
            coll.objects.link(o)

    world = scene.world or bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs[0].default_value = (0.55, 0.6, 0.68, 1)
    world.node_tree.nodes["Background"].inputs[1].default_value = 0.55

    def light(at, power, size):
        d = bpy.data.lights.new("Light", "AREA")
        d.energy, d.size = power, size
        o = bpy.data.objects.new("Light", d)
        o.location = at
        o.rotation_euler = (Vector((0, 5, 20)) - Vector(at)).to_track_quat("-Z", "Y").to_euler()
        scene.collection.objects.link(o)
    light((-180, -260, 260), 1.4e6, 160)
    light((230, 260, 200), 1.6e6, 160)

    camera = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    camera.data.lens, camera.data.clip_end = 60, 5000
    scene.collection.objects.link(camera)
    scene.camera = camera
    scene.render.engine = "CYCLES"
    scene.cycles.samples, scene.cycles.use_denoising = SAMPLES, True
    scene.view_settings.view_transform = "AgX"
    scene.render.resolution_x, scene.render.resolution_y = 1100, 850

    def shot(name, at, to, lens=60):
        camera.location, camera.data.lens = at, lens
        camera.rotation_euler = (Vector(to) - Vector(at)).to_track_quat("-Z", "Y").to_euler()
        scene.render.filepath = str(HERE / "images" / f"{name}.png")
        bpy.ops.render.render(write_still=True)

    shot("front", (-120, -300, 110), (4, 0, 20))
    bpy.ops.wm.save_as_mainfile(filepath=str(HERE / "cyd-monitor-case.blend"), relative_remap=True)
    shot("back", (170, 270, 120), (8, 10, 12))
    shot("side", (420, 6, 20), (0, 6, 14), 100)
    # Exploded view
    for o in (monitor, glass, screen, cable, *[e for e in extra if e.name.startswith("USB")]):
        o.hide_render = True
    for o, move in ((front, (0, -45, 0)), (rear, (0, 32, 0)), (mount, (0, 10, -38)), (leg, (0, 45, -40))):
        o.matrix_world = Matrix.Translation(move) @ o.matrix_world
    for e in extra:
        if e.name.startswith(("Board", "Display", "Picture")):
            e.matrix_world = Matrix.Translation((0, -8 if e.name == "Board" else -8, 0)) @ e.matrix_world
        if e.name.startswith("Screw"):
            e.matrix_world = Matrix.Translation((-32, 10, -38)) @ e.matrix_world
    shot("exploded", (-300, -270, 170), (0, 5, 4), 60)
    # Inside of the rear half with the place for the speaker
    for o in (*parts, *extra):
        o.hide_render = o != rear
    rear.matrix_world = Matrix()
    shot("speaker", (-60, -190, 90), (0, c.DEPTH, -2), 70)


main()
