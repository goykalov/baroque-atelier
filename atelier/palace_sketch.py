"""Editable guides on the portal wall, rounded cove and ceiling, in millimetres."""
import math
import random

if "_carved_ribbon" not in globals():
    from palace_carving import _carved_leaf, _carved_ribbon, _carved_scroll, taper_carved_ends


_MOTIF_COMMON = {
    "spacing": ("Шаг мотивов", .6, 1.6, 1.),
    "width": ("Ширина стебля", .6, 1.6, 1.),
    "relief": ("Высота лепнины", .55, 1.5, 1.),
    "reach": ("Длина отростков", .55, 1.45, 1.),
}
_MOTIF_FAMILIES = {
    "acanthus": {"angle": ("Угол ветвления", 25, 70, 53), "order": ("Порядок ветвления", 1, 3, 3)},
    "shell": {"opening": ("Раскрытие раковины", 50, 115, 91), "flutes": ("Желобки раковины", 5, 13, 9)},
    "rib": {"split": ("Разведение рёбер", .15, .75, .48), "bands": ("Парные рёбра", 1, 3, 2)},
}
_MOTIF_INTEGER = {"order", "flutes", "bands"}
_ATTACHMENT_NAMES = {"leaf": "Лист", "curl": "Завиток", "shell": "Раковина"}


def _motif_specs(motif):
    family = motif.get("family", "acanthus")
    if family not in _MOTIF_FAMILIES:
        raise ValueError("Неизвестное семейство лепнины")
    specs = {**_MOTIF_COMMON, **_MOTIF_FAMILIES[family]}
    attachments = motif.get("attachments", [])
    if not isinstance(attachments, list) or len(attachments) > 4:
        raise ValueError("Можно добавить до четырёх деталей в раппорт")
    for index, node in enumerate(attachments):
        if (not isinstance(node, dict) or set(node) != {"shape", "parent", "angle"}
                or not isinstance(node["shape"], str) or node["shape"] not in _ATTACHMENT_NAMES
                or type(node["parent"]) is not int or not 0 <= node["parent"] <= index
                or type(node["angle"]) not in (int, float) or not -85 <= node["angle"] <= 85):
            raise ValueError("Каждая деталь присоединяется к стеблю или к ранее построенной детали")
        key = f"length_{index+1}"
        label = f"{_ATTACHMENT_NAMES[node['shape']]} {index+1} · длина"
        specs[key] = (label, .22, .95, .60)
    return specs


def motif_controls(motif):
    specs = _motif_specs(motif)
    return tuple((key, label, lo, hi) for key, (label, lo, hi, _) in specs.items())


def motif_checked(raw):
    if not isinstance(raw, dict) or set(raw)-{"family", "controls", "seed", "mirror", "attachments"}:
        raise ValueError("Некорректный рецепт семейства лепнины")
    family = raw.get("family", "acanthus")
    if not isinstance(family, str) or family not in _MOTIF_FAMILIES:
        raise ValueError("Неизвестное семейство лепнины")
    seed = raw.get("seed", 0)
    if type(seed) is not int or not 0 <= seed < 2**32:
        raise ValueError("Seed лепнины должен быть целым числом от 0 до 4294967295")
    mirror = raw.get("mirror", False)
    if type(mirror) is not bool:
        raise ValueError("Зеркальность лепнины задаётся логическим значением")
    specs = _motif_specs(raw)
    supplied = raw.get("controls", {})
    if not isinstance(supplied, dict) or set(supplied)-specs.keys():
        raise ValueError("Семейство содержит неизвестные регуляторы")
    controls = {}
    for key, (label, lo, hi, initial) in specs.items():
        value = supplied.get(key, initial)
        if type(value) not in (int, float) or not lo <= value <= hi:
            raise ValueError("{} · значение должно быть от {} до {}".format(label, lo, hi))
        if key in _MOTIF_INTEGER and value != int(value):
            raise ValueError(label + " · нужно целое число")
        controls[key] = int(value) if key in _MOTIF_INTEGER else float(value)
    result = {"family": family, "seed": seed, "mirror": mirror, "controls": controls}
    if raw.get("attachments"):
        result["attachments"] = [dict(node) for node in raw["attachments"]]
    return result


def default_motif(family="acanthus", seed=0):
    return motif_checked({"family": family, "seed": seed})


def _sketch_lines(lines, closed):
    if not isinstance(lines, (tuple, list)) or len(lines) > 12:
        raise ValueError("Эскиз поддерживает до 12 направляющих и до 12 защищённых контуров")
    result = []
    for line in lines:
        if not isinstance(line, (tuple, list)) or not (3 if closed else 2) <= len(line) <= 160:
            raise ValueError("Проверьте число точек на линиях эскиза")
        points = []
        for point in line:
            if not isinstance(point, (tuple, list)) or len(point) != 2 or any(
                type(value) not in (float, int) or not -1 <= value <= 1 for value in point
            ):
                raise ValueError("Координаты эскиза должны лежать в диапазоне от −1 до 1")
            point = [round(float(value), 7) for value in point]
            if not points or point != points[-1]:
                points.append(point)
        if closed and points[0] == points[-1]:
            points.pop()
        if len(points) < (3 if closed else 2):
            raise ValueError("На линии эскиза недостаточно разных точек")
        if closed:
            area = sum(p[0]*q[1]-p[1]*q[0] for p, q in zip(points, points[1:]+points[:1]))
            if abs(area) < 1.e-6:
                raise ValueError("Защищённый контур должен окружать область")
        result.append(points)
    return result


def sketch_checked(raw):
    if not isinstance(raw, dict) or set(raw)-{"guides", "keepouts", "motif", "seam"}:
        raise ValueError("Некорректный рецепт эскиза")
    seam = raw.get("seam", "continuous")
    if seam not in ("continuous", "articulated"):
        raise ValueError("Неизвестный переход через карниз")
    return {
        "guides": _sketch_lines(raw.get("guides", []), False),
        "keepouts": _sketch_lines(raw.get("keepouts", []), True),
        "motif": motif_checked(raw.get("motif", {})),
        "seam": seam,
    }


GUIDE_CONCEPTS = {
    "portal": "Ветви от портала",
    "corners": "Ветви от углов падуги",
    "axis": "Продольные гирлянды",
}


def concept_guides(plan, size, concept):
    """Place pairs of editable guide curves around the dominant ceiling field."""
    if concept not in GUIDE_CONCEPTS:
        raise ValueError("Неизвестная схема направляющих")
    surface = SketchSurface(size)
    roof = plan.get("zones", {}).get("ceiling", plan)
    field = max(roof["layout"], key=lambda p:p["rx"]*p["ry"])
    x = (field["x"]-.82*field["rx"])*(surface.a-surface.radius)
    y = -field["y"]*(surface.b-surface.radius)
    center, target = surface.normalize(*surface.roof_point(x,y))
    center = max(-.24,min(.24,center))
    target = max(.31,min(.73,target))
    if concept == "portal":
        stem = ((.17,-.145),(.23,-.104),(.25,-.016),(.30,.078),(.39,.159),(.34,target))
    elif concept == "corners":
        stem = ((.72,-.207),(.73,-.100),(.69,0.),(.64,.103),(.56,.207),(.40,target))
    else:
        stem = ((.47,-.183),(.41,-.112),(.52,-.018),(.54,.121),(.43,.227),
                (.48,target),(.40,min(.87,target+.19)))
    return [[[max(-.84,min(.84,side*u+max(0.,v)*center)),v] for u,v in stem] for side in (-1,1)]


class SketchSurface:
    """Unwrap the wall with the door and the adjoining roof without stretching the cove."""

    def __init__(self, size):
        length, width, height = size
        self.a, self.b, self.height = length/2, width/2, height
        self.radius = min(height*.115, min(self.a, self.b)*.15)
        self.spring = height-self.radius
        self.cove = math.pi*self.radius/2
        self.roof_end = self.cove+length-2*self.radius

    def uv(self, point):
        u, v = point
        return u*self.b, v*(self.roof_end if v >= 0 else self.spring)

    def normalize(self, u, v):
        return [u/self.b, v/(self.roof_end if v >= 0 else self.spring)]

    def roof_point(self, x, y):
        """Convert flat ceiling x and y (room coordinates) into unwrapped mm."""
        return y, self.cove+x+self.a-self.radius

    def unroll(self, point):
        x, y, z = point
        if x >= -self.a+self.radius:
            return self.roof_point(x, y)
        if z <= self.spring:
            return y, z-self.spring
        angle = math.atan2(z-self.spring, -self.a+self.radius-x)
        return y, self.radius*angle

    def frame(self, u, v, lift=0, slab_height=None):
        if v <= 0:
            return -self.a+lift, u, self.spring+v
        if v < self.cove:
            angle = v/self.radius
            return (-self.a+self.radius-(self.radius-lift)*math.cos(angle),
                    u, self.spring+(self.radius-lift)*math.sin(angle))
        x = -self.a+self.radius+v-self.cove
        drop = slab_height(x, -u) if slab_height else 0
        return x, u, self.height-lift-drop

    def field_allowed(self, panel, sketch):
        if not sketch["keepouts"]:
            return True
        a, b = self.a-self.radius, self.b-self.radius
        u, v = self.roof_point(panel["x"]*a, -panel["y"]*b)
        border = 100.
        rx, ry = panel["rx"]*a+border, panel["ry"]*b+border
        # Cull the entire field before meshing so painted plates and carved backs stay closed.
        limits=sketch_bounds(self,sketch)
        return all(right < u-ry or left > u+ry or top < v-rx or bottom > v+rx
                   for left,bottom,right,top in limits)


def project_sketch_point(point, size):
    surface = SketchSurface(size)
    u, v = surface.unroll(point)
    x, _, z = surface.frame(u, v)
    if math.hypot(x-point[0], z-point[2]) > max(45., .5*surface.radius):
        raise ValueError("Кривая должна лежать на стене с порталом, падуге или потолке")
    coordinates = surface.normalize(u, v)
    if any(abs(value) > 1+1.e-5 for value in coordinates):
        raise ValueError("Вершина эскиза выходит за пределы зала")
    return [max(-1., min(1., value)) for value in coordinates]


def _sketch_segment_distance(x, y, a, b):
    dx, dy = b[0]-a[0], b[1]-a[1]
    fraction = min(1.,max(0.,((x-a[0])*dx+(y-a[1])*dy)/max(.00001,dx*dx+dy*dy)))
    return math.hypot(x-a[0]-dx*fraction, y-a[1]-dy*fraction)


def sketch_bounds(surface,sketch):
    bounds=[]
    for polygon in sketch["keepouts"]:
        xs,ys=zip(*(surface.uv(point) for point in polygon))
        bounds.append((min(xs),min(ys),max(xs),max(ys)))
    return bounds


def sketch_clearance(surface, sketch, margin=30.):
    """Reject points within each closed protected polygon plus a construction margin."""
    zones = []
    for polygon in sketch["keepouts"]:
        points = [surface.uv(point) for point in polygon]
        edges = tuple(zip(points, points[1:]+points[:1]))
        xs, ys = zip(*points)
        zones.append((min(xs)-margin, max(xs)+margin, min(ys)-margin, max(ys)+margin, edges))

    def clear(u, v):
        for left, right, bottom, top, edges in zones:
            if not (left <= u <= right and bottom <= v <= top):
                continue
            inside = False
            for a, b in edges:
                if _sketch_segment_distance(u,v,a,b) <= margin:
                    return False
                if (a[1]>v)!=(b[1]>v) and u < a[0]+(b[0]-a[0])*(v-a[1])/(b[1]-a[1]):
                    inside = not inside
            if inside:
                return False
        return True
    return clear


def _sketch_line(points, seams):
    # Corner cutting in the unfolded surface gives tangent-continuous rounded branches.
    for _ in range(2):
        refined = [points[0]]
        for a,b in zip(points, points[1:]):
            refined.extend(tuple(x+(y-x)*t for x,y in zip(a,b)) for t in (.25,.75))
        points = refined+[points[-1]]
    for a,b in zip(points, points[1:]):
        samples = max(1, math.ceil(math.dist(a,b)/29))
        cuts=[(i/samples,None) for i in range(samples)]
        for seam in seams:
            if min(a[1],b[1])<seam<max(a[1],b[1]):
                t=(seam-a[1])/(b[1]-a[1])
                if all(abs(t-old)>1.e-6 for old,_ in cuts):
                    cuts.append((t,seam))
        for t,seam in sorted(cuts):
            yield (a[0]+(b[0]-a[0])*t,seam if seam is not None else a[1]+(b[1]-a[1])*t)
    yield points[-1]


def _sketch_shell(g, label, frame, root, angle, reach, lift, opening, flutes, detail, fits):
    # One fluted lamina joins a pinched base and a scalloped lip. Flutes have
    # material between them and share a mounting back.
    steps = 10+3*detail
    spokes = flutes*(3 if detail==1 else 4)
    vertices = []
    for layer in (0, 1):
        for i in range(steps+1):
            t=.012+.988*i/steps
            for j in range(spokes+1):
                side=2*j/spokes-1
                theta=angle+side*opening/2
                groove=.5+.5*math.cos(math.tau*j*flutes/spokes)
                distance=reach*t*(1-.23*side*side+.041*groove)
                u=root[0]+distance*math.cos(theta)
                v=root[1]+distance*math.sin(theta)
                if layer==0 and not fits(u,v):
                    return
                crest=lift*(.29+.50*math.sin(math.pi*t)**.86+.25*t**5)
                high=crest*(.80+.20*groove)*(1-.22*abs(side)**5)
                vertices.append(frame(u,v,high if layer==0 else -2.))
    stride=spokes+1
    skin=(steps+1)*stride
    faces=[]
    for i in range(steps):
        for j in range(spokes):
            k=i*stride+j
            cell=(k,k+stride,k+stride+1,k+1)
            faces.extend((cell,tuple(skin+p for p in reversed(cell))))
    boundary=(list(range(stride-1,-1,-1))+[i*stride for i in range(1,steps+1)]
              +[steps*stride+j for j in range(1,stride)]+[i*stride+spokes for i in range(steps-1,0,-1)])
    for a,b in zip(boundary,boundary[1:]+boundary[:1]):
        faces.append((b,a,a+skin,b+skin))
    g.mesh("plaster",label,vertices,faces)
    g.carved_pieces+=1


def _sketch_attachments(g, label, frame, motif, origin, direction, reach, lift, hand, amount, detail, fits):
    # Each successful primitive exposes an anchor inside its basal blade or stem.
    anchors = [(origin, direction, reach)]
    for index, node in enumerate(motif["attachments"], 1):
        parent = anchors[node["parent"]]
        if parent is None:
            anchors.append(None)
            continue
        start, axis, parent_length = parent
        angle = axis + hand*math.radians(node["angle"])
        length = parent_length * motif["controls"][f"length_{index}"]
        added = g.carved_pieces
        wide = length*.19
        high = min(lift, length*.24)
        if node["shape"] == "leaf":
            _carved_leaf(g, label, frame, start, angle, length, wide, high, hand, amount, detail, fits)
        elif node["shape"] == "curl":
            _carved_scroll(g, label, frame, start, angle, length, wide*.55, high, hand, amount,
                           motif["seed"]+index, detail, fits, generations=1)
        else:
            _sketch_shell(g, label, frame, start, angle, length, high, 1.42, 7, detail, fits)
        anchor = (start[0]+.30*length*math.cos(angle), start[1]+.30*length*math.sin(angle))
        anchors.append((anchor, angle, length) if added < g.carved_pieces else None)


def carve_sketch(g, sketch, surface, detail, depth, slab_height=None, portal_box=None):
    """Grow ordered relief from editable curves and retain protection on every section."""
    if not sketch["guides"]:
        return
    motif=sketch["motif"]
    options=motif["controls"]
    family=motif["family"]
    scale=min(1.34,max(.52,surface.height/5550))
    spread=24*scale*options["width"]
    lift=40*scale*options["relief"]*depth
    step=380*scale*options["spacing"]
    rng=random.Random(motif["seed"])
    clear=sketch_clearance(surface,sketch,42.)
    amount=.48 if g.carving is None else g.carving

    def roof_frame(u,v,lift):
        return surface.frame(u,v,lift,slab_height)

    def fits(u,v):
        if portal_box and v<=portal_box[2] and portal_box[0]<=u<=portal_box[1]:
            return False
        if sketch["seam"]=="articulated" and 18.<v<surface.cove-18.:
            return False
        return (abs(u)<surface.b-surface.radius-45*scale and -surface.spring+80<v<surface.roof_end-65
                and clear(u,v))

    guides=[tuple(surface.uv(p) for p in line) for line in sketch["guides"]]
    if motif["mirror"]:
        known = set(guides)
        for line in tuple(guides):
            mirrored = tuple((-u,v) for u,v in line)
            if mirrored not in known and mirrored[::-1] not in known:
                guides.append(mirrored)
                known.add(mirrored)
    for number, line in enumerate(guides, 1):
        seams=(0.,surface.cove)
        points=list(_sketch_line(line,seams))
        # Split the sweep at both tangencies. Adjoining pieces share their end
        # section, while a ceiling edit cannot replace the wall's mesh.
        runs=[]
        run=[]
        zone=None
        for u,v in points:
            width=spread*(1+.08*math.sin(v/(185*scale)))
            if all(fits(u+du*width,v+dv*width) for du,dv in ((0,0),(-1,0),(1,0),(0,1),(0,-1))):
                point=(u,v,width,lift)
                if run:
                    mid=(run[-1][1]+v)/2
                    current="Портал" if mid < 0 else "Потолок" if mid >= surface.cove else "Переход"
                    if zone is not None and current!=zone:
                        runs.append((zone,run))
                        run=[run[-1]]
                    zone=current
                run.append(point)
            elif run:
                runs.append((zone,run))
                run,zone=[],None
        if run:
            runs.append((zone,run))
        for zone,path in runs:
            if len(path)<3:
                continue
            label=f"{zone} · эскиз {number}"
            # The end profile of the cove can straddle the join by its
            # moulding width. Keep that fixed when the vault behind it changes.
            frame=roof_frame if zone=="Потолок" else surface.frame
            free_start = all(abs(path[0][1]-join)>.001 for join in seams)
            free_end = all(abs(path[-1][1]-join)>.001 for join in seams)
            finished = taper_carved_ends(path,start=free_start,end=free_end)
            if not _carved_ribbon(g,label,frame,finished,fits=fits):
                continue
            travel=0.
            site=0
            for a,b in zip(path,path[1:]):
                u,v,_,_=b
                travel+=math.hypot(u-a[0],v-a[1])
                if travel<step:
                    continue
                travel-=step
                hand=(-1)**site
                site+=1
                # Salt by geometric zone and anchor, so a change elsewhere
                # does not consume any random samples for this motif.
                rng.seed(motif["seed"]+number*4099+int(u)*193+int(v)*97)
                reach=step*options["reach"]*rng.uniform(.83,1.08)
                direction=math.atan2(v-a[1],u-a[0])
                if zone=="Портал":
                    local_fits=lambda p,q:q<=20 and fits(p,q)
                elif zone=="Потолок":
                    local_fits=lambda p,q:q>=surface.cove-20 and fits(p,q)
                else:
                    local_fits=lambda p,q:-20<=q<=surface.cove+20 and fits(p,q)
                if motif.get("attachments"):
                    _sketch_attachments(g, label, frame, motif, (u,v), direction, reach,
                                        lift, hand, amount, detail, local_fits)
                if family=="acanthus":
                    angle=math.radians(options["angle"])
                    for side in (-1,1):
                        _carved_scroll(g,label,frame,(u,v),direction+side*angle,
                                       reach*(1.08 if side==hand else .79),spread*.93,lift*1.52,
                                       side,amount,rng.randrange(2**30),detail,local_fits,options["order"])
                        _carved_leaf(g,label,frame,(u,v),direction+side*angle*1.6,
                                     reach*.46,spread*1.46,lift*1.13,-side,amount,detail,local_fits)
                elif family=="shell":
                    _sketch_shell(g,label,frame,(u,v),direction+hand*.92,reach*.83,lift*1.52,
                                  math.radians(options["opening"]),options["flutes"],detail,local_fits)
                    _carved_scroll(g,label,frame,(u,v),direction-hand*.63,reach*.74,
                                   spread*.68,lift*1.12,-hand,amount,rng.randrange(2**30),
                                   detail,local_fits,2)
                else:
                    for band in range(1,options["bands"]+1):
                        for side in (-1,1):
                            angle=direction+side*(.29+options["split"]*band)
                            length=reach*(1.+.085*band)
                            _carved_leaf(g,label,frame,(u,v),angle,length,spread*.63/(.74+.26*band),
                                         lift*(1.32-.12*band),-side,amount,detail,local_fits)
