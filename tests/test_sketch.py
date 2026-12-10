import gc
import hashlib
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "atelier"))

from palace_atlas import compose_atlas, revise_ceiling, search_atlas
from palace_free import _recipe_from_json
from palace_room import build_palace
from palace_sketch import SketchSurface, default_motif, project_sketch_point


SIZE = (7., 5.6, 4.5)
GUIDES = [[[.17, -.22], [.30, -.10], [.34, .10], [.42, .20], [.48, .32], [.28, .53]]]


def mesh_signature(room, prefix):
    selected = {}
    for key, (vertices, triangles) in room.parts.items():
        if key[0].startswith(prefix):
            digest = hashlib.sha256(vertices)
            digest.update(triangles)
            selected[key] = digest.hexdigest()
    return selected


class SketchTests(unittest.TestCase):
    def test_atlas_replays_six_structurally_distinct_cells(self):
        source = {"guides": GUIDES, "motif": default_motif()}
        atlas = search_atlas(source, SIZE, seed=9421, samples=150)
        cells = atlas["cells"]
        replay = search_atlas(source, SIZE, seed=9421, samples=150)
        self.assertEqual(len(cells), 6)
        self.assertEqual([(c["focus"], c["connection"], c["score"], c["plan"]["seed"]) for c in cells],
                         [(c["focus"], c["connection"], c["score"], c["plan"]["seed"]) for c in replay["cells"]])
        a = cells[0]["plan"]
        b = cells[-2]["plan"]
        combined = _recipe_from_json(json.loads(json.dumps(compose_atlas(a, b))))
        self.assertEqual(combined["wall_bays"], a["wall_bays"])
        self.assertEqual(combined["architecture"], a["architecture"])
        self.assertEqual(combined["zones"]["ceiling"]["layout"], b["layout"])
        self.assertEqual(combined["sketch"], b["sketch"])

    def test_center_revision_preserves_portal_and_curved_join(self):
        sketch = {"guides": GUIDES, "motif": default_motif()}
        atlas = search_atlas(sketch, SIZE, seed=9421, samples=150)
        original = next(c["plan"] for c in atlas["cells"] if c["focus"] == "center"
                        and c["connection"] == "continuous")
        revision = _recipe_from_json(revise_ceiling(original, "Освободи центр потолка. Оставь лепнину над дверью."))
        size = tuple(m * 1000 for m in SIZE)
        kwargs = dict(detail=1, painting=False, carving_pct=55)
        before = build_palace(original, size, **kwargs)
        portal = mesh_signature(before, ("Портал", "Переход"))
        ceiling = mesh_signature(before, ("Плафон", "Потолок"))
        del before
        gc.collect()
        after = build_palace(revision, size, **kwargs)
        self.assertTrue(any("эскиз" in key[0] for key in portal))
        self.assertEqual(portal, mesh_signature(after, ("Портал", "Переход")))
        self.assertNotEqual(ceiling, mesh_signature(after, ("Плафон", "Потолок")))
        x_clear, y_clear = size[0] * .06, size[1] * .06
        for (zone, material), (vertices, _) in after.parts.items():
            if zone.startswith(("Плафон", "Потолок")) and material != "body":
                self.assertFalse(any(abs(vertices[i]) < x_clear and abs(vertices[i+1]) < y_clear
                                     for i in range(0, len(vertices), 3)), zone)

    def test_project_guide_across_tangencies(self):
        size = tuple(m * 1000 for m in SIZE)
        surface = SketchSurface(size)
        for point in ([0.37, -.2], [-.23, .05], [.4, .55]):
            projected = project_sketch_point(surface.frame(*surface.uv(point)), size)
            for expected, actual in zip(point, projected):
                self.assertAlmostEqual(expected, actual)


if __name__ == "__main__":
    unittest.main()
