"""Erzeugt aus der 3MF die einzelnen Druck-STLs, das Zusammenbau-STL und die Bilder.

pip install -r requirements.txt pyvista
python build.py            # alles neu erzeugen
python build.py --check    # nur prüfen (ohne pyvista)
"""
import sys
from itertools import combinations
from math import cos, radians, sin, tan
from pathlib import Path

import numpy as np
import trimesh
from trimesh.creation import box, cylinder
from trimesh.transformations import rotation_matrix, translation_matrix

HERE = Path(__file__).resolve().parent
PRINT = HERE.parent / "druckdateien"

# Maße aus dem Gehäusemodell v3 (mm). Ursprung: Mitte der Bodenplatte, +y = USB-Seite.
WIDTH, DEPTH, FRONT_H, TILT = 104, 86, 26, radians(8)
PITCH, KEY_Y, WALL = 19.05, -8, 2.6
SX, SY = WIDTH / 2 - 8, DEPTH / 2 - 8
PCB_Z, PCB_W, PCB_L = 8.9, 25.4, 69
PCB_BACK = DEPTH / 2 - WALL - 0.3

COLORS = {
    "gehaeuse": "#e4e0d6", "bodenplatte": "#6b737c", "anschlag": "#e0662f",
    "schalter": "#3d74c9", "platine": "#3f7a5c", "metall": "#b9bec4",
    "stiftleisten": "#d6b04a", "schrauben": "#a9afb6", "fuesse": "#33363a",
}
# Verschiebung in z für die Explosionsansicht
EXPLODE = {"gehaeuse": 82, "schalter": 120, "schrauben": 142, "platine": 30, "metall": 30,
           "stiftleisten": 30, "anschlag": 22, "bodenplatte": 0, "fuesse": -14}


def deck_z(y):
    return FRONT_H + (DEPTH / 2 + y) * tan(TILT)


def block(size, center):
    return box(extents=size, transform=translation_matrix(center))


def rod(d, z0, z1, x=0, y=0):
    return cylinder(radius=d / 2, height=z1 - z0, sections=48,
                    transform=translation_matrix([x, y, (z0 + z1) / 2]))


def load_print_parts():
    scene = trimesh.load(PRINT / "streamdeck_gehaeuse_v3.3mf")
    names = {"Gehäuse": "gehaeuse", "Bodenplatte": "bodenplatte", "Platinen-Anschlag": "anschlag"}
    parts = {}
    for node in scene.graph.nodes_geometry:
        matrix, geometry = scene.graph[node]
        mesh = scene.geometry[geometry].copy()
        mesh.apply_transform(matrix)
        mesh.apply_translation([*-mesh.bounds.mean(axis=0)[:2], -mesh.bounds[0][2]])
        assert mesh.is_watertight, geometry
        parts[names[geometry]] = mesh
    return parts


def place_print_parts(printed):
    """Dreht die Teile aus der Drucklage in die Einbaulage."""
    placed = {name: mesh.copy() for name, mesh in printed.items()}
    case = placed["gehaeuse"]
    # Die Deckfläche liegt beim Druck auf dem Bett.
    case.apply_transform(rotation_matrix(np.pi + TILT, [1, 0, 0]))
    low, high = case.bounds
    case.apply_translation([0, -(low[1] + high[1]) / 2, 3.4 - low[2]])

    # Der Anschlag wird auf seiner Vorderseite stehend gedruckt.
    stop = placed["anschlag"]
    stop.apply_transform(rotation_matrix(-np.pi / 2, [1, 0, 0]))
    low, high = stop.bounds
    edge = PCB_BACK - PCB_L - 0.2
    stop.apply_translation([0, edge - 7.6 - low[1], 5 - low[2]])
    return placed


def switches():
    single = trimesh.util.concatenate([
        block((13.9, 13.9, 5), (0, 0, -2.5)),
        block((15.6, 15.6, 1), (0, 0, 0.5)),
        trimesh.convex.convex_hull(np.array(
            [(sx * a, sy * a, z) for a, z in ((7.3, 1), (5.25, 6.6)) for sx in (-1, 1) for sy in (-1, 1)])),
        block((4, 1.2, 3.6), (0, 0, 8.4)), block((1.2, 4, 3.6), (0, 0, 8.4)),
        rod(4, -8.3, -5),
        block((1.2, 0.4, 3.3), (-3.8, 2.5, -6.65)), block((1.2, 0.4, 3.3), (2.5, 5.1, -6.65)),
    ])
    tilt = rotation_matrix(TILT, [1, 0, 0])
    result = []
    for row in (-0.5, 0.5):
        for col in (-1.5, -0.5, 0.5, 1.5):
            offset = translation_matrix([col * PITCH, row * PITCH, 0])
            seat = translation_matrix([0, KEY_Y, deck_z(KEY_Y)])
            mesh = single.copy()
            mesh.apply_transform(seat @ tilt @ offset)
            result.append(mesh)
    return trimesh.util.concatenate(result)


def board():
    """Platzhalter für ein ESP32-S3-DevKit, kopfüber eingebaut."""
    mid = PCB_BACK - PCB_L / 2
    pin_x = PCB_W / 2 - 1.27
    pcb = block((PCB_W, PCB_L, 1.6), (0, mid, PCB_Z + 0.8))
    metal = trimesh.util.concatenate([
        block((18, 25.5, 3.2), (0, PCB_BACK - PCB_L + 12.75, PCB_Z - 1.6)),
        *(block((9, 7.4, 3.2), (x, PCB_BACK - 2.7, PCB_Z - 1.6)) for x in (-6.2, 6.2)),
    ])
    headers = trimesh.util.concatenate([
        *(block((2.5, 55.9, 2.5), (x, mid, PCB_Z + 2.85)) for x in (-pin_x, pin_x)),
        *(block((0.64, 0.64, 6), (x, mid - 26.67 + 2.54 * i, PCB_Z + 7.1))
          for x in (-pin_x, pin_x) for i in range(22)),
    ])
    return {"platine": pcb, "metall": metal, "stiftleisten": headers}


def screws():
    parts = []
    for x in (-SX, SX):
        for y in (-SY, SY):
            seat = deck_z(y) - 3.4
            parts += [rod(5.5, seat, seat + 3, x, y), rod(3, seat - 16, seat, x, y)]
    return trimesh.util.concatenate(parts)


def feet():
    return trimesh.util.concatenate([
        rod(10, -2, 0.8, x, y) for x in (-40, 40) for y in (-31, 31)])


def assemble(printed):
    return {**place_print_parts(printed), "schalter": switches(), **board(),
            "schrauben": screws(), "fuesse": feet()}


def check_overlaps(parts):
    solid = ("gehaeuse", "bodenplatte", "anschlag", "platine")
    for a, b in combinations(solid, 2):
        volume = trimesh.boolean.intersection([parts[a], parts[b]]).volume
        assert volume < 0.5, f"{a} und {b} überschneiden sich: {volume:.2f} mm³"


def check_stls(printed):
    for name, mesh in printed.items():
        saved = trimesh.load(PRINT / f"{name}.stl")
        assert saved.is_watertight, f"{name}.stl ist nicht geschlossen"
        same = np.allclose(saved.bounds, mesh.bounds, atol=0.01) and np.isclose(saved.volume, mesh.volume, rtol=1e-3)
        assert same, f"{name}.stl passt nicht zur 3MF, bitte build.py ausführen"


def render(parts, name, camera, focus, zoom, offsets=None, hide=(), clip=False, size=(1600, 1200)):
    import pyvista as pv

    plotter = pv.Plotter(off_screen=True, window_size=size, lighting="three lights")
    plotter.set_background("white")
    for key, mesh in parts.items():
        if key in hide:
            continue
        surface = pv.wrap(mesh)
        if clip:
            surface = surface.clip_closed_surface(normal=(-1, 0, 0), origin=(PITCH / 2, 0, 0))
        surface = surface.translate((0, 0, (offsets or {}).get(key, 0)))
        plotter.add_mesh(surface, color=COLORS[key], ambient=0.25, diffuse=0.75, specular=0.1)
        edges = surface.extract_feature_edges(30, boundary_edges=False, manifold_edges=False)
        if edges.n_points:
            plotter.add_mesh(edges, color="#2b2e33", line_width=1.5)
    plotter.enable_parallel_projection()
    plotter.enable_anti_aliasing("ssaa")
    plotter.camera_position = [tuple(np.add(focus, camera)), focus, (0, 0, 1)]
    plotter.camera.parallel_scale = zoom
    plotter.screenshot(HERE / name)
    plotter.close()


def main():
    printed = load_print_parts()
    if "--check" in sys.argv[1:]:
        check_stls(printed)
        check_overlaps(assemble(printed))
        print("Druckdateien in Ordnung")
        return

    for name, mesh in printed.items():
        mesh.export(PRINT / f"{name}.stl")

    parts = assemble(printed)
    check_overlaps(parts)
    trimesh.util.concatenate(list(parts.values())).export(HERE / "streamdeck_zusammenbau.stl")

    render(parts, "ansicht.png", (-160, -230, 210), (0, 0, 20), 62)
    render(parts, "rueckseite.png", (150, 260, 110), (0, 0, 18), 58)
    render(parts, "schnitt.png", (300, 0, 0), (0, 0, 21), 38, clip=True, size=(1600, 1000))
    render(parts, "innenleben.png", (-160, -230, 210), (0, 0, 12), 58,
           hide=("gehaeuse", "schalter", "schrauben"))
    render(parts, "explosion.png", (-170, -260, 130), (0, 0, 82), 118, offsets=EXPLODE, size=(1400, 1700))


if __name__ == "__main__":
    main()
