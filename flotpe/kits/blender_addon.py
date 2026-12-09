"""FL: OTPE 3D Kit Studio inside Blender 4.x/5.x (2048x2048 PES 2021 / Football Life UV)."""

import math
import os
import sys

import bmesh
import bpy
from bpy.props import StringProperty
from bpy_extras.io_utils import ImportHelper
from mathutils import Euler

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kitmesh  # noqa: E402

W, H = 2048.0, 2048.0
IMAGE = [None]


def _uv(x, y):
    return (x / W, 1.0 - y / H)


def grid(bm, uvl, xyz, uvs):
    verts = [[bm.verts.new(p) for p in row] for row in xyz]
    for r in range(len(verts) - 1):
        for c in range(len(verts[r]) - 1):
            f = bm.faces.new((verts[r][c], verts[r][c + 1], verts[r + 1][c + 1], verts[r + 1][c]))
            f.smooth = True
            for loop, uv in zip(f.loops, (uvs[r][c], uvs[r][c + 1], uvs[r + 1][c + 1], uvs[r + 1][c])):
                loop[uvl].uv = uv


def new_object(name, grids, material):
    bm = bmesh.new()
    uvl = bm.loops.layers.uv.new("UVMap")
    for xyz, uvs in grids:
        grid(bm, uvl, xyz, [[_uv(*p) for p in row] for row in uvs])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    obj.data.materials.append(material)
    return obj


class FLOTPE_OT_Save(bpy.types.Operator):
    bl_idname = "flotpe.save"
    bl_label = "Save to FL: OTPE"

    def execute(self, context):
        IMAGE[0].save()
        self.report({"INFO"}, "Saved: FL: OTPE reloads the kit automatically.")
        return {"FINISHED"}


class FLOTPE_OT_View(bpy.types.Operator):
    bl_idname = "flotpe.view"
    bl_label = "View"
    side: StringProperty(default="front")

    def execute(self, context):
        turn = {"front": 0.0, "back": 180.0, "left": 90.0, "right": -90.0}[self.side]
        for area in context.screen.areas:
            if area.type == "VIEW_3D":
                r3d = area.spaces[0].region_3d
                r3d.view_location = (0.0, 0.0, 0.92)
                r3d.view_distance = 2.6
                r3d.view_rotation = Euler((math.radians(90.0), 0.0, math.radians(turn))).to_quaternion()
        return {"FINISHED"}


class FLOTPE_OT_Stamp(bpy.types.Operator, ImportHelper):
    bl_idname = "flotpe.stamp"
    bl_label = "Load logo (PNG)"
    filter_glob: StringProperty(default="*.png;*.webp;*.jpg", options={"HIDDEN"})

    def execute(self, context):
        tex = bpy.data.textures.new("Logo", type="IMAGE")
        tex.image = bpy.data.images.load(self.filepath, check_existing=True)
        brush = context.tool_settings.image_paint.brush
        brush.texture_slot.texture = tex
        brush.texture_slot.map_mode = "STENCIL"
        brush.color = (1.0, 1.0, 1.0)
        brush.strength = 1.0
        return {"FINISHED"}


class FLOTPE_PT_Panel(bpy.types.Panel):
    bl_label = "FL: OTPE Kit Studio"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "FL: OTPE"

    def draw(self, context):
        col = self.layout.column(align=True)
        col.operator("flotpe.save", icon="FILE_TICK")
        col.separator()
        row = col.row(align=True)
        for s in ("front", "back", "left", "right"):
            op = row.operator("flotpe.view", text=s.title())
            op.side = s
        col.separator()
        col.operator("flotpe.stamp", icon="IMAGE_DATA")


def setup(tex_path: str):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    img = bpy.data.images.load(tex_path, check_existing=True)
    IMAGE[0] = img
    mat = bpy.data.materials.new("KitMat")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    body_mat = bpy.data.materials.new("Mannequin")
    body_mat.diffuse_color = (0.28, 0.30, 0.35, 1.0)

    objs = [new_object(name, kitmesh.grids(builder), mat) for name, builder in kitmesh.PARTS]
    new_object("Mannequin", kitmesh.grids(kitmesh.body), body_mat)

    bpy.context.view_layer.objects.active = objs[0]
    for o in objs:
        o.select_set(True)
    bpy.ops.object.join()
    bpy.ops.object.mode_set(mode="TEXTURE_PAINT")
    for cls in (FLOTPE_OT_Save, FLOTPE_OT_View, FLOTPE_OT_Stamp, FLOTPE_PT_Panel):
        bpy.utils.register_class(cls)


if "--" in sys.argv:
    setup(sys.argv[sys.argv.index("--") + 1])
