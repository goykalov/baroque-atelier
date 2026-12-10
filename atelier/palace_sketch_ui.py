"""Local sketch and composition atlas for the Atelier desktop launcher."""
import copy
import json
import queue
import secrets
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from palace_atlas import author_motif, compose_atlas, revise_ceiling, search_atlas
from palace_carving import CARVING_LANGUAGES
from palace_free import export, read_recipe
from palace_ornament import panel_outline
from palace_sketch import GUIDE_CONCEPTS, concept_guides, default_motif, motif_checked, motif_controls, sketch_checked


FOCUS = {"center": "Центр", "axis": "Ось", "corners": "Углы"}
CONNECTION = {"articulated": "Переход с разрывом", "continuous": "Непрерывный переход"}
TIME = {"Эскиз · 120 схем": None, "1 минута": 60, "10 минут": 600, "1 час": 3600}
FAMILIES = {"Акант": "acanthus", "Раковина": "shell", "Нервюра": "rib"}
PAPER = "#f4f0e8"
INK = "#263f3a"
GUIDE = "#305b80"
PROTECTED = "#9e5040"


class SketchStudio:
    def __init__(self, workshop, backend):
        self.workshop, self.backend = workshop, backend
        self.window = tk.Toplevel(workshop.root)
        self.window.title("Barocco Atelier · От линии до зала")
        self.window.geometry("1090x795")
        self.window.minsize(910, 695)
        self.base = read_recipe(workshop.project) if workshop.project else None
        saved = self.base.get("sketch", {}) if self.base else {}
        self.sketch = sketch_checked(saved or {
            "guides": [[[-.4, -.18], [-.36, .05], [-.57, .22], [-.65, .49]],
                       [[.4, -.18], [.36, .05], [.57, .22], [.65, .49]]],
            "keepouts": [], "motif": default_motif(),
        })
        self.cells = {}
        self.drag = None
        self.drawing = None
        self.controls = {}
        self.actions = []
        self.events = queue.SimpleQueue()
        self.finish = threading.Event()
        self.busy = False

        page = ttk.Frame(self.window, padding=14)
        page.pack(expand=True, fill="both")
        for column in range(2):
            page.columnconfigure(column, weight=1, uniform="studio")
        page.rowconfigure(1, weight=1)

        self.status = tk.StringVar(value="Выберите композицию или откройте рецепт зала.")
        self.mode = tk.StringVar(value="move")
        self.family = tk.StringVar(value=self.family_name())
        self.mirror = tk.BooleanVar(value=self.sketch["motif"]["mirror"])
        self.duration = tk.StringVar(value=next(iter(TIME)))
        self.wall_source = tk.StringVar(value="Открытый зал")
        self.roof_source = tk.StringVar(value="Как стены")
        self.prompt = tk.StringVar(value="Пышный рельеф, перетекающий со стены на потолок")
        self.guide_concept = tk.StringVar(value=next(iter(GUIDE_CONCEPTS.values())))

        edit_tools = ttk.Frame(page)
        edit_tools.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        for label, mode in (("Двигать точки", "move"), ("Линия", "guides"), ("Защитный контур", "keepouts")):
            ttk.Radiobutton(edit_tools, text=label, value=mode, variable=self.mode,
                            command=self.finish_stroke).pack(side="left", padx=(0, 4))
        ttk.Button(edit_tools, text="Готово", command=self.finish_stroke).pack(side="right")

        self.canvas = tk.Canvas(page, background=PAPER, highlightthickness=0, height=380)
        self.canvas.grid(row=1, column=0, sticky="nsew", pady=6, padx=(0, 10))
        self.canvas.bind("<Configure>", lambda _: self.draw())
        self.canvas.bind("<Button-1>", self.click)
        self.canvas.bind("<B1-Motion>", self.move)
        self.canvas.bind("<ButtonRelease-1>", lambda _: setattr(self, "drag", None))
        self.canvas.bind("<Button-3>", self.remove_point)

        atlas_tools = ttk.Frame(page)
        atlas_tools.grid(row=0, column=1, sticky="ew")
        ttk.Combobox(atlas_tools, textvariable=self.duration, values=tuple(TIME), state="readonly",
                     width=18).pack(side="left")
        self.button(atlas_tools, "Найти варианты", self.find).pack(side="left", padx=5)
        ttk.Button(atlas_tools, text="Остановить поиск", command=self.finish.set).pack(side="right")

        atlas = ttk.Frame(page)
        atlas.grid(row=1, column=1, sticky="nsew", pady=6)
        self.previews = {}
        for column in range(2):
            atlas.columnconfigure(column, weight=1, uniform="card")
        for row, (focus, title) in enumerate(FOCUS.items()):
            atlas.rowconfigure(row, weight=1)
            for col, (connection, caption) in enumerate(CONNECTION.items()):
                key = (focus, connection)
                tile = ttk.LabelFrame(atlas, text=f"{title} · {caption}", padding=3)
                tile.grid(row=row, column=col, sticky="nsew", padx=3, pady=3)
                preview = tk.Canvas(tile, background=PAPER, highlightthickness=0, height=70)
                preview.pack(fill="both", expand=True)
                preview.bind("<Configure>", lambda _, k=key: self.draw_card(k))
                tools = ttk.Frame(tile)
                tools.pack(fill="x")
                for label, target in (("Стены", self.wall_source), ("Потолок", self.roof_source)):
                    self.button(tools, label, lambda k=key, v=target: self.choose(k, v)).pack(side="left", padx=2)
                self.previews[key] = preview

        ornament = ttk.LabelFrame(page, text="Семейство лепнины", padding=8)
        ornament.grid(row=2, column=0, sticky="nsew", padx=(0, 10))
        family_list = ttk.Combobox(ornament, textvariable=self.family, values=tuple(FAMILIES), state="readonly",
                                   width=14)
        family_list.grid(row=0, column=0, sticky="w")
        family_list.bind("<<ComboboxSelected>>", self.change_family)
        self.button(ornament, "Придумать по заданию", self.invent).grid(row=0, column=1, sticky="w")
        self.button(ornament, "Открыть…", self.open_motif).grid(row=1, column=0, sticky="w")
        self.button(ornament, "Сохранить…", self.save_motif).grid(row=1, column=1, sticky="w")
        ttk.Checkbutton(ornament, text="Зеркально", variable=self.mirror).grid(row=0, column=2, sticky="e")
        self.sliders = ttk.Frame(ornament)
        self.sliders.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(5, 0))
        guide_tools = ttk.Frame(ornament)
        guide_tools.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(8, 0))
        ttk.Combobox(guide_tools, textvariable=self.guide_concept, values=tuple(GUIDE_CONCEPTS.values()),
                     state="readonly", width=25).pack(side="left")
        self.button(guide_tools, "Подставить линии", self.apply_concept).pack(side="left", padx=5)
        ornament.columnconfigure(1, weight=1)
        self.fill_sliders()

        final = ttk.LabelFrame(page, text="Сборка зала", padding=8)
        final.grid(row=2, column=1, sticky="nsew")
        self.selectors = []
        for row, (label, variable, values) in enumerate((
                ("Стены", self.wall_source, ("Открытый зал",)), ("Потолок", self.roof_source, ("Как стены", "Открытый зал")))):
            ttk.Label(final, text=label).grid(row=row, column=0, sticky="w", padx=(0, 8))
            box = ttk.Combobox(final, textvariable=variable, values=values, state="readonly")
            box.grid(row=row, column=1, sticky="ew", pady=2)
            self.selectors.append(box)
        final.columnconfigure(1, weight=1)
        self.button(final, "Открыть рецепт…", self.open_plan).grid(row=2, column=0, sticky="w", pady=4)
        self.button(final, "Пересочинить потолок", self.revise).grid(row=2, column=1, sticky="e", pady=4)
        self.button(final, "Сохранить рецепт…", self.save_plan).grid(row=3, column=0, sticky="w")
        self.button(final, "Собрать OBJ…", self.export_obj).grid(row=3, column=1, sticky="e")
        ttk.Entry(page, textvariable=self.prompt).grid(row=3, column=0, columnspan=2, sticky="ew", pady=(10, 4))
        ttk.Label(page, textvariable=self.status, wraplength=850).grid(row=4, column=0, columnspan=2, sticky="w")
        self.window.protocol("WM_DELETE_WINDOW", self.close)

    def button(self, parent, label, command):
        widget = ttk.Button(parent, text=label, command=lambda: self.run_ui(command))
        self.actions.append(widget)
        return widget

    def run_ui(self, command):
        try:
            command()
        except (ValueError, KeyError, TypeError, OSError, RuntimeError, tk.TclError) as error:
            messagebox.showerror("Barocco Atelier", str(error), parent=self.window)

    def family_name(self):
        name = self.sketch["motif"]["family"]
        return next(label for label, key in FAMILIES.items() if key == name)

    def fill_sliders(self):
        for widget in self.sliders.winfo_children():
            widget.destroy()
        self.controls.clear()
        motif = self.sketch["motif"]
        self.sliders.columnconfigure(1, weight=1)
        for i, (key, label, low, high) in enumerate(motif_controls(motif)):
            variable = tk.DoubleVar(value=motif["controls"][key])
            self.controls[key] = variable
            ttk.Label(self.sliders, text=label).grid(row=i, column=0, sticky="w", padx=(0, 6))
            increment = 1 if type(motif["controls"][key]) is int else (high-low)/100
            tk.Scale(self.sliders, variable=variable, orient="horizontal", from_=low, to=high, resolution=increment,
                     highlightthickness=0, showvalue=False, length=160).grid(row=i, column=1, sticky="ew")
            ttk.Label(self.sliders, textvariable=variable, width=6, anchor="e").grid(row=i, column=2)

    def change_family(self, _):
        self.set_motif(default_motif(FAMILIES[self.family.get()], secrets.randbelow(2**30)))

    def set_motif(self, motif):
        self.sketch["motif"] = motif_checked(motif)
        self.family.set(self.family_name())
        self.mirror.set(self.sketch["motif"]["mirror"])
        self.fill_sliders()

    def current_motif(self):
        motif = copy.deepcopy(self.sketch["motif"])
        motif["mirror"] = self.mirror.get()
        for key, var in self.controls.items():
            motif["controls"][key] = type(motif["controls"][key])(var.get())
        return motif_checked(motif)

    def bounds(self):
        return 15, 23, max(16, self.canvas.winfo_width()-15), max(24, self.canvas.winfo_height()-23)

    def to_screen(self, point):
        left, top, right, bottom = self.bounds()
        return left+(1+point[0])*(right-left)/2, top+(1-point[1])*(bottom-top)/2

    def from_screen(self, x, y):
        left, top, right, bottom = self.bounds()
        return [max(-1., min(1., 2*(x-left)/(right-left)-1)),
                max(-1., min(1., 1-2*(y-top)/(bottom-top)))]

    def draw(self):
        c = self.canvas
        c.delete("all")
        left, top, right, bottom = self.bounds()
        mid = (top+bottom)/2
        c.create_rectangle(left, top, right, mid, fill="#e1e9e3", outline="#a3b6aa")
        c.create_rectangle(left, mid, right, bottom, fill="#ece3d6", outline="#b8aa96")
        for top_y, text in ((top, "Потолок"), (mid, "Стена портала")):
            c.create_text(left+5, top_y+5, text=text, anchor="nw", fill=INK)
        for key, color in (("keepouts", PROTECTED), ("guides", GUIDE)):
            for stroke in self.sketch[key]:
                xy = [pixel for p in stroke for pixel in self.to_screen(p)]
                if key == "keepouts" and len(stroke) >= 3:
                    c.create_polygon(*xy, fill="#f3d9cf", outline=color, width=2)
                elif len(stroke) >= 2:
                    c.create_line(*xy, fill=color, width=2)
                for x, y in zip(xy[::2], xy[1::2]):
                    c.create_oval(x-3, y-3, x+3, y+3, fill=color, outline=PAPER)
        c.create_text(left, bottom+10, text="Правая кнопка удаляет выбранную точку", anchor="nw", fill=INK)

    def nearest(self, event):
        closest, distance = None, 100
        for key in ("guides", "keepouts"):
            for stroke in self.sketch[key]:
                for index, point in enumerate(stroke):
                    x, y = self.to_screen(point)
                    squared = (event.x-x)**2+(event.y-y)**2
                    if squared < distance:
                        closest, distance = (key, stroke, index), squared
        return closest

    def click(self, event):
        if self.busy:
            return
        if self.mode.get() == "move":
            self.drag = self.nearest(event)
            return
        key = self.mode.get()
        if self.drawing is None:
            self.drawing = (key, [])
            self.sketch[key].append(self.drawing[1])
        self.drawing[1].append(self.from_screen(event.x, event.y))
        self.draw()

    def move(self, event):
        if self.drag is not None and not self.busy:
            _, stroke, index = self.drag
            stroke[index] = self.from_screen(event.x, event.y)
            self.draw()

    def remove_point(self, event):
        if self.busy:
            return
        self.finish_stroke()
        near = self.nearest(event)
        if near is None:
            return
        key, stroke, index = near
        stroke.pop(index)
        if len(stroke) < (3 if key == "keepouts" else 2):
            self.sketch[key].remove(stroke)
        self.draw()

    def finish_stroke(self):
        if self.drawing is not None:
            key, stroke = self.drawing
            if len(stroke) < (3 if key == "keepouts" else 2):
                self.sketch[key].remove(stroke)
            self.drawing = None
            self.draw()

    def current_sketch(self):
        self.finish_stroke()
        return sketch_checked(dict(self.sketch, motif=self.current_motif()))

    @staticmethod
    def card_label(key):
        return f"{FOCUS[key[0]]} · {CONNECTION[key[1]]}"

    def choose(self, key, variable):
        if key in self.cells:
            variable.set(self.card_label(key))
            self.status.set(self.cells[key]["plan"]["title"])

    def draw_card(self, key):
        canvas = self.previews[key]
        canvas.delete("all")
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if key not in self.cells:
            canvas.create_text(width/2, height/2, fill=INK, text="—")
            return
        cell = self.cells[key]
        plan = cell["plan"]
        language = CARVING_LANGUAGES[plan.get("carving_language", "woven")]
        visible = set(cell["visible_fields"])
        for p in plan.get("zones", {}).get("ceiling", plan)["layout"]:
            if p["id"] not in visible:
                continue
            points = []
            for i in range(48):
                u, v = panel_outline(p["shape"], i/48)
                points.extend((width*(.5+.43*(p["x"]+p["rx"]*u)), height*(.49+.41*(p["y"]+p["ry"]*v))))
            canvas.create_polygon(*points, fill="#d5e0d6", outline=INK)
        bays = plan["wall_bays"]
        for x in range(bays+1):
            position = 8+(width-16)*x/bays
            canvas.create_line(position, height-7, position, height-2, fill=PROTECTED)
        canvas.create_text(5, 4, text=language, anchor="nw", fill=INK)

    def get_base(self, label):
        if label == "Открытый зал":
            if self.base is None:
                raise ValueError("Откройте рецепт в главном окне или выберите стены из атласа.")
            return self.base
        return next(cell["plan"] for key, cell in self.cells.items() if self.card_label(key) == label)

    def current_plan(self):
        walls = self.get_base(self.wall_source.get())
        choice = self.roof_source.get()
        plan = copy.deepcopy(walls) if choice == "Как стены" else compose_atlas(walls, self.get_base(choice))
        sketch = self.current_sketch()
        sketch["seam"] = plan.get("sketch", {}).get("seam", sketch["seam"])
        plan["sketch"] = sketch
        settings = self.settings()
        plan["export"] = dict(
            plan.get("export", {}), size_m=settings.size, carving_pct=self.workshop.carving_pct.get(),
            detail=settings.detail, relief=settings.relief, painting=settings.painting,
            foliage_delta=settings.foliage, window_scan=None, window_material="plaster",
        )
        return plan

    def settings(self):
        # Reuse the primary launcher's room dimensions and number validation.
        return self.workshop.arguments(False)

    def find(self):
        sketch = self.current_sketch()
        settings = self.settings()
        seed = int(self.workshop.seed.get()) if self.workshop.seed.get().strip() else secrets.randbelow(2**30)
        style = self.base["style"] if self.base is not None else settings.style
        period, prompt = TIME[self.duration.get()], self.prompt.get()
        history = [] if self.workshop.seed.get().strip() else [cell["plan"] for cell in self.cells.values()]
        if self.base and not self.workshop.seed.get().strip():
            history.append(self.base)
        self.background(
            "Поиск композиций…", lambda progress: search_atlas(
                sketch, settings.size, style=style, seed=seed, seconds=period, prompt=prompt,
                progress=progress, finish=self.finish.is_set, history=history), self.show_atlas,
        )

    def show_atlas(self, result):
        self.cells = {(cell["focus"], cell["connection"]): cell for cell in result["cells"]}
        labels = tuple(self.card_label(key) for key in self.cells)
        self.selectors[0]["values"] = ("Открытый зал", *labels)
        self.selectors[1]["values"] = ("Как стены", "Открытый зал", *labels)
        if labels:
            self.wall_source.set(labels[0])
            self.roof_source.set("Как стены")
        for key in self.previews:
            self.draw_card(key)
        self.status.set(f"Вариантов в атласе {len(labels)} из 6 · просмотрено схем {result['attempts']}")

    def invent(self):
        prompt = self.prompt.get().strip()
        seed = secrets.randbelow(2**30)
        backend = self.backend()
        self.background("Составляется семейство лепнины…",
                        lambda progress: author_motif(prompt, seed, backend=backend, progress=progress,
                                                      finish=self.finish.is_set),
                        self.set_motif)

    def revise(self):
        plan, text, backend = self.current_plan(), self.prompt.get(), self.backend()
        budget = TIME[self.duration.get()] or 60
        self.background("Перерабатывается потолок…", lambda progress: revise_ceiling(
            plan, text, backend=backend, budget=budget, progress=progress, finish=self.finish.is_set), self.use_revision)

    def use_revision(self, plan):
        self.base = plan
        self.sketch = copy.deepcopy(plan["sketch"])
        self.set_motif(self.sketch["motif"])
        self.wall_source.set("Открытый зал")
        self.roof_source.set("Как стены")
        self.draw()
        self.status.set("Правка потолка готова · сохраните рецепт или соберите OBJ")

    def apply_concept(self):
        plan = self.current_plan()
        key = next(key for key, name in GUIDE_CONCEPTS.items() if name == self.guide_concept.get())
        size = tuple(m*1000 for m in plan["export"]["size_m"])
        self.sketch["guides"] = concept_guides(plan, size, key)
        self.mirror.set(False)
        self.mode.set("move")
        self.draw()
        self.status.set("Направляющие готовы. Подвиньте точки или сохраните рецепт зала.")

    def open_plan(self):
        path = filedialog.askopenfilename(parent=self.window, filetypes=[("Рецепт зала JSON", "*.json")])
        if not path:
            return
        self.base = self.workshop.use_recipe(Path(path), restore=True)
        if "sketch" in self.base:
            self.sketch = copy.deepcopy(self.base["sketch"])
            self.set_motif(self.sketch["motif"])
        self.show_atlas({"cells": [], "attempts": 0})
        self.wall_source.set("Открытый зал")
        self.roof_source.set("Как стены")
        self.draw()
        self.status.set(self.base["title"])

    def open_motif(self):
        path = filedialog.askopenfilename(parent=self.window, filetypes=[("Семейство JSON", "*.json")])
        if path:
            self.set_motif(json.loads(Path(path).read_text(encoding="utf-8-sig")))

    def save_json(self, suggested, data):
        path = filedialog.asksaveasfilename(parent=self.window, initialdir=self.workshop.folder.get(),
                                           initialfile=suggested, defaultextension=".json",
                                           filetypes=[("JSON", "*.json")])
        if path:
            Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
            self.status.set(f"Сохранён {Path(path).name}")

    def save_motif(self):
        self.save_json("ornament.motif.json", self.current_motif())

    def save_plan(self):
        self.save_json("hall.recipe.json", self.current_plan())

    def export_obj(self):
        plan = self.current_plan()
        options = self.settings()
        path = filedialog.asksaveasfilename(parent=self.window, initialdir=self.workshop.folder.get(),
                                           initialfile="hall.obj", defaultextension=".obj",
                                           filetypes=[("Объёмная модель OBJ", "*.obj")])
        if not path:
            return
        options.out = Path(path)
        options.style = options.seed = options.avoid = options.budget = options.ensemble_seconds = None
        options.prompt = ""
        options.classic_carving = False
        options.window_scan = None
        options.no_scan = True
        options.carving_pct = plan["export"]["carving_pct"]
        self.background("Строится геометрия…", lambda progress: export(
            options, progress, prepared_plan=plan), lambda result: self.status.set(
                f"Сохранён {result[0].name} · {result[1][1]:,} треугольников".replace(",", " ")))

    def background(self, message, work, callback):
        if self.busy:
            return
        self.busy = True
        self.finish.clear()
        self.status.set(message)
        for button in self.actions:
            button.state(["disabled"])

        def run():
            try:
                self.events.put(("done", work(lambda value: self.events.put(("status", value)))))
            except Exception as error:
                self.events.put(("error", str(error)))

        threading.Thread(target=run, daemon=False).start()
        self.window.after(120, self.poll, callback)

    def poll(self, callback):
        while not self.events.empty():
            event, result = self.events.get()
            if event == "status":
                self.status.set(result)
                continue
            self.busy = False
            for button in self.actions:
                button.state(["!disabled"])
            if event == "error":
                self.status.set("Операция завершилась с ошибкой")
                messagebox.showerror("Barocco Atelier", result, parent=self.window)
            else:
                self.status.set("Готово")
                self.run_ui(lambda: callback(result))
        if self.busy:
            self.window.after(120, self.poll, callback)

    def close(self):
        if self.busy:
            self.finish.set()
            self.status.set("Завершается текущая операция…")
            return
        self.window.destroy()
