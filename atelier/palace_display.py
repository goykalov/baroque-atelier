import hashlib
import os
import scriptcontext as sc


def geometric_input(index):
    port = ghenv.Component.Params.Input[index]
    return next((getattr(value, "Value", value) for src in port.Sources
                 for value in src.VolatileData.AllData(True) if value is not None), None)


def display_room():
    active = json.loads(str(archive)).get("plan")
    if active is None:
        return "Нажмите «Найти новый зал»" if "_PALACE_ARCHITECTURE_RELEASE" in globals() else "Нажмите «Новый ветвящийся зал»" if "growth_pct" in globals() else "Нажмите «Новый пышный зал»"
    ceiling = active.get("zones",{}).get("ceiling",active)
    if "growth_pct" in globals():
        for target in [active] if active is ceiling else [active,ceiling]:
            if not target.get("dense"):
                continue
            options = target["dense"]
            if float(growth_pct) != 100.:
                options["growth"] = max(.45, min(1.6, options["growth"]*float(growth_pct)/100))
            if str(branch_levels) in ("3","4"):
                options["order"] = int(branch_levels)
    rd = Rhino.RhinoDoc.ActiveDoc
    if rd is None:
        raise ValueError("Откройте документ Rhino")
    node = ghenv.Component
    owner = str(node.InstanceGuid)
    doc = node.OnPingDocument()
    size, placement = room_transform(rd, (float(length_mm), float(width_mm), float(height_mm)), geometric_input(8))
    sketch_graph = "_rhino_apply_sketch" in globals()
    if sketch_graph:
        _rhino_apply_sketch(active, node, doc, placement, size)
    scan = geometric_input(9)
    picture = os.path.join(os.path.dirname(doc.FilePath or ""), "fresco.jpg")
    paint_enabled=str(painting).lower()=="true"
    if "paintings" in ceiling:
        painted=ceiling["paintings"] if paint_enabled else {}
        textures=palace_art_paths(active,os.path.dirname(doc.FilePath or "")) if paint_enabled else {}
    else:
        painted=paint_enabled and os.path.isfile(picture)
        textures={"fresco":picture} if painted else {}
    carving = float(carving_pct) if str(globals().get("carved",False)).lower()=="true" else None
    settings = (active, size, str(placement), int(float(detail)), float(depth), float(leaves),carving,
                float(gold), scan.DataCRC(0) if scan is not None else None,
                [(k,str(p),os.path.getmtime(p)) for k,p in textures.items()])
    stamp = hashlib.sha256(json.dumps(settings, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    key = ("palace-ultra-room", owner, rd.RuntimeSerialNumber)
    cache = sc.sticky.get(key)
    if cache is None or cache[0] != stamp:
        base_cache = None
        if sketch_graph and active.get("sketch"):
            # Keep one base batch for live editing, even when several GH
            # documents have been opened in this Rhino session.
            previous_key, previous_base = sc.sticky.get("palace-sketch-preview", (None, None))
            if previous_key != key:
                previous_base = None
            meshes, base_cache = _rhino_sketch_batch(active, settings, placement, scan, painted, textures, previous_base)
        else:
            built = build_palace(active, size, int(float(detail)), float(depth)/100, float(leaves)/100,
                                float(gold)/100, scan is not None, painted, carving_pct=carving)
            meshes = room_meshes(built, active["style"], placement, scan, textures)
        publish_palace(rd, owner, stamp, meshes, textures)
        count = sum(mesh.Faces.Count for mesh in meshes[0])
        if cache is None or cache[2] != active["seed"]:
            palace_camera(rd, size, placement)
        if base_cache is not None:
            sc.sticky["palace-sketch-preview"] = (key, base_cache)
        sc.sticky[key] = (stamp, count, active["seed"])
    if str(view).lower() == "true":
        palace_camera(rd, size, placement)
    count = sc.sticky[key][1]
    finish = "" if carving is None else " · формула "+str(round(carving))+" %"
    if sketch_graph:
        if active.get("sketch"):
            finish += " · направляющих: " + str(len(active["sketch"]["guides"]))
        save_key = ("palace-recipe-save", owner, doc.RuntimeID)
        down = str(save_sketch).lower() == "true"
        first_press = down and not sc.sticky.get(save_key, False)
        sc.sticky[save_key] = down
        if first_press:
            finish += _rhino_save_effective_recipe(active, {
                "size_m": tuple(axis / 1000 for axis in size),
                "detail": int(float(detail)), "relief": float(depth)/100,
                "foliage_delta": float(leaves)/100, "gilding_delta": float(gold)/100,
                "carving_pct": carving, "painting": paint_enabled,
            })
    return "{} · {} полей · {:,} треугольников{}".format(active["title"], len(ceiling["layout"]), count, finish).replace(",", " ")


try:
    status = display_room()
except Exception as error:
    status = "Ошибка · " + str(error)
