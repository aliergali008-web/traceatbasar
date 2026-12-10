import math
import runpy
import struct
from collections import Counter
from pathlib import Path

mesh = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/terrain_mesh.py"))


def test_asymmetric_terrain_is_closed_and_faces_outward():
    grid = {"nx": 3, "ny": 2, "heights": [20, 21, 22, 23, 24, 25], "step_m": 4, "crs": "EPSG:32642"}
    faces = list(mesh["terrain_facets"](grid, 10))
    assert faces[0] == ((0, 4, 0), (0, 0, 30), (4, 0, 40))
    assert len(faces) == 4 + 3 * 6
    edges = Counter()
    for i, face in enumerate(faces):
        a, b, c = face
        edges.update(((a, b), (b, c), (c, a)))
        normal = struct.unpack("<12fH", mesh["facet_record"](face))[:3]
        assert math.isclose(math.hypot(*normal), 1, rel_tol=1e-6)
        if i < 4:
            assert normal[2] > 0
        elif all(point[2] == -4 for point in face):
            assert normal == (0, 0, -1)
        else:
            assert normal[2] == 0
            assert normal[0] * (a[0] - 4) + normal[1] * (a[1] - 2) > 0
    assert all(count == edges[b, a] == 1 for (a, b), count in edges.items())
