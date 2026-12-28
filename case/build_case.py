"""Builds the monitor-mount case for the CYD as a Blender file and as STL files.

    blender --background --factory-startup --python case/build_case.py

All dimensions are in millimetres (1 Blender unit = 1 mm). X points right, Y away from the viewer, Z up.
"""
import math
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector

HERE = Path(__file__).resolve().parent

# --- Board (ESP32-2432S028R with USB-C), seen from the front with USB on the right ---
BOARD_W, BOARD_H, BOARD_T = 86.0, 50.0, 1.6
HOLES = [(sx * 39.0, sz * 21.0) for sx in (-1, 1) for sz in (-1, 1)]
DISPLAY_H = 4.5            # Room for the display (4 mm high) between the board and the front plate
WINDOW = (-32.3, 27.7, -22.5, 22.5)  # Visible area plus about 1 mm: x0, x1, z0, z1
USB_Z = -1.6               # Centre of the USB-C socket
USB_OPENING = (13.5, 8.0)  # Fits the grip of common USB-C plugs

# --- Case ---
WALL = 2.4
FRONT, BACK = 2.0, 2.4     # Plate thicknesses
CAVITY_W, CAVITY_H = 87.8, 52.6
BEHIND = 6.4               # Room for the parts behind the board
W, H = CAVITY_W + 2 * WALL, CAVITY_H + 2 * WALL
RADIUS, CHAMFER = 7.0, 1.2
BOARD_Y = FRONT + DISPLAY_H             # Front surface of the board
BOARD_BACK = BOARD_Y + BOARD_T
DEPTH = BOARD_BACK + BEHIND + BACK
SPLIT = BOARD_BACK + 1.6   # Where the halves meet, in the middle of the USB opening
LAP, LAP_WALL, GAP = 1.6, 1.1, 0.2

# --- Optional speaker, glued to the inside of the back: 20 mm wide, up to 4.5 mm thick ---
SPEAKER_X, SPEAKER_Z = 16.0, 6.0        # Free of tall parts and close to the connector
SPEAKER_D, SPEAKER_T = 20.2, 4.5        # Largest size within the tolerances
RING_D, RING_WALL, RING_H = 20.8, 1.0, 1.2
RING_NOTCH = 6.0           # Gaps in the ring for the cable (top) and the tab (bottom)
MEMBRANE_D, MEMBRANE_DEPTH = 17.0, 0.6  # Recess that lets the membrane move
SOUND_HOLE, SOUND_PITCH = 1.8, 3.4
VENTS = range(-28, -3, 8)  # X positions

# --- Hinges: M3x16 screw with nut ---
HINGE_R, HINGE_CLEAR = 4.6, 5.2
TONGUE, LUG, SLOT = 9.2, 5.0, 9.6       # Widths along X
M3, M3_HEAD, M3_NUT, M3_PILOT = 3.4, 6.2, 5.8, 2.6

# --- Mount for the HP 27er: 7 to 8 mm thick, 10 mm from the top edge to the picture ---
MONITOR_T = 8.0
MOUNT_W, PLATE, LIP, LIP_T = 40.0, 4.0, 6.0, 2.4
TILT_AXIS = Vector((0, 8.0, PLATE + HINGE_CLEAR))
LEG_AXIS = Vector((0, 24.0, PLATE / 2))
LEG_LENGTH, LEG_W, LEG_T, FOOT_R = 45.0, 30.0, 6.4, 4.0
CABLE_X, CABLE_D, CABLE_SLOT = 9.5, 4.8, 3.8

CASE_AXIS = Vector((0, DEPTH - HINGE_R, -H / 2 - HINGE_CLEAR))  # In case coordinates
TILT = 8.0                 # Shown tilt in degrees, facing down


def obj(name, bm):
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    o = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(o)
    return o


def loft(rings):
    """Closes a stack of equally long point rings into a solid."""
    bm = bmesh.new()
    loops = [[bm.verts.new(p) for p in ring] for ring in rings]
    n = len(loops[0])
    for a, b in zip(loops, loops[1:]):
        for i in range(n):
            bm.faces.new((a[i], a[(i + 1) % n], b[(i + 1) % n], b[i]))
    bm.faces.new(loops[0])
    bm.faces.new(loops[-1])
    return obj("part", bm)


def rounded(w, h, r, cx=0.0, cz=0.0, steps=12):
    points = []
    for k, (sx, sz) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1))):
        for i in range(steps + 1):
            a = math.radians(90 * k + 90 * i / steps)
            points.append((cx + sx * (w / 2 - r) + r * math.cos(a), cz + sz * (h / 2 - r) + r * math.sin(a)))
    return points


def slab(layers, w, h, r, cx=0.0, cz=0.0):
    """Rounded rectangle along Y; layers are (y, inset)."""
    return loft([[(x, y, z) for x, z in rounded(w - 2 * i, h - 2 * i, max(r - i, 0.3), cx, cz)]
                 for y, i in layers])


def box(x0, x1, y0, y1, z0, z1):
    return loft([[(x0, y, z0), (x1, y, z0), (x1, y, z1), (x0, y, z1)] for y in (y0, y1)])


def profile_x(points, x0, x1):
    """Extrudes a (y, z) polygon along X."""
    return loft([[(x, y, z) for y, z in points] for x in (x0, x1)])


def circle(r, cy=0.0, cz=0.0, n=64, turn=0.0):
    return [(cy + r * math.cos(turn + 2 * math.pi * i / n), cz + r * math.sin(turn + 2 * math.pi * i / n))
            for i in range(n)]


def rod_x(d, x0, x1, cy, cz, n=64, turn=0.0):
    return profile_x(circle(d / 2, cy, cz, n, turn), x0, x1)


def rod_y(d, y0, y1, cx, cz, n=64):
    return loft([[(cx + d / 2 * math.cos(2 * math.pi * i / n), y, cz + d / 2 * math.sin(2 * math.pi * i / n))
                  for i in range(n)] for y in (y0, y1)])


def hull(points):
    points = sorted(set((round(a, 5), round(b, 5)) for a, b in points))

    def half(ps):
        out = []
        for p in ps:
            while len(out) > 1 and ((out[-1][0] - out[-2][0]) * (p[1] - out[-2][1])
                                    - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])) <= 0:
                out.pop()
            out.append(p)
        return out[:-1]
    return half(points) + half(points[::-1])


def boolean(a, others, operation):
    for b in others:
        m = a.modifiers.new("b", "BOOLEAN")
        m.object, m.operation, m.solver = b, operation, "MANIFOLD"
        bpy.context.view_layer.update()
        mesh = bpy.data.meshes.new_from_object(a.evaluated_get(bpy.context.evaluated_depsgraph_get()))
        a.modifiers.clear()
        old, a.data = a.data, mesh
        bpy.data.meshes.remove(old)
        bpy.data.meshes.remove(b.data)
    return a


def union(a, *others):
    return boolean(a, others, "UNION")


def cut(a, *others):
    return boolean(a, others, "DIFFERENCE")


def printable_lug(cy, cz):
    """Round lug whose side towards +Y is an octagon, so that it prints without support on that side."""
    octagon = circle(HINGE_R / math.cos(math.pi / 8), 0, 0, 8, math.pi / 8)
    return hull([(cy + y, cz + z) for y, z in circle(HINGE_R) + [p for p in octagon if p[0] > 0]])


def usb_opening():
    w, h = USB_OPENING
    y = BOARD_BACK + 1.6
    return profile_x([(y + a, USB_Z + b) for a, b in rounded(h, w, 2.5)], W / 2 - WALL - 1, W / 2 + 1)


def build_front():
    o = slab([(0, CHAMFER), (CHAMFER, 0), (SPLIT + LAP, 0)], W, H, RADIUS)
    cut(o, slab([(FRONT, 0), (SPLIT, 0), (SPLIT + 5, 0)], CAVITY_W, CAVITY_H, RADIUS - WALL),
        slab([(SPLIT, 0), (SPLIT + 5, 0)], W - 2 * LAP_WALL, H - 2 * LAP_WALL, RADIUS - LAP_WALL))
    union(o, *[rod_y(7.0, FRONT - 0.5, BOARD_Y, x, z) for x, z in HOLES])
    x0, x1, z0, z1 = WINDOW
    # Keeps the bosses away from the edges of the display.
    cut(o, box(-34.6, 36.4, FRONT, BOARD_Y + 1, -25.6, 25.6))
    cut(o, slab([(-1, -2.4), (FRONT - 0.6, 0), (FRONT + 1, 0)], x1 - x0, z1 - z0, 1.0, (x0 + x1) / 2, (z0 + z1) / 2),
        usb_opening(), *[rod_y(M3_PILOT, 1.0, BOARD_Y + 1, x, z) for x, z in HOLES])
    o.name = "Case front"
    return o


def sound_holes():
    """Hexagonal pattern of 19 holes through the back."""
    rows = [(row, column) for row in range(-2, 3) for column in range(5 - abs(row))]
    return [rod_y(SOUND_HOLE, DEPTH - BACK - 1, DEPTH + 1,
                  SPEAKER_X + (column - (4 - abs(row)) / 2) * SOUND_PITCH,
                  SPEAKER_Z + row * SOUND_PITCH * math.sqrt(3) / 2, 24) for row, column in rows]


def speaker_ring():
    """Low ring on the inside that shows where the speaker belongs and centres it."""
    inside = DEPTH - BACK
    x, z, r = SPEAKER_X, SPEAKER_Z, RING_D / 2 + RING_WALL
    ring = rod_y(2 * r, inside - RING_H, inside + 0.5, x, z)
    return cut(ring, rod_y(RING_D, inside - RING_H - 1, inside + 1, x, z),
               box(x - RING_NOTCH / 2, x + RING_NOTCH / 2, inside - RING_H - 1, inside + 1, z - r - 1, z + r + 1))


def build_rear():
    start = SPLIT + LAP + 0.15   # The small gap makes sure that the screws clamp the board
    o = slab([(start, 0), (DEPTH - CHAMFER, 0), (DEPTH, CHAMFER)], W, H, RADIUS)
    inset = LAP_WALL + GAP
    union(o, slab([(SPLIT + GAP, 0), (start + 1, 0)], W - 2 * inset, H - 2 * inset, RADIUS - inset))
    cut(o, slab([(SPLIT - 1, 0), (DEPTH - BACK, 0)], CAVITY_W, CAVITY_H, RADIUS - WALL))
    # Posts are slim next to the board, where buttons and sockets are close.
    union(o, *[rod_y(6.0, BOARD_BACK, DEPTH - 1, x, z) for x, z in HOLES],
          *[rod_y(8.4, BOARD_BACK + 2.6, DEPTH - 1, x, z) for x, z in HOLES])
    inside = DEPTH - BACK
    union(o, speaker_ring())
    # Hinge tongue below the case
    y, z = CASE_AXIS.y, CASE_AXIS.z
    union(o, box(-TONGUE / 2, TONGUE / 2, start, DEPTH, z, -H / 2 + 1.5),
          profile_x(printable_lug(y, z), -TONGUE / 2, TONGUE / 2))
    cut(o, usb_opening(), rod_x(M3, -10, 10, y, z),
        *[rod_y(M3, 0, DEPTH + 1, x, zz) for x, zz in HOLES],
        *[rod_y(M3_HEAD, BOARD_BACK + 3, DEPTH + 1, x, zz) for x, zz in HOLES],
        *[slab([(DEPTH - BACK - 1, 0), (DEPTH + 1, 0)], 2.4, 20, 1.19, x, 6) for x in VENTS],
        rod_y(MEMBRANE_D, inside - 0.5, inside + MEMBRANE_DEPTH, SPEAKER_X, SPEAKER_Z), *sound_holes())
    o.name = "Case rear"
    return o


def build_mount():
    front, rear = -LIP_T, LEG_AXIS.y - 6.8
    half = MOUNT_W / 2
    # Plate with rounded rear corners, seen from above
    outline = [(-half, front), (half, front)]
    outline += [(half - 5 + 5 * math.cos(a), rear - 5 + 5 * math.sin(a)) for a in (math.pi / 2 * i / 8 for i in range(9))]
    outline += [(-half + 5 - 5 * math.sin(a), rear - 5 + 5 * math.cos(a)) for a in (math.pi / 2 * i / 8 for i in range(9))]
    o = loft([[(x, y, z) for x, y in outline] for z in (0, PLATE)])
    union(o, box(-half, half, front, 0, -LIP, PLATE))
    outer = SLOT / 2 + LUG
    lug_t = hull(circle(HINGE_R, TILT_AXIS.y, TILT_AXIS.z) + [(front, PLATE - 1), (front, PLATE + 3), (rear, PLATE), (rear, PLATE - 1)])
    lug_l = hull(circle(HINGE_R, LEG_AXIS.y, LEG_AXIS.z) + [(12, 0), (12, PLATE)])
    for s in (-1, 1):
        x = sorted((s * SLOT / 2, s * outer))
        union(o, profile_x(lug_t, *x), profile_x(lug_l, *x))
    for axis in (TILT_AXIS, LEG_AXIS):
        nut = circle(M3_NUT / 2 / math.cos(math.pi / 6), axis.y, axis.z, 6)
        cut(o, rod_x(M3, -20, 20, axis.y, axis.z), rod_x(M3_HEAD, -outer - 1, -outer + 3, axis.y, axis.z),
            profile_x(nut, outer - 2.6, outer + 1))
    o.name = "Mount"
    return o


def build_leg():
    """Built hanging straight down from its axis at the origin; -Y faces the monitor."""
    back, front = HINGE_R, HINGE_R - LEG_T
    top, bottom = -7.0, -LEG_LENGTH - FOOT_R
    o = box(-TONGUE / 2, TONGUE / 2, front, back, top - 1, 0)
    union(o, profile_x(printable_lug(0, 0), -TONGUE / 2, TONGUE / 2),
          slab([(front, 0), (back - 0.8, 0), (back, 0.8)], LEG_W, top - bottom, 4, 0, (top + bottom) / 2),
          profile_x(hull(circle(FOOT_R, 0, -LEG_LENGTH) + [(front + 1, -LEG_LENGTH + 8), (front + 1, bottom)]),
                    -LEG_W / 2, LEG_W / 2))
    cy = back - 1.0 - CABLE_D / 2
    channel = loft([[(CABLE_X + CABLE_D / 2 * math.cos(2 * math.pi * i / 48), cy + CABLE_D / 2 * math.sin(2 * math.pi * i / 48), z)
                     for i in range(48)] for z in (bottom - 1, top + 1)])
    cut(o, rod_x(M3, -10, 10, 0, 0), channel,
        box(CABLE_X - CABLE_SLOT / 2, CABLE_X + CABLE_SLOT / 2, -10, cy, bottom - 1, top + 1))
    o.name = "Leg"
    return o


def case_matrix(tilt):
    return Matrix.Translation(TILT_AXIS) @ Matrix.Rotation(math.radians(tilt), 4, "X") @ Matrix.Translation(-CASE_AXIS)


def leg_matrix(angle):
    return Matrix.Translation(LEG_AXIS) @ Matrix.Rotation(-math.radians(angle), 4, "X")


def leg_angle(thickness):
    """Angle at which the foot touches a monitor of this thickness."""
    return math.degrees(math.asin((LEG_AXIS.y - FOOT_R - thickness) / LEG_LENGTH))


# Rotations that put each part flat on the print bed
PRINT = {"Case front": Matrix.Rotation(math.radians(90), 4, "X"), "Case rear": Matrix.Rotation(math.radians(-90), 4, "X"),
         "Mount": Matrix.Rotation(math.radians(90), 4, "X"), "Leg": Matrix.Rotation(math.radians(-90), 4, "X")}


def printed_mesh(o):
    mesh = o.data.copy()
    mesh.transform(PRINT[o.name])
    xs, ys, zs = zip(*(v.co for v in mesh.vertices))
    mesh.transform(Matrix.Translation((-(min(xs) + max(xs)) / 2, -(min(ys) + max(ys)) / 2, -min(zs))))
    return mesh


def export(o):
    temp = bpy.data.objects.new("export", printed_mesh(o))
    bpy.context.scene.collection.objects.link(temp)
    bpy.ops.object.select_all(action="DESELECT")
    temp.select_set(True)
    bpy.context.view_layer.objects.active = temp
    path = HERE / "stl" / (o.name.lower().replace(" ", "-") + ".stl")
    path.parent.mkdir(exist_ok=True)
    bpy.ops.wm.stl_export(filepath=str(path), export_selected_objects=True, apply_modifiers=False)
    bpy.data.meshes.remove(temp.data)


def build():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    units = bpy.context.scene.unit_settings
    units.system, units.scale_length, units.length_unit = "METRIC", 0.001, "MILLIMETERS"
    parts = [build_front(), build_rear(), build_mount(), build_leg()]
    for o in list(bpy.data.objects):
        if o not in parts:
            bpy.data.objects.remove(o)
    return parts


def main():
    parts = build()
    for o in parts:
        export(o)
    front, rear, _, leg = parts
    front.matrix_world = rear.matrix_world = case_matrix(TILT)
    leg.matrix_world = leg_matrix(leg_angle(MONITOR_T))
    bpy.ops.wm.save_as_mainfile(filepath=str(HERE / "cyd-monitor-case.blend"))


if __name__ == "__main__":
    main()
