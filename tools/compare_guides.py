"""Rebuild three editable guide concepts on the same hall and compare their relief."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "atelier"))
from palace_free import read_recipe
from palace_room import RoomMeshes, build_palace
from palace_sketch import GUIDE_CONCEPTS, carve_sketch, concept_guides, sketch_checked


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recipe", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    source = read_recipe(args.recipe)
    settings = source.get("export", {})
    size = tuple(m*1000 for m in settings.get("size_m", (12.,8.5,6.8)))
    carving = settings.get("carving_pct", 55)
    depth = settings.get("relief", 1.15)
    prepared = dict(source, sketch=sketch_checked(source.get("sketch", {})))
    shared = build_palace(prepared, size, detail=1, relief=depth, painting=False,
                          carving_pct=carving, defer_sketch=True)
    surface, _, _, _, _ = shared.sketch_mount
    results = {}
    for key, name in GUIDE_CONCEPTS.items():
        guides = concept_guides(prepared,size,key)
        sketch = sketch_checked(dict(prepared["sketch"], guides=guides, seam="continuous",
                                    motif=dict(prepared["sketch"]["motif"], mirror=False)))
        relief = RoomMeshes(gilded=False, carving=shared.carving)
        carve_sketch(relief, sketch, *shared.sketch_mount)
        counts = Counter()
        for (zone, _), (_, faces) in relief.parts.items():
            counts[zone.split(" · ")[0]] += len(faces)//3
        unfolded_lengths = [sum(math.dist(surface.uv(a),surface.uv(b)) for a,b in zip(line,line[1:]))
                            for line in guides]
        results[key] = {"guide_lengths_m": [round(length/1000,3) for length in unfolded_lengths],
                        "guide_pieces": relief.carved_pieces, "triangles_by_zone": dict(counts)}
        export = dict(settings, size_m=[m/1000 for m in size], painting=False,
                      carving_pct=carving, relief=depth, detail=1)
        save(args.out/f"{key}.recipe.json", dict(prepared,sketch=sketch,export=export,
                                                title=f"{source['title']} · {name.lower()}"))
    save(args.out/"guide-comparison.json", results)
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
