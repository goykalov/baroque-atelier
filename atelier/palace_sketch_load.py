import sys
from pathlib import Path

import System
from System.Windows.Forms import DialogResult, OpenFileDialog


def load_sketch_recipe(text):
    root = Path(doc.FilePath).resolve().parent
    requested = text.strip().strip('"')
    if requested:
        path = root / requested
    else:
        dialog = OpenFileDialog()
        try:
            dialog.Title = "Открыть рецепт зала"
            dialog.Filter = "Рецепт зала (*.json)|*.json"
            if dialog.ShowDialog() != DialogResult.OK:
                return
            path = Path(str(dialog.FileName))
        finally:
            dialog.Dispose()

    # Import the same validator the standalone exporter uses.
    sys.path.insert(0, str(root))
    try:
        from palace_free import read_recipe
        plan = read_recipe(path)
    finally:
        sys.path.pop(0)
    settings = plan.get("export", {})
    size = settings.get("size_m", (12., 8.5, 6.8))
    if len(size) != 3 or not all(isinstance(value, (int, float)) for value in size):
        raise ValueError("В рецепте нужны три числовых размера зала")
    values = (
        ("Длина зала, мм", size[0] * 1000),
        ("Ширина зала, мм", size[1] * 1000),
        ("Высота зала, мм", size[2] * 1000),
        ("Детализация", settings.get("detail", 2)),
        ("Высота рельефа, %", 100 * settings.get("relief", 1.15)),
        ("Поправка густоты листвы, %", 100 * settings.get("foliage_delta", 0)),
        ("Поправка позолоты, %", 100 * settings.get("gilding_delta", 0)),
        ("Влияние формулы, %", settings.get("carving_pct", 40) or 0),
    )
    objects = {obj.NickName: obj for obj in doc.Objects}
    for label, value in values:
        slider = objects[label].Slider
        if not System.Decimal.ToDouble(slider.Minimum) <= value <= System.Decimal.ToDouble(slider.Maximum):
            raise ValueError("Вне диапазона · " + label)
    shelf = objects["Рецепт текущего зала"]
    snapshot = shelf.UserText

    def apply_recipe(document):
        state["busy"] = False
        if shelf.UserText != snapshot:
            state["message"] = "Рецепт изменился до загрузки файла"
            node.ExpireSolution(False)
            return
        for label, value in values:
            control = objects[label]
            control.SetSliderValue(System.Decimal(float(value)))
            control.ExpireSolution(False)
        paint = objects["Живопись на потолке"]
        paint.Value = bool(settings.get("painting", False))
        paint.ExpireSolution(False)
        carved = objects["Резной зал"]
        carved.Value = settings.get("carving_pct", 40) is not None
        carved.ExpireSolution(False)
        shelf.UserText = json.dumps({"plan": plan, "history": []}, ensure_ascii=False)
        shelf.ExpireSolution(False)
        document.Modified()
        state["message"] = "Рецепт открыт · " + plan["title"]
        node.ExpireSolution(False)

    state["busy"] = True
    doc.ScheduleSolution(20, apply_recipe)


load_down = str(load_recipe).lower() == "true"
if load_down and not state.get("load_pressed") and not state["busy"]:
    try:
        load_sketch_recipe(str(recipe_path or ""))
    except Exception as error:
        state["message"] = "Ошибка · " + str(error)
state["load_pressed"] = load_down
status = state["message"]
