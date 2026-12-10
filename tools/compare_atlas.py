"""Reproduce the atlas comparison and save the selected recipes."""
import argparse
from itertools import combinations
import json
from pathlib import Path
from statistics import mean
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "atelier"))
from palace_atlas import _hall_difference, _hall_signature, search_atlas
from palace_carving import CARVING_LANGUAGES
from palace_free import read_recipe
from palace_ornament import decorate_panel
from palace_plan import _palace_mask
from palace_room import RoomMeshes


def describe(result):
    cells = result["cells"]
    signatures = []
    for cell in cells:
        plan = cell["plan"]
        allowed = set(cell["visible_fields"])
        visible = dict(plan, layout=[p for p in plan["layout"] if p["id"] in allowed])
        signatures.append(_hall_signature(plan, _palace_mask(visible)))
    distances = [_hall_difference(a, b) for a, b in combinations(signatures, 2)]
    shape_distances = [(_hall_difference(a, b)-.19*(a[5]!=b[5]))/.81
                       for a, b in combinations(signatures, 2)]
    return {
        "drafts": result["attempts"],
        "accepted": result["accepted"],
        "valid_cells": len(cells),
        "wall_structures": len({p[0] for p in signatures}),
        "vault_structures": len({p[3] for p in signatures}),
        "ornament_languages": len({p[5] for p in signatures}),
        "mean_pair_distance": round(mean(distances), 6) if distances else None,
        "min_pair_distance": round(min(distances), 6) if distances else None,
        "mean_architecture_distance": round(mean(shape_distances), 6) if shape_distances else None,
        "mean_composition_score": round(mean(c["score"] for c in cells), 6) if cells else None,
    }


def compare_single_panel(style):
    """Change only the geometry language of one panel and sample its central projected relief."""
    width, height, spacing = 2600, 1800, 35
    half_width, half_height = width/2, height/2
    variants = {}
    masks = {}
    for language in CARVING_LANGUAGES:
        room = RoomMeshes(carving=.55)
        decorate_panel(room, "Плафон 1", lambda x,y,z: (x,y,z), width, height, style, 2, 1.15,
                       943107, {"shape": "oval", "motif": "shell", "carving_language": language})
        vertices, faces = room.parts["Плафон 1", "plaster"]
        mask = set()
        for x,y,z in zip(vertices[0::3],vertices[1::3],vertices[2::3]):
            if z > 25 and (x/half_width)**2+(y/half_height)**2 < .72**2:
                mask.add((round(x/spacing),round(y/spacing)))
        masks[language] = mask
        variants[language] = {"triangles": len(faces)//3, "projected_relief_cells": len(mask)}
    for language, mask in masks.items():
        common = mask & masks["woven"]
        total = mask | masks["woven"]
        variants[language]["projected_relief_difference_from_woven"] = round(1.-len(common)/max(1,len(total)),4)
    return {"size_mm": [width,height], "sample_spacing_mm": spacing, "min_relief_mm": 25,
            "center_radius_fraction": .72, "variants": variants}


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recipe", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--seed", type=int, default=943107)
    parser.add_argument("--samples", type=int, default=360)
    parser.add_argument("--runs", type=int, choices=range(1,21), default=1)
    options = parser.parse_args()
    plan = read_recipe(options.recipe)
    size = plan["export"]["size_m"]
    parameters = dict(style=plan["style"], seed=options.seed, samples=options.samples)
    classic = search_atlas(plan["sketch"], size, diverse=False, **parameters)
    diverse = search_atlas(plan["sketch"], size, **parameters)
    options.out.mkdir(parents=True, exist_ok=True)
    for cell in diverse["cells"]:
        example = cell["plan"]
        path = options.out / f"{cell['focus']}-{cell['connection']}.recipe.json"
        save(path, example)
    report = {"seed": options.seed, "size_m": size, "classic": describe(classic),
              "diverse": describe(diverse), "panel_ablation": compare_single_panel(plan["style"])}
    if options.runs > 1:
        cohort = [report.copy()]
        for seed in range(options.seed+1, options.seed+options.runs):
            trial = dict(parameters, seed=seed)
            cohort.append({"seed": seed,
                           "classic": describe(search_atlas(plan["sketch"], size, diverse=False, **trial)),
                           "diverse": describe(search_atlas(plan["sketch"], size, **trial))})
        metrics = ("wall_structures", "vault_structures", "ornament_languages",
                   "mean_architecture_distance", "mean_pair_distance", "min_pair_distance",
                   "mean_composition_score")
        report["runs"] = len(cohort)
        report["cohort"] = {
            mode: {k: round(mean(row[mode][k] for row in cohort if row[mode][k] is not None), 6)
                   for k in metrics}
            for mode in ("classic", "diverse")
        }
    save(options.out / "comparison.json", report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
