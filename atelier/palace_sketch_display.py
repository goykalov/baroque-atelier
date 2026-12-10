import hashlib
import json
import os
from pathlib import Path
import tempfile

import System
from Grasshopper.Kernel.Special import GH_NumberSlider
from System.Drawing import PointF
from System.Windows.Forms import DialogResult, SaveFileDialog


def _rhino_sketch_curves(port, inverse, size, closed=False):
    shapes = []
    for source in port.Sources:
        for data in source.VolatileData.AllData(True):
            curve = getattr(data, "Value", None)
            if curve is None or not curve.IsValid:
                raise ValueError("Выберите корректную кривую Rhino")
            if closed and not curve.IsClosed:
                raise ValueError("Защищённый контур должен быть замкнут")
            count = 32 if closed else 40
            parameters = curve.DivideByCount(count, True)
            if parameters is None:
                raise ValueError("Не удалось разбить кривую эскиза")
            path = []
            for index in range(count if closed else count + 1):
                point = curve.PointAt(parameters[index])
                point.Transform(inverse)
                uv = project_sketch_point((point.X, point.Y, point.Z), size)
                if not path or uv != path[-1]:
                    path.append(uv)
            if closed and len(path) > 1 and path[0] == path[-1]:
                path.pop()
            shapes.append(path)
    return shapes


def _rhino_sketch_controls(node, doc, motif):
    port = node.Params.Input[18]
    wanted = motif_controls(motif) if motif else ()
    owner = "Barocco Atelier ∷ " + str(node.InstanceGuid) + " ∷ "
    digest = hashlib.sha256(json.dumps(motif, sort_keys=True).encode()).hexdigest()[:16]
    tag = owner + digest + " ∷ "
    attached = {control.Description[len(tag):]: control for control in port.Sources
                if isinstance(control, GH_NumberSlider) and control.Description.startswith(tag)}
    owned = [control for control in doc.Objects if isinstance(control, GH_NumberSlider)
             and control.Description.startswith(owner)]
    if set(attached) != {key for key, *_ in wanted} or len(owned) != len(attached):
        def update(d):
            if node.OnPingDocument() != d:
                return
            for control in owned:
                if control not in attached.values():
                    d.RemoveObject(control, False)
            for index, (key, label, low, high) in enumerate(wanted):
                if key in attached:
                    continue
                control = GH_NumberSlider()
                control.NickName = label
                control.Description = tag + key
                control.Slider.Minimum = System.Decimal(float(low))
                control.Slider.Maximum = System.Decimal(float(high))
                control.Slider.DecimalPlaces = 0 if key in ("order", "flutes", "bands") else 2
                control.SetSliderValue(System.Decimal(float(motif["controls"][key])))
                control.CreateAttributes()
                control.Attributes.Pivot = PointF(1350, 490 + 47 * index)
                d.AddObject(control, False)
                port.AddSource(control)
            d.Modified()
            node.ExpireSolution(False)
        doc.ScheduleSolution(20, update)
    if motif:
        result = dict(motif["controls"])
        for key, control in attached.items():
            value = System.Decimal.ToDouble(control.CurrentValue)
            result[key] = int(round(value)) if key in ("order", "flutes", "bands") else value
        return motif_checked(dict(motif, controls=result))


def _rhino_apply_sketch(active, node, doc, placement, size):
    sketch = active.get("sketch")
    success, inverse = placement.TryGetInverse()
    if not success:
        raise ValueError("Не удалось определить систему координат зала")
    guides = _rhino_sketch_curves(node.Params.Input[16], inverse, size)
    protected = _rhino_sketch_curves(node.Params.Input[17], inverse, size, closed=True)
    if sketch or guides or protected:
        prepared = dict(sketch or {"guides": [], "keepouts": [],
                                    "motif": default_motif(seed=active["seed"])})
        if guides:
            prepared["guides"] = guides
        if protected:
            prepared["keepouts"] = protected
        prepared = sketch_checked(prepared)
        prepared["motif"] = _rhino_sketch_controls(node, doc, prepared["motif"])
        active["sketch"] = prepared
    else:
        _rhino_sketch_controls(node, doc, None)


def _rhino_sketch_batch(active, settings, placement, scan, painted, textures, cached):
    sketch = active["sketch"]
    # Moving a guide or changing its motif leaves the load-bearing room and the
    # legacy ornament paths intact. Changes to protected contours rebuild both.
    base_plan = dict(active, sketch={"keepouts": sketch["keepouts"]})
    base_stamp = hashlib.sha256(json.dumps((base_plan, *settings[1:]), ensure_ascii=False,
                                          sort_keys=True).encode()).hexdigest()
    if cached is None or cached[0] != base_stamp:
        _, size, _, detail, depth, leaves, carving, gold, *_ = settings
        base = build_palace(base_plan, size, detail, depth/100, leaves/100, gold/100,
                            scan is not None, painted, carving_pct=carving, defer_sketch=True)
        saved = room_meshes(base, active["style"], placement, scan, textures)
        cached = (base_stamp, saved, base.carving, base.sketch_mount)
    _, saved, carving, mount = cached
    relief = RoomMeshes(gilded=False, carving=carving)
    carve_sketch(relief, sketch, *mount)
    addition = room_meshes(relief, active["style"], placement)
    return tuple(first + second for first, second in zip(saved, addition)), cached


def _rhino_save_effective_recipe(active, settings):
    dialog = SaveFileDialog()
    try:
        dialog.Title = "Сохранить рецепт с эскизом"
        dialog.Filter = "Рецепт зала (*.recipe.json)|*.recipe.json"
        dialog.FileName = "hall.recipe.json"
        if dialog.ShowDialog() != DialogResult.OK:
            return ""
        path = Path(str(dialog.FileName))
    finally:
        dialog.Dispose()
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".json",
                                         dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            json.dump(dict(active, export=settings), file, ensure_ascii=False, indent=2)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return " · сохранён " + path.name
