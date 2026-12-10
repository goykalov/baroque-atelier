from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "atelier"))

from palace_atlas import (
    ATLAS_FOCUS, ATLAS_SEAMS, ATLAS_SIZE, _native_motif_values, _visible_fields, atlas_focus,
    compose_atlas, revise_ceiling, search_atlas,
)
from palace_free import _recipe_from_json
from palace_sketch import SketchSurface, default_motif


SKETCH = {
    "guides": [[[-.30, -.32], [-.23, 0], [-.13, .22], [-.15, .41]],
               [[.32, -.32], [.23, 0], [.13, .22], [.15, .41]]],
}


class SketchAtlasTests(unittest.TestCase):
    def test_six_cells_and_monotonic_search(self):
        quick = search_atlas(SKETCH, seed=707, samples=120)
        long = search_atlas(SKETCH, seed=707, samples=480)
        keys = {(focus, seam) for focus in ATLAS_FOCUS for seam in ATLAS_SEAMS}

        def rank(atlas):
            scores = {}
            for entry in atlas["cells"]:
                plan = entry["plan"]
                profile = atlas_focus(_visible_fields(plan, plan["sketch"], ATLAS_SIZE))
                self.assertEqual(profile, entry["focus"])
                self.assertEqual(plan["sketch"]["seam"], entry["connection"])
                scores[(entry["focus"], entry["connection"])] = entry["best_score"]
            return scores

        before, after = rank(quick), rank(long)
        self.assertEqual(set(before), keys)
        self.assertEqual(set(after), keys)
        self.assertTrue(all(after[cell] >= before[cell] for cell in keys))

    def test_diverse_atlas_shortlists_distinct_ornament_within_quality_floor(self):
        atlas = search_atlas(SKETCH, seed=943107, samples=360)
        cells = atlas["cells"]
        self.assertEqual(len(cells), 6)
        self.assertGreaterEqual(len({entry["plan"]["carving_language"] for entry in cells}), 3)
        for entry in cells:
            self.assertLessEqual(entry["best_score"] - entry["score"], .075001)
            self.assertEqual(_recipe_from_json(entry["plan"])["carving_language"],
                             entry["plan"]["carving_language"])

    def test_combination_and_ceiling_edit_roundtrip_with_portal_lock(self):
        atlas = search_atlas(SKETCH, seed=707)
        wall_plan, roof_plan = atlas["cells"][0]["plan"], atlas["cells"][-1]["plan"]
        mixed = compose_atlas(wall_plan, roof_plan, bridge="walls")
        self.assertEqual(mixed["sketch"], wall_plan["sketch"])
        self.assertEqual(mixed["zones"]["ceiling"]["layout"], roof_plan["layout"])
        mixed = _recipe_from_json(mixed)
        revised = revise_ceiling(mixed, "Освободи центр потолка. Сохрани лепнину над дверью.")
        revised = _recipe_from_json(revised)
        self.assertEqual(revised["sketch"]["guides"], mixed["sketch"]["guides"])
        self.assertEqual(revised["sketch"]["motif"], mixed["sketch"]["motif"])
        self.assertEqual(revised["wall_shape"], mixed["wall_shape"])
        self.assertEqual(revised["wall_bays"], mixed["wall_bays"])
        surface = SketchSurface(tuple(v * 1000 for v in ATLAS_SIZE))
        keepout, = revised["sketch"]["keepouts"]
        u, v = surface.roof_point(0, 0)
        x, y = surface.normalize(u, v)
        self.assertLess(min(p[0] for p in keepout), x)
        self.assertGreater(max(p[0] for p in keepout), x)
        self.assertLess(min(p[1] for p in keepout), y)
        self.assertGreater(max(p[1] for p in keepout), y)

    def test_solid_protected_band_prevents_continuous_junction(self):
        guarded = dict(SKETCH, keepouts=[[[-1., .01], [1., .01], [1., .045], [-1., .045]]])
        atlas = search_atlas(guarded, seed=707)
        self.assertEqual({entry["focus"] for entry in atlas["cells"]}, set(ATLAS_FOCUS))
        self.assertTrue(all(entry["connection"] == "articulated" for entry in atlas["cells"]))

    def test_native_motif_clamps_numeric_limits_and_rejects_foreign_controls(self):
        recipe = default_motif("shell", 10)
        recipe["controls"].update(reach=9.5, opening=120, flutes=9.8)
        fixed = _native_motif_values(recipe, 19, "shell")
        self.assertEqual(fixed["seed"], 19)
        self.assertEqual(fixed["controls"]["reach"], 1.45)
        self.assertEqual(fixed["controls"]["opening"], 115)
        self.assertEqual(fixed["controls"]["flutes"], 10)
        recipe["controls"]["order"] = 2
        with self.assertRaises(ValueError):
            _native_motif_values(recipe, 19, "shell")


if __name__ == "__main__":
    unittest.main()
