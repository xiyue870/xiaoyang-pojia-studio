# -*- coding: utf-8 -*-
"""小洋破甲 · Blender 三维 UI 资产生成器。

用 Blender 后台渲染两张透明背景 PNG，配色对齐 Web 主题（青 #00e5a8 / 紫 #7c5cff / 蓝 #3ea6ff）：
  1. pojia_core.png  — 破甲能量核心（发光晶体 + 双环 + 卫星点），总览页装饰
  2. pojia_mark.png  — 立体品牌徽标（八面体晶核），替代扁平"洋"字

用法：blender -b -t 4 --python tools/make_ui_assets.py -- <输出目录>
"""
import bpy
import math
import os
import sys

OUT = sys.argv[-1] if "--" in sys.argv and os.path.isdir(sys.argv[-1]) else os.path.dirname(os.path.abspath(__file__))
os.makedirs(OUT, exist_ok=True)

CYAN = (0.00, 0.90, 0.66, 1)
PURPLE = (0.49, 0.36, 1.00, 1)
BLUE = (0.24, 0.65, 1.00, 1)


def clear():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for d in (bpy.data.meshes, bpy.data.materials, bpy.data.cameras, bpy.data.lights):
        for x in list(d):
            d.remove(x)


def emission_mat(name, color, strength=2.0, metal=0.0, rough=0.25):
    """纯 Emission 着色：颜色饱和、亮度可控，不受灯光污染。"""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = color
    em.inputs["Strength"].default_value = strength
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    return m


def add_glow_glare():
    """Eevee 泛光：兼容不同 Blender 版本的 Glare 节点 API。"""
    try:
        sc = bpy.context.scene
        sc.use_nodes = True
        tree = sc.node_tree
        tree.nodes.clear()
        rl = tree.nodes.new("CompositorNodeRLayers")
        gl = tree.nodes.new("CompositorNodeGlare")
        try:
            gl.glare_type = "BLOOM"
        except Exception:
            try:
                gl.glare_type = "FOG_GLOW"
            except Exception:
                pass
        for prop, val in (("quality", "HIGH"), ("threshold", 0.6), ("size", 7)):
            try:
                setattr(gl, prop, val)
            except Exception:
                pass
        try:
            gl.mix = -0.85
        except Exception:
            pass
        comp = tree.nodes.new("CompositorNodeComposite")
        tree.links.new(rl.outputs["Image"], gl.inputs["Image"])
        tree.links.new(gl.outputs["Image"], comp.inputs["Image"])
    except Exception as e:
        print("glare skipped:", e)


def setup_render(res=1024, samples=48):
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in \
        [i.identifier for i in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items] else "BLENDER_EEVEE"
    sc.render.resolution_x = res
    sc.render.resolution_y = res
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = True
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGBA"
    # 关键：默认 AgX 把自发光压成灰白；Standard 保留纯色与霓虹感
    try:
        sc.view_settings.view_transform = "Standard"
    except Exception:
        pass
    try:
        sc.eevee.taa_render_samples = samples
    except Exception:
        pass
    # 背景世界设为纯黑，避免透明区边缘发灰
    try:
        w = bpy.data.worlds["World"] if "World" in bpy.data.worlds else bpy.data.worlds.new("World")
        w.use_nodes = True
        bg = w.node_tree.nodes.get("Background")
        if bg:
            bg.inputs[0].default_value = (0, 0, 0, 1)
            bg.inputs[1].default_value = 0.0
        sc.world = w
    except Exception:
        pass
    add_glow_glare()


def add_camera(dist=6.5, loc=(4.5, -7.5, 4.0)):
    bpy.ops.object.camera_add(location=loc)
    cam = bpy.context.object
    direction = (-cam.location.x, -cam.location.y, -cam.location.z * 0.45)
    cam.rotation_euler = (math.atan2(direction[1], math.sqrt(direction[0] ** 2 + direction[2] ** 2)),
                          0, math.atan2(-direction[0], direction[2]))
    # 用 track-to 更稳
    from mathutils import Vector
    target = Vector((0, 0, 0))
    d = target - cam.location
    cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.camera = cam
    return cam


def add_area(name, loc, color, power, size=5):
    data = bpy.data.lights.new(name, type="AREA")
    data.energy = power
    data.color = color[:3]
    data.shape = "DISK"
    data.size = size
    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    obj.location = loc
    from mathutils import Vector
    obj.rotation_euler = (Vector((0, 0, 0)) - obj.location).to_track_quat("-Z", "Y").to_euler()
    return obj


def render_core(path):
    clear()
    setup_render(1200, 64)
    add_camera(loc=(4.5, -8.0, 5.0))

    # 中央晶核：二十面体，金属质感 + 青色自发光
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=1, radius=1.15, location=(0, 0, 0))
    core = bpy.context.object
    core.name = "Core"
    core.rotation_euler = (0.3, 0.5, 0.2)
    core.data.materials.append(emission_mat("core_mat", CYAN, 0.85, metal=0.85, rough=0.18))

    # 内层线框壳：略大，wireframe modifier
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2, radius=1.32)
    shell = bpy.context.object
    shell.name = "WireShell"
    wf = shell.modifiers.new("wire", "WIREFRAME")
    wf.thickness = 0.018
    shell.data.materials.append(emission_mat("wire_mat", PURPLE, 0.55))

    # 双环
    for i, (rad, col, rot, tube) in enumerate(
        [(2.05, PURPLE, (1.15, 0.25, 0.0), 0.032),
         (2.55, BLUE, (0.2, 1.35, 0.4), 0.022)]):
        bpy.ops.mesh.primitive_torus_add(major_radius=rad, minor_radius=tube,
                                         major_segments=96, minor_segments=8)
        ring = bpy.context.object
        ring.name = "Ring%d" % i
        ring.rotation_euler = rot
        ring.data.materials.append(emission_mat("ring%d_mat" % i, col, 0.75))

    # 卫星光点
    for i in range(8):
        a = 2 * math.pi * i / 8
        r = 2.05
        bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=8, radius=0.075,
                                             location=(r * math.cos(a), r * math.sin(a), 0.35 * math.sin(2 * a)))
        s = bpy.context.object
        s.name = "Sat%d" % i
        s.data.materials.append(emission_mat("sat%d_mat" % i, CYAN if i % 2 == 0 else PURPLE, 1.1))

    # 悬浮碎片
    import random
    random.seed(42)
    for i in range(16):
        a = random.uniform(0, 2 * math.pi)
        rr = random.uniform(1.7, 3.1)
        z = random.uniform(-0.9, 1.4)
        bpy.ops.mesh.primitive_cube_add(size=random.uniform(0.05, 0.14),
                                        location=(rr * math.cos(a), rr * math.sin(a), z))
        f = bpy.context.object
        f.rotation_euler = (random.random() * 3, random.random() * 3, random.random() * 3)
        f.data.materials.append(emission_mat("frag%d_mat" % i, BLUE if i % 3 else CYAN, 0.7))

    add_area("key", (-4, -5, 7), CYAN[:3], 900, 8)
    add_area("rim", (5, 4, 3), PURPLE[:3], 1200, 6)
    add_area("fill", (0, -6, -3), BLUE[:3], 500, 7)

    bpy.context.scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    print("saved:", path)


def render_mark(path):
    clear()
    setup_render(512, 48)
    add_camera(loc=(3.5, -6.5, 3.5))

    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=0, radius=1.4)
    gem = bpy.context.object
    gem.name = "Gem"
    gem.rotation_euler = (0.35, 0.2, 0.5)
    gem.data.materials.append(emission_mat("gem_mat", CYAN, 0.9, metal=0.7, rough=0.12))

    bpy.ops.mesh.primitive_torus_add(major_radius=1.9, minor_radius=0.05, major_segments=80)
    halo = bpy.context.object
    halo.name = "Halo"
    halo.rotation_euler = (1.3, 0.3, 0.2)
    halo.data.materials.append(emission_mat("halo_mat", PURPLE, 0.8))

    bpy.ops.mesh.primitive_torus_add(major_radius=2.15, minor_radius=0.03, major_segments=80)
    halo2 = bpy.context.object
    halo2.name = "Halo2"
    halo2.rotation_euler = (0.1, 1.2, 0.5)
    halo2.data.materials.append(emission_mat("halo2_mat", BLUE, 0.8))

    add_area("k", (-3, -4, 6), CYAN[:3], 800, 6)
    add_area("r", (4, 3, 2), PURPLE[:3], 1000, 5)

    bpy.context.scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    print("saved:", path)


if __name__ == "__main__":
    render_core(os.path.join(OUT, "pojia_core.png"))
    render_mark(os.path.join(OUT, "pojia_mark.png"))
    print("DONE", OUT)
