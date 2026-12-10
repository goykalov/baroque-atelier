from collections import Counter
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"atelier"))

from palace_carving import _carved_ribbon, taper_carved_ends
from palace_room import RoomMeshes
from palace_sketch import (GUIDE_CONCEPTS, SketchSurface, _sketch_shell, carve_sketch,
                           concept_guides, motif_checked, project_sketch_point, sketch_checked)


class SketchGeometryTests(unittest.TestCase):
    def setUp(self):
        self.size=(12000.,8500.,6800.)
        self.surface=SketchSurface(self.size)

    def test_open_profile_tapers_without_lowering_the_roof_join(self):
        path = [(x,0.,20.,38.) for x in range(0,200,20)]
        finished = taper_carved_ends(path, end=False)
        self.assertLess(finished[0][3],path[0][3]*.1)
        self.assertEqual(finished[-1],path[-1])
        self.assertEqual(finished[5],path[5])
        room = RoomMeshes()
        self.assertTrue(_carved_ribbon(room,"test",lambda x,y,z:(x,y,z),finished))

    def test_each_concept_crosses_the_cove_in_the_same_room(self):
        plan={"layout":[{"x":.2,"y":-.17,"rx":.52,"ry":.31}]}
        geometry=[]
        for concept in GUIDE_CONCEPTS:
            guides=concept_guides(plan,self.size,concept)
            room=RoomMeshes(carving=.55)
            carve_sketch(room,sketch_checked({"guides":guides}),self.surface,1,1.15)
            zones={zone.split(" · ")[0] for zone,_ in room.parts}
            self.assertEqual(zones,{"Портал","Переход","Потолок"})
            geometry.append(room.parts)
        self.assertTrue(all(a!=b for i,a in enumerate(geometry) for b in geometry[i+1:]))

    def test_projection_roundtrip(self):
        for u,v in ((-.3,-.17),(.2,0),(.27,.042),(.35,.25),(-.21,.68)):
            world=self.surface.frame(*self.surface.uv((u,v)))
            restored=project_sketch_point(world,self.size)
            self.assertAlmostEqual(restored[0],u)
            self.assertAlmostEqual(restored[1],v)
        with self.assertRaises(ValueError):
            project_sketch_point((0,0,2000),self.size)

    def test_attachment_recipe_changes_geometry_and_cannot_refer_to_itself(self):
        source = {"guides": [[[-.29,.21],[-.26,.39],[-.33,.52]]]}
        motif = {"family": "shell", "attachments": [
            {"shape": "curl", "parent": 0, "angle": 45},
            {"shape": "leaf", "parent": 1, "angle": -25}]}
        recipe = sketch_checked(dict(source, motif=motif))
        old, revised = RoomMeshes(), RoomMeshes()
        carve_sketch(old, recipe, self.surface, 2, 1)
        recipe["motif"]["controls"]["length_2"] = .9
        carve_sketch(revised, recipe, self.surface, 2, 1)
        self.assertNotEqual(old.parts, revised.parts)
        motif["attachments"][1]["parent"] = 2
        with self.assertRaises(ValueError):
            motif_checked(motif)

    def test_shell_forms_a_closed_oriented_piece(self):
        room=RoomMeshes()
        _sketch_shell(room,"shell",lambda u,v,h:(u,v,h),(0,0),.8,210,41,1.3,9,2,lambda *_:True)
        _,faces=room.parts["shell","plaster"]
        edges=Counter()
        for index in range(0,len(faces),3):
            a,b,c=faces[index:index+3]
            edges.update(((a,b),(b,c),(c,a)))
        self.assertTrue(all(count==edges[b,a]==1 for (a,b),count in edges.items()))

    def test_ceiling_reservation_keeps_portal_geometry(self):
        source={"guides":[[[-.15,-.26],[-.34,-.14],[-.30,.06],[-.29,.19],
                           [-.13,.37],[-.05,.55],[.13,.78]]]}
        sketch=sketch_checked(source)
        clip=sketch_checked(dict(source,keepouts=[[[-.18,.40],[.15,.40],[.15,.68],[-.18,.68]]]))
        initial,edited=RoomMeshes(carving=.55),RoomMeshes(carving=.55)
        carve_sketch(initial,sketch,self.surface,2,1.1)
        carve_sketch(edited,clip,self.surface,2,1.1)
        wall=("Портал · эскиз 1","plaster")
        ceiling=("Потолок · эскиз 1","plaster")
        self.assertEqual(initial.parts[wall],edited.parts[wall])
        self.assertNotEqual(initial.parts[ceiling],edited.parts[ceiling])
        self.assertIn(("Переход · эскиз 1","plaster"),edited.parts)
        vertices=edited.parts[ceiling][0]
        for i in range(0,len(vertices),3):
            u,v=self.surface.normalize(*self.surface.roof_point(vertices[i],vertices[i+1]))
            self.assertFalse(-.18<=u<=.15 and .40<=v<=.68)
