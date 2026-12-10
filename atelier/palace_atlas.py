"""Explore materially different hall compositions around a saved sketch."""
import copy
import math
import random
import re
import subprocess
import time
from palace_plan import PALACE_PROFILES, _palace_check_intent, _palace_mask, _palace_native_files, _palace_similarity
from palace_carving import CARVING_LANGUAGES
from palace_search import (
    _hall_compile, _hall_hard_intent, _hall_json_response, _hall_random_spec, _hall_score,
    edit_hall_zone, validate_hall_layout,
)
from palace_sketch import (
    SketchSurface, _sketch_line, default_motif, motif_checked, motif_controls, sketch_checked,
    sketch_clearance,
)


ATLAS_FOCUS = {"center": "Центр", "axis": "Ось", "corners": "Углы"}
ATLAS_SEAMS = {"continuous": "Непрерывный переход", "articulated": "Выраженный карниз"}
ATLAS_FAMILIES = ("acanthus", "shell", "rib")
ATLAS_SIZE = (12., 8.5, 6.8)
_INTEGER_CONTROLS = {"order", "flutes", "bands"}
_ATLAS_LAYOUTS = {"center": ("radial", "procession", "islands"),
                  "axis": ("procession", "banded", "cross"), "corners": ("diagonal", "islands")}


def _checked_size(size_m):
    size = tuple(float(value) for value in size_m)
    if (len(size) != 3 or not all(math.isfinite(value) for value in size)
            or not 3.4 <= min(size[:2]) <= max(size[:2]) <= 18
            or not 2.7 <= size[2] <= 8):
        raise ValueError("Размер зала должен быть 3,4–18 м по плану и 2,7–8 м по высоте")
    return size


def _area(field):
    return field["rx"] * field["ry"]


def atlas_focus(fields):
    """Classify a ceiling by its dominant field and occupied axes."""
    principal = max(fields, key=_area)
    x, y = abs(principal["x"]), abs(principal["y"])
    aspect = max(principal["rx"], principal["ry"]) / min(principal["rx"], principal["ry"])
    if min(x, y) >= .40:
        return "corners"
    if max(x, y) < .20 and aspect < 1.65:
        return "center"
    return "axis"


def _strengthen_corners(plan):
    """Give the four corner panels a larger area than the center."""
    fields = plan["layout"]
    corners = [p for p in fields if min(abs(p["x"]), abs(p["y"])) >= .40]
    if not corners:
        return
    principal_area = max(_area(p) for p in corners)
    for field in fields:
        if field in corners or _area(field) < principal_area:
            continue
        scale = math.sqrt(.78 * principal_area / _area(field))
        field["rx"] = max(.064, field["rx"] * scale)
        field["ry"] = max(.064, field["ry"] * scale)


def _visible_fields(plan, sketch, size_m):
    surface = SketchSurface(tuple(value * 1000 for value in size_m))
    return [field for field in plan["layout"] if surface.field_allowed(field, sketch)]


def _junction_available(sketch, size_m):
    surface = SketchSurface(tuple(value * 1000 for value in size_m))
    margin = 42 + 24 * min(1.34, max(.52, surface.height / 5550)) * sketch["motif"]["controls"]["width"]
    clear = sketch_clearance(surface, sketch, margin)
    slopes = []
    for guide in sketch["guides"]:
        points = tuple(surface.uv(node) for node in guide)
        if min(v for _, v in points) < 0 and max(v for _, v in points) > surface.cove:
            slopes.append(points)
    if not slopes:
        raise ValueError("Для сравнения переходов соедините направляющей стену и плоскую часть потолка")
    for guide in slopes:
        if sketch["motif"]["mirror"]:
            paths = (guide, tuple((-u, v) for u, v in guide))
        else:
            paths = (guide,)
        for path in paths:
            start = end = False
            for u, v in _sketch_line(path, (0., surface.cove)):
                if abs(u) >= surface.b - surface.radius - margin or not clear(u, v):
                    start = end = False
                else:
                    start |= v <= 0
                    end |= v >= surface.cove
                if start and end:
                    return True
    return False


def _field_clearance(fields, size_m):
    """Reward room for carved profiles around the framing and between fields."""
    length, width, height = size_m
    cove = min(height * .115, min(length, width) * .075)
    span_x, span_y = length / 2 - cove, width / 2 - cove
    edge = min(min(span_x * (1 - abs(p["x"]) - p["rx"]),
                   span_y * (1 - abs(p["y"]) - p["ry"])) for p in fields)
    between = [
        max(span_x * (abs(p["x"] - q["x"]) - p["rx"] - q["rx"]),
            span_y * (abs(p["y"] - q["y"]) - p["ry"] - q["ry"]))
        for i, p in enumerate(fields) for q in fields[:i]
    ]
    return .045 * max(0., min(1., min(edge, *between) / .16 if between else edge / .16))


def _refine_fields(layout, rng):
    """Alter one profile's width and height, retaining reflected partners."""
    result = copy.deepcopy(layout)
    target = rng.choice(result)
    axes = ("x", "y")
    factors = tuple(rng.uniform(.85, 1.15) for _ in axes)
    for field in result:
        is_partner = all(abs(abs(field[axis]) - abs(target[axis])) < .018 for axis in axes)
        if is_partner:
            for axis, scale in zip(axes, factors):
                radius = "r" + axis
                field[radius] = round(max(.064, min(1. - abs(field[axis]), field[radius] * scale)), 6)
    return result


def _hall_signature(plan, mask):
    wall = plan.get("architecture", {})
    roof = plan.get("zones", {}).get("ceiling", plan)
    return (wall.get("walls"), wall.get("section"), plan["wall_bays"],
            roof.get("architecture", {}).get("ceiling"), roof.get("pattern"),
            roof.get("carving_language", "woven"), mask)


def _hall_difference(a, b):
    return (.20*(a[0]!=b[0])+.10*(a[1]!=b[1])+.08*min(1.,abs(a[2]-b[2])/2)
            +.15*(a[3]!=b[3])+.09*(a[4]!=b[4])+.19*(a[5]!=b[5])
            +.19*(1.-_palace_similarity(a[6], b[6])))


def _diverse_atlas(cells, pools, history, size_m):
    archived = []
    for plan in history[-12:]:
        roof = plan.get("zones", {}).get("ceiling", plan)
        fields = _visible_fields(roof, plan["sketch"], size_m) if "sketch" in plan else roof["layout"]
        archived.append(_hall_signature(plan, _palace_mask(dict(roof, layout=fields))))

    chosen = []
    for key in sorted(cells, key=lambda k: (-cells[k]["score"], k)):
        maximum = cells[key]["score"]
        # A weak composition cannot win purely by looking unusual.
        eligible = [(entry, sig) for entry, sig in pools[key].values()
                    if entry["score"] >= maximum-.075]
        def rank(choice):
            entry, sig = choice
            distance = min((_hall_difference(sig, old) for old in chosen), default=.80)
            freshness = min((_hall_difference(sig, old) for old in archived), default=.80)
            return entry["score"]+.37*distance+.19*freshness

        entry, sig = max(eligible, key=rank)
        entry["best_score"] = round(maximum, 6)
        entry["plan"]["carving_language"] = sig[5]
        chosen.append(sig)
        cells[key] = entry


def search_atlas(sketch, size_m=ATLAS_SIZE, *, style="bavarian", seed=0, samples=120,
                 seconds=None, prompt="", progress=None, finish=None, diverse=True, history=()):
    """Keep the highest-scoring feasible layout in each focus × junction cell.

    Use a fixed trial count for replay or a time limit for exploratory runs.
    """
    size_m = _checked_size(size_m)
    sketch = sketch_checked(sketch)
    if style not in (*PALACE_PROFILES, "random"):
        raise ValueError("Выберите художественную школу для атласа")
    if not 1 <= samples <= 100_000 or seconds is not None and not 0 < seconds <= 3600:
        raise ValueError("Нужно от 1 до 100 000 проб или до 3600 секунд")
    connected = _junction_available(sketch, size_m)
    progress = progress or (lambda _: None)
    finish = finish or (lambda: False)
    rng = random.Random(seed)
    if style == "random":
        style = rng.choice(tuple(PALACE_PROFILES))
    start = time.monotonic()
    last_progress = start - 1
    deadline = None if seconds is None else start + seconds
    cells, winners, pools, improvements = {}, {}, {}, []
    tried = accepted = refinements = refined_winners = 0
    briefs_have_constraints = _hall_hard_intent(prompt)

    while not finish() and (tried < samples if deadline is None else time.monotonic() < deadline):
        focus_hint = tuple(ATLAS_FOCUS)[tried % len(ATLAS_FOCUS)]
        seam = tuple(ATLAS_SEAMS)[(tried // len(ATLAS_FOCUS)) % len(ATLAS_SEAMS)]
        spec = _hall_random_spec(rng)
        spec["layout"] = rng.choice(_ATLAS_LAYOUTS[focus_hint])
        trial_seed = rng.randrange(2**31)
        cell_hint = (focus_hint, seam)
        incumbent = winners.get(cell_hint)
        phase = (tried // 6) % (4 if deadline is not None else 2)
        refine_layout = incumbent is not None and phase >= 2
        if refine_layout:
            refinements += 1
        elif incumbent and phase == 1:
            # Keep the silhouette and adjust one architectural variable on the
            # next visit. Alternate local improvement with new compositions.
            champion, trial_seed = incumbent
            change = rng.choice(("bays", "order", "reach", "asymmetry", "section", "ceiling"))
            spec = dict(champion, **{change: spec[change]})
        tried += 1
        if seam == "continuous" and not connected:
            continue
        trial_sketch = dict(sketch, seam=seam)
        try:
            if refine_layout:
                # The detailed pass retains previously accepted plan structure.
                current = cells[cell_hint]["plan"]
                plan = dict(current, layout=_refine_fields(current["layout"], rng))
                spec, trial_seed = incumbent
            else:
                plan = _hall_compile(spec, style, trial_seed, prompt, None, [], size_m)
                if focus_hint == "corners" and not briefs_have_constraints:
                    _strengthen_corners(plan)
            validate_hall_layout(plan["layout"])
            visible = _visible_fields(plan, trial_sketch, size_m)
            if visible:
                # The design and score both see the geometry that will survive the mask.
                scoring_plan = dict(plan, layout=visible)
                _palace_check_intent(scoring_plan, prompt)
                focus = atlas_focus(visible)
                key = (focus, seam)
                mask = _palace_mask(scoring_plan)
                score = _hall_score(scoring_plan, [], mask, [], size_m, "hall")
                if deadline is not None:
                    score += _field_clearance(visible, size_m)
                # Favour a ceiling structure that expresses the selected junction.
                inward = plan["architecture"]["ceiling"] in ("woven", "rib_vault", "garlands")
                if inward == (seam == "continuous"):
                    score += .035
                entry = cells.get(key)
                accepted += 1
                if diverse:
                    language = tuple(CARVING_LANGUAGES)[(trial_seed >> 9) % len(CARVING_LANGUAGES)]
                    signature = _hall_signature(dict(plan, carving_language=language), mask)
                    pool = pools.setdefault(key, {})
                    structure = signature[:6]
                    if structure not in pool or score > pool[structure][0]["score"]:
                        if len(pool) < 24 or structure in pool or score > min(p[0]["score"] for p in pool.values()):
                            pool[structure] = ({"focus": focus, "connection": seam, "score": score,
                                               "visible_fields": [p["id"] for p in visible],
                                               "plan": dict(plan, sketch=trial_sketch)}, signature)
                            if len(pool) > 24:
                                del pool[min(pool, key=lambda k: pool[k][0]["score"])]
                if entry is None or score > entry["score"]:
                    plan["sketch"] = copy.deepcopy(trial_sketch)
                    plan["export"] = {"size_m": list(size_m), "detail": 2,
                                      "relief": 1.15, "carving_pct": 55, "painting": False}
                    cells[key] = {"focus": focus, "connection": seam, "score": score,
                                  "visible_fields": [p["id"] for p in visible],
                                  "plan": plan}
                    winners[key] = (spec, trial_seed)
                    improvements.append((tried, round(time.monotonic() - start, 3), focus,
                                         seam, round(score, 6)))
                    refined_winners += int(refine_layout)
        except ValueError:
            # A trial can self-overlap or contradict a strict textual constraint.
            pass
        now = time.monotonic()
        if now - last_progress >= 1:
            elapsed = int(now - start)
            progress(f"Атлас · {len(cells)}/6 ячеек · {tried} проб · {elapsed} с")
            last_progress = now

    if diverse:
        _diverse_atlas(cells, pools, history, size_m)
    entries = [cells[(focus, seam)] for focus in ATLAS_FOCUS for seam in ATLAS_SEAMS
               if (focus, seam) in cells]
    elapsed = round(time.monotonic() - start, 2)
    for entry in entries:
        entry["score"] = round(entry["score"], 6)
        entry["plan"]["search"] = {"method": "sketch_atlas", "attempts": tried,
                                    "elapsed_s": elapsed, "score": entry["score"],
                                    "focus": entry["focus"], "connection": entry["connection"],
                                    "budget_s": seconds, "field_refinements": refinements}
        entry["plan"].setdefault("export", {"size_m": list(size_m), "detail": 2,
                                           "relief": 1.15, "carving_pct": 55, "painting": False})
    return {"cells": entries, "attempts": tried, "accepted": accepted,
            "elapsed_s": elapsed, "size_m": size_m, "field_refinements": refinements,
            "refined_winners": refined_winners, "improvements": improvements}


def compose_atlas(walls, ceiling, *, bridge="ceiling"):
    """Combine two atlas recipes; the crossing ornament comes from one recipe."""
    if walls["style"] != ceiling["style"]:
        raise ValueError("Для смешивания выберите два зала одной школы")
    if bridge not in ("walls", "ceiling"):
        raise ValueError("Выберите источник орнамента на карнизе")
    wall_size = _checked_size(walls.get("export", {}).get("size_m", ATLAS_SIZE))
    roof_size = _checked_size(ceiling.get("export", {}).get("size_m", ATLAS_SIZE))
    if wall_size != roof_size:
        raise ValueError("У стен и потолка должны совпадать габариты")
    result = copy.deepcopy(walls)
    source = ceiling.get("zones", {}).get("ceiling", ceiling)
    roof = {k: copy.deepcopy(v) for k, v in source.items() if k not in ("zones", "sketch")}
    result.setdefault("zones", {})["ceiling"] = roof
    result["sketch"] = sketch_checked((ceiling if bridge == "ceiling" else walls).get("sketch", {}))
    result["title"] = f'{walls["title"].split(" · ")[0]} · {roof["title"].split(" · ")[-1]}'
    result["zone_edit"] = {"target": "ceiling", "prompt": "Объединение вариантов атласа"}
    return result


def _motif_schema(family=None):
    variants = []
    for name in (family,) if family else ATLAS_FAMILIES:
        controls = {}
        for key, _, lo, hi in motif_controls(default_motif(name)):
            if key in _INTEGER_CONTROLS or key in ("angle", "opening"):
                controls[key] = {"type": "integer", "minimum": lo, "maximum": hi}
            else:
                # Enumerations keep decimal values within their intended scale
                # in llama.cpp. Saved recipes and UI edits remain continuous.
                controls[key] = {"enum": [round(lo + i * (hi - lo) / 10, 3) for i in range(11)]}
        variants.append({
            "type": "object",
            "properties": {"family": {"const": name},
                           "controls": {"type": "object", "properties": controls,
                                        "required": list(controls), "additionalProperties": False},
                           "mirror": {"type": "boolean"},
                           "attachments": {"type": "array", "minItems": 1, "maxItems": 4,
                               "items": {"type": "object", "properties": {
                                   "shape": {"enum": ["leaf", "curl", "shell"]},
                                   "parent": {"enum": [0, 1, 2, 3]},
                                   "angle": {"enum": [-75, -45, -25, 0, 25, 45, 75]}},
                                   "required": ["shape", "parent", "angle"], "additionalProperties": False}}},
            "required": ["family", "controls", "mirror", "attachments"], "additionalProperties": False,
        })
    return variants[0] if family else {"anyOf": variants}


def _native_motif_values(data, seed, family):
    proposed = data.get("family")
    if proposed not in ATLAS_FAMILIES or family is not None and proposed != family:
        raise ValueError("Qwen выбрал неизвестное или другое семейство")
    raw = data.get("controls")
    limits = motif_controls(default_motif(proposed))
    if not isinstance(raw, dict) or set(raw) != {key for key, _, _, _ in limits}:
        raise ValueError("Qwen вернул неподходящий набор регуляторов")
    values = {}
    for key, _, lo, hi in limits:
        value = raw[key]
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError("Qwen вернул нечисловое значение регулятора " + key)
        # llama.cpp's decimal grammar permits numbers outside JSON Schema bounds.
        bounded = max(lo, min(hi, value))
        values[key] = round(bounded) if key in _INTEGER_CONTROLS else bounded
    return motif_checked(dict(data, seed=seed, controls=values))


def author_motif(prompt, seed, *, backend="rules", family=None, progress=None, finish=None):
    """Write a reusable numerical ornament recipe from a new brief."""
    if family is not None and family not in ATLAS_FAMILIES:
        raise ValueError("Неизвестное семейство лепнины")
    if backend == "native":
        engine, model = _palace_native_files()
        finish = finish or (lambda: False)
        if progress:
            progress("Qwen · проектирование семейства лепнины")
        instruction = (
            "Design a repeatable Baroque plaster ornament using only the schema. "
            "Acanthus uses branching leaves (order = branching depth, angle = fork angle from 25 to "
            "70 degrees). Shell uses scalloped radial flutes (opening = fan angle from 50 to 115 "
            "degrees, choose 105 to 115 for wide). Rib uses recurrent moulding "
            "traces (split = fork spacing, bands = nested contours). For every family, spacing is "
            "the distance multiplier between motifs, width and reach change proportions, relief "
            "sets molding depth. Mirror balances left and right around the guide at each repeat. "
            "Design the repeat by attaching 1 to 4 leaf, curl or shell shapes. "
            "The main stem is parent 0. Number attachments from 1. The first MUST use parent 0. "
            "Subsequent attachments may use any earlier number. Siblings create a fork. "
            "Choose a profile to suit the user's brief. All fields are necessary. Return JSON."
        )
        schema = _motif_schema(family)
        deadline = time.monotonic() + 180
        correction = ""
        for attempt in range(2):
            remaining = deadline - time.monotonic()
            if finish() or remaining <= 1:
                raise ValueError("Генерация семейства прервана")
            try:
                data = _hall_json_response(engine, model, "Qwen", instruction + correction,
                                           prompt[:1800], {"family_requested": family},
                                           remaining, seed + attempt, remaining, schema, finish)
                return _native_motif_values(data, seed, family)
            except (TypeError, ValueError, AttributeError) as error:
                if attempt:
                    raise ValueError(f"Qwen не собрал рецепт. {error}") from error
                correction = " Correct the previous response. Use valid numbers and only refer to earlier parents."
            except subprocess.TimeoutExpired as error:
                reason = "Генерация семейства прервана" if finish() else "Qwen исчерпал 180 секунд"
                raise ValueError(reason) from error
    if backend != "rules":
        raise ValueError("Выберите локальный Qwen или автономные правила")
    rng = random.Random(seed)
    prompt = prompt.lower()
    pairs = ((r"раков|ракуш|веер|shell|scallop", "shell"),
             (r"реб[рё]|профил|нервюр|rib|groove", "rib"),
             (r"акант|ветв|лист|acanthus|vine", "acanthus"))
    family = family or next((name for pattern, name in pairs if re.search(pattern, prompt)),
                            rng.choice(ATLAS_FAMILIES))
    result = default_motif(family, seed)
    rich = re.search(r"сложн|пышн|густ|детал|ornate|intricate|rich", prompt)
    restrained = re.search(r"редк|сдерж|неглуб|тонк|subtle|sparse|shallow", prompt)
    for key, _, lo, hi in motif_controls(result):
        if key in _INTEGER_CONTROLS:
            value = (hi if rich else lo if restrained else rng.randint(int(lo), int(hi)))
        else:
            center = result["controls"][key]
            offset = (.22 if rich else -.20 if restrained else 0)
            if key == "spacing":
                offset = -offset
            value = round(max(lo, min(hi, center + (hi - lo) * (offset + rng.uniform(-.17, .17)))), 4)
        result["controls"][key] = value
    result["mirror"] = bool(re.search(r"симметр|mirror|symmetr", prompt))
    count = rng.randint(2, 4) if rich else 1 if restrained else rng.randint(1, 3)
    result["attachments"] = [
        {"shape": rng.choice(("leaf", "curl", "shell")), "parent": rng.randint(0, i),
         "angle": rng.choice((-75, -45, -25, 25, 45, 75))}
        for i in range(count)
    ]
    return motif_checked(result)


def revise_ceiling(plan, prompt, *, backend="rules", budget=60, progress=None, finish=None):
    """Rewrite only the ceiling and translate an empty center into a geometric mask."""
    from palace_sketch import project_sketch_point

    size = _checked_size(plan.get("export", {}).get("size_m", ATLAS_SIZE))
    request = prompt.lower()
    clear_center = re.search(
        r"(?:освобод\w*|очист\w*)\s+(?:центр|середин)|"
        r"(?:пуст\w*|свобод\w*)\s+(?:центр|середин)|"
        r"(?:центр\w*|середин\w*)\s+(?:(?:потолка|остав\w*)\s+){0,2}(?:пуст|свобод)|"
        r"(?:clear|empty|open)\s+(?:the\s+)?(?:cent[er]{2}|middle)",
        request,
    )
    brief = prompt + ". Оставь пустой центр потолка." if clear_center else prompt
    revised = edit_hall_zone(plan, "ceiling", brief, backend=backend, budget=budget,
                             progress=progress, finish=finish, size_m=size)
    if clear_center and "sketch" in revised:
        sketch = copy.deepcopy(revised["sketch"])
        mm = tuple(value * 1000 for value in size)
        # A normalized polygon follows the active ceiling dimensions. The
        # flat portion is slightly inset from the envelope at the cove.
        scale_x, scale_y = (mm[0] * .09, mm[1] * .09)
        keepout = [list(project_sketch_point((x * scale_x, y * scale_y, mm[2]), mm))
                   for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        if keepout not in sketch["keepouts"]:
            sketch["keepouts"].append(keepout)
        revised["sketch"] = sketch_checked(sketch)
    revised["zone_edit"]["prompt"] = prompt
    return revised
