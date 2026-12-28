"""Checks the case: closed solids, collisions, range of the hinges, overhangs when printed.

    blender --background --factory-startup --python case/check_case.py
"""
import math
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_case as c  # noqa: E402


def board():
    """The board with its parts, positions measured from photos. Returns named solids in case coordinates."""
    b, k = c.BOARD_Y, c.BOARD_BACK
    solids = {
        "board": c.slab([(b, 0), (k, 0)], c.BOARD_W, c.BOARD_H, 4),
        "display": c.box(-33.8, 35.7, b - 4.0, b, -25.2, 25.2),
        "usb-c socket": c.box(36, 43.4, k, k + 3.3, -6.1, 2.9),
        "usb-c plug": c.box(45.0, 68, k + 1.6 - 3.3, k + 1.6 + 3.3, c.USB_Z - 5.6, c.USB_Z + 5.6),
        "micro-usb": c.box(38, 43.4, k, k + 2.7, -15.4, -7.8),
        "p1": c.box(37.4, 43, k, k + 3.6, 5, 15.3),
        "sd slot": c.box(-4.4, 11, k, k + 1.9, -25, -9.9),
        "cn1, p3": c.box(-34.5, -8, k, k + 3.6, -24.9, -19.5),
        "speaker connector": c.box(9.9, 18.2, k, k + 3.6, 20.7, 26.0),
        "buttons": c.box(-36, -26.9, k, k + 2.1, 16.5, 22.7),
        "esp32": c.box(-43.7, -17.6, k, k + 3.2, -9.2, 9),
    }
    for o in solids.values():
        cutter = [c.rod_y(3.2, 0, 20, x, z) for x, z in c.HOLES]
        c.cut(o, *cutter)
    return solids


def volume(o, matrix=None):
    bm = bmesh.new()
    bm.from_mesh(o.data)
    v = bm.calc_volume()
    bm.free()
    return abs(v)


def overlap(a, b, ma=Matrix(), mb=Matrix()):
    """Volume shared by two solids."""
    x, y = a.copy(), b.copy()
    x.data, y.data = a.data.copy(), b.data.copy()
    x.data.transform(ma)
    y.data.transform(mb)
    for o in (x, y):
        o.matrix_world = Matrix()
        bpy.context.scene.collection.objects.link(o)
    c.boolean(x, [y], "INTERSECT")
    v = volume(x) if x.data.polygons else 0
    bpy.data.meshes.remove(x.data)
    return v


failures = 0


def report(ok, text):
    global failures
    failures += not ok
    print("CHECK", "ok  " if ok else "FAIL", text)


def main():
    parts = c.build()
    front, rear, mount, leg = parts
    for o in parts:
        bm = bmesh.new()
        bm.from_mesh(o.data)
        open_edges = sum(not e.is_manifold for e in bm.edges)
        todo, islands = set(bm.verts), 0
        while todo:
            islands += 1
            stack = [todo.pop()]
            while stack:
                for e in stack.pop().link_edges:
                    for v in e.verts:
                        if v in todo:
                            todo.remove(v)
                            stack.append(v)
        mesh = c.printed_mesh(o)
        size = [max(v.co[i] for v in mesh.vertices) for i in range(3)]
        bed = sum(p.area for p in mesh.polygons if p.normal.z < -0.99 and p.center.z < 0.01)
        steep = sum(p.area for p in mesh.polygons if p.normal.z < -0.75 and p.center.z > 0.01)
        report(open_edges == 0 and islands == 1,
               f"{o.name}: closed, 1 piece ({open_edges} open edges, {islands} pieces), "
               f"{2 * size[0]:.1f} x {2 * size[1]:.1f} x {size[2]:.1f} mm, {volume(o) / 1000 * 1.24:.0f} g solid PLA, "
               f"on bed {bed:.0f} mm2, overhang {steep:.0f} mm2")
        for p in sorted((p for p in mesh.polygons if p.normal.z < -0.75 and p.center.z > 0.01), key=lambda p: -p.area)[:4]:
            print("CHECK        overhang", [round(v, 1) for v in p.center], f"{p.area:.0f} mm2")
        bm.free()

    for name, solid in board().items():
        hits = {o.name: round(overlap(o, solid), 1) for o in (front, rear)}
        report(max(hits.values()) < 0.05, f"{name}: overlap with case {hits}")
    inside = c.DEPTH - c.BACK
    speaker = c.rod_y(c.SPEAKER_D, inside - c.SPEAKER_T, inside, c.SPEAKER_X, c.SPEAKER_Z)
    hits = {name: round(overlap(speaker, o), 1) for name, o in {"case rear": rear, **board()}.items()}
    report(max(hits.values()) < 0.05,
           f"speaker: {inside - c.SPEAKER_T - c.BOARD_BACK:.1f} mm to the board, overlap {hits}")
    report(overlap(front, rear) < 0.05, "case halves do not overlap")

    def tilt_ok(t):
        m = c.case_matrix(t)
        return overlap(rear, mount, m) < 0.05 and overlap(front, mount, m) < 0.05
    angles = [t for t in range(-60, 61, 5) if tilt_ok(t)]
    report(-15 in angles and 20 in angles, f"tilt without collision: {angles}")

    def leg_ok(a):
        return overlap(leg, mount, c.leg_matrix(a)) < 0.05
    angles = [a for a in range(-90, 91, 10) if leg_ok(a)]
    report(all(a in angles for a in (0, 10, 20)), f"leg without collision: {angles}")
    for t in (7.0, 8.0):
        monitor = c.box(-60, 60, 0, t, -150, 0)
        a = c.leg_angle(t)
        report(overlap(mount, monitor) < 0.05 and overlap(leg, monitor, c.leg_matrix(a - 0.3)) < 0.05
               and overlap(leg, monitor, c.leg_matrix(a + 1)) > 0, f"{t} mm monitor: foot touches at {a:.1f} degrees")
    print("CHECK", "all passed" if not failures else f"{failures} FAILED")


main()
