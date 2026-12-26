"""
Roblox-style blocky magic-academy scene for headless Blender rendering.

Everything is procedural (no external assets): academy + clock tower,
courtyard, blocky hero / rival / students, purple crystal, camera move,
character animation, crystal explosion and the WARNING title.

Run locally:
    blender -b --factory-startup --python blender/scene.py -- \
        --frames 150 --fps 30 --width 720 --height 1280 \
        --samples 16 --output output

Frames are written as <output>/frame_0001.png, frame_0002.png, ...
The GitHub Actions workflow encodes them into an MP4 with ffmpeg.
"""

import argparse
import math
import os
import sys

import bpy
from mathutils import Vector


# --------------------------------------------------------------------------
# Arguments (everything after "--" when Blender launches this script)
# --------------------------------------------------------------------------
def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser(description="Blocky academy render")
    parser.add_argument("--frames", type=int, default=150)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--width", type=int, default=720)
    parser.add_argument("--height", type=int, default=1280)
    parser.add_argument("--samples", type=int, default=16)
    parser.add_argument("--output", default="output")
    args = parser.parse_args(argv)
    args.frames = max(2, args.frames)
    args.fps = max(1, args.fps)
    args.width = max(16, args.width)
    args.height = max(16, args.height)
    args.samples = max(1, args.samples)
    return args


ARGS = parse_args()
TOTAL = ARGS.frames


def frame_at(fraction):
    """Frame number for a 0..1 point in the shot."""
    return max(1, min(TOTAL, 1 + round(fraction * (TOTAL - 1))))


# --------------------------------------------------------------------------
# Scene reset + materials
# --------------------------------------------------------------------------
def clear_scene():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for block in (bpy.data.meshes, bpy.data.curves, bpy.data.cameras,
                  bpy.data.lights, bpy.data.materials):
        for item in list(block):
            if item.users == 0:
                block.remove(item)


# Clear BEFORE creating any materials: clear_scene() purges unused
# datablocks, so calling it after the palette below exists would delete
# those materials and leave the globals pointing at removed datablocks
# (ReferenceError: Material "..." has been removed on first use).
clear_scene()

MATERIALS = {}


def material(name, color, roughness=0.65, metallic=0.0,
             emission=None, emission_strength=0.0):
    if name in MATERIALS:
        return MATERIALS[name]
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*color, 1.0)
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = metallic
    if emission is not None:
        # Blender 4.x renamed "Emission" -> "Emission Color".
        for socket in ("Emission Color", "Emission"):
            if socket in bsdf.inputs:
                bsdf.inputs[socket].default_value = (*emission, 1.0)
                break
        if "Emission Strength" in bsdf.inputs:
            bsdf.inputs["Emission Strength"].default_value = emission_strength
    MATERIALS[name] = mat
    return mat


# Palette
STONE = material("stone", (0.72, 0.66, 0.58))
STONE_DARK = material("stone_dark", (0.45, 0.40, 0.36))
ROOF = material("roof_purple", (0.23, 0.12, 0.42))
TRIM = material("trim_gold", (0.85, 0.62, 0.20), metallic=0.35, roughness=0.35)
WINDOW = material("window_glow", (1.0, 0.78, 0.35),
                  emission=(1.0, 0.72, 0.25), emission_strength=2.2)
DOOR = material("door", (0.16, 0.09, 0.20))
GROUND = material("courtyard", (0.55, 0.52, 0.48))
GRASS = material("grass", (0.20, 0.55, 0.25))
PATH = material("path", (0.78, 0.70, 0.55))
TRUNK = material("trunk", (0.35, 0.22, 0.12))
LEAF = material("leaf", (0.16, 0.48, 0.22))
LEAF_LIGHT = material("leaf_light", (0.28, 0.62, 0.28))
CRYSTAL = material("crystal", (0.55, 0.20, 1.0), roughness=0.15,
                   emission=(0.55, 0.15, 1.0), emission_strength=3.0)
BLACK = material("black", (0.03, 0.03, 0.04), roughness=0.5)
WHITE = material("white", (0.95, 0.95, 0.97))
RED_TEXT = material("warning_red", (1.0, 0.08, 0.08),
                    emission=(1.0, 0.05, 0.05), emission_strength=2.5)
GOLD_TEXT = material("boom_gold", (1.0, 0.75, 0.15),
                     emission=(1.0, 0.65, 0.10), emission_strength=2.5)


# --------------------------------------------------------------------------
# Primitive helpers
# --------------------------------------------------------------------------
def _finish(obj, name, mat, parent):
    obj.name = name
    if mat is not None and hasattr(obj.data, "materials"):
        obj.data.materials.append(mat)
    if parent is not None:
        obj.parent = parent
    return obj


def cube(name, location, dimensions, mat, parent=None, rotation=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(location=location, rotation=rotation)
    obj = bpy.context.active_object
    obj.dimensions = dimensions
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    return _finish(obj, name, mat, parent)


def cylinder(name, location, radius, depth, mat, parent=None,
             rotation=(0, 0, 0), vertices=20):
    bpy.ops.mesh.primitive_cylinder_add(
        radius=radius, depth=depth, location=location,
        rotation=rotation, vertices=vertices)
    return _finish(bpy.context.active_object, name, mat, parent)


def cone(name, location, radius1, radius2, depth, mat, parent=None,
         rotation=(0, 0, 0), vertices=4):
    bpy.ops.mesh.primitive_cone_add(
        radius1=radius1, radius2=radius2, depth=depth, location=location,
        rotation=rotation, vertices=vertices)
    return _finish(bpy.context.active_object, name, mat, parent)


def sphere(name, location, radius, mat, parent=None):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=radius, location=location)
    obj = bpy.context.active_object
    bpy.ops.object.shade_smooth()
    return _finish(obj, name, mat, parent)


def empty(name, location):
    obj = bpy.data.objects.new(name, None)
    obj.location = location
    bpy.context.collection.objects.link(obj)
    return obj


def key(obj, frame, location=None, rotation=None, scale=None):
    if location is not None:
        obj.location = location
        obj.keyframe_insert(data_path="location", frame=frame)
    if rotation is not None:
        obj.rotation_euler = rotation
        obj.keyframe_insert(data_path="rotation_euler", frame=frame)
    if scale is not None:
        obj.scale = scale
        obj.keyframe_insert(data_path="scale", frame=frame)


# --------------------------------------------------------------------------
# Environment: academy, courtyard, props
# --------------------------------------------------------------------------
def build_academy():
    # Main hall + wings (front faces -Y, toward the camera).
    cube("academy_main", (0, 10, 3.5), (15, 3.5, 7), STONE)
    cube("academy_wing_l", (-9.5, 10.5, 2.75), (5, 3, 5.5), STONE)
    cube("academy_wing_r", (9.5, 10.5, 2.75), (5, 3, 5.5), STONE)
    # Pyramid roofs (4-sided cones rotated 45 degrees).
    for name, x, y, z, r in (("roof_main", 0, 10, 8.6, 8.6),
                             ("roof_l", -9.5, 10.5, 6.7, 3.6),
                             ("roof_r", 9.5, 10.5, 6.7, 3.6)):
        cone(name, (x, y, z), r, 0.0, 3.2, ROOF,
             rotation=(0, 0, math.radians(45)))
    # Clock tower.
    cube("clock_tower", (0, 9.6, 6), (3.4, 3.4, 12), STONE)
    cone("tower_roof", (0, 9.6, 13.8), 2.9, 0.0, 3.6, ROOF,
         rotation=(0, 0, math.radians(45)))
    sphere("tower_orb", (0, 9.6, 15.9), 0.35, CRYSTAL)
    cylinder("clock_face", (0, 7.82, 10.2), 1.05, 0.18, WHITE,
             rotation=(math.radians(90), 0, 0))
    cube("clock_hand_h", (0, 7.68, 10.45), (0.12, 0.06, 0.55), BLACK)
    cube("clock_hand_m", (0.28, 7.68, 10.2), (0.62, 0.06, 0.12), BLACK)
    # Entrance, columns, steps.
    cube("door", (0, 8.18, 1.7), (2.4, 0.25, 3.4), DOOR)
    cube("door_trim", (0, 8.10, 3.6), (3.0, 0.3, 0.45), TRIM)
    for i, x in enumerate((-4.8, -2.4, 2.4, 4.8)):
        cylinder(f"column_{i}", (x, 7.9, 2.6), 0.32, 5.2, STONE_DARK)
    for i in range(3):
        cube(f"step_{i}", (0, 7.4 - i * 0.55, 0.18 + (2 - i) * 0.16),
             (6.5 - i * 0.8, 0.7, 0.32), STONE_DARK)
    # Glowing windows on main hall and wings.
    for row, z in enumerate((2.2, 4.6)):
        for col, x in enumerate((-6.2, -4.2, 4.2, 6.2)):
            cube(f"window_{row}_{col}", (x, 8.22, z), (1.0, 0.12, 1.5), WINDOW)
    for side, cx in (("l", -9.5), ("r", 9.5)):
        for row, z in enumerate((1.9, 3.9)):
            for col, dx in enumerate((-1.3, 1.3)):
                cube(f"window_{side}_{row}_{col}", (cx + dx, 8.95, z),
                     (0.9, 0.12, 1.3), WINDOW)
    # Purple banners.
    for i, x in enumerate((-3.4, 3.4)):
        cube(f"banner_{i}", (x, 8.05, 5.2), (0.9, 0.10, 2.6), ROOF)
        cube(f"banner_star_{i}", (x, 7.96, 5.6), (0.4, 0.06, 0.4), TRIM,
             rotation=(0, 0, math.radians(45)))


def build_courtyard():
    cube("ground", (0, 0, -0.25), (44, 40, 0.5), GROUND)
    cube("grass_l", (-14, -2, 0.02), (14, 30, 0.08), GRASS)
    cube("grass_r", (14, -2, 0.02), (14, 30, 0.08), GRASS)
    cube("path", (0, -1, 0.04), (5.5, 22, 0.08), PATH)
    # Arena ring where the confrontation happens.
    cylinder("arena", (0, 0.5, 0.10), 5.2, 0.2, STONE_DARK, vertices=36)
    cylinder("arena_inner", (0, 0.5, 0.22), 4.6, 0.06, PATH, vertices=36)
    # Blocky trees.
    for i, (x, y, s) in enumerate(((-11, 4, 1.1), (11, 4, 1.0),
                                   (-12.5, -6, 0.9), (12.5, -6, 1.15),
                                   (-8.5, -11, 0.8), (8.5, -11, 0.85))):
        cylinder(f"trunk_{i}", (x, y, 1.1 * s), 0.28 * s, 2.2 * s, TRUNK)
        cube(f"leaves_{i}", (x, y, 3.1 * s), (2.4 * s, 2.4 * s, 2.2 * s), LEAF)
        cube(f"leaves_top_{i}", (x, y, 4.4 * s),
             (1.6 * s, 1.6 * s, 1.4 * s), LEAF_LIGHT)
    # Lamps with glowing orbs.
    for i, (x, y) in enumerate(((-4.2, -6), (4.2, -6), (-4.2, 5.5), (4.2, 5.5))):
        cylinder(f"lamp_pole_{i}", (x, y, 1.6), 0.09, 3.2, BLACK)
        sphere(f"lamp_orb_{i}", (x, y, 3.45), 0.32, WINDOW)
    # Side pillars framing the arena.
    for i, x in enumerate((-6.4, 6.4)):
        cube(f"pillar_{i}", (x, 3.5, 2.4), (0.9, 0.9, 4.8), STONE)
        cone(f"pillar_cap_{i}", (x, 3.5, 5.35), 0.95, 0.0, 1.1, ROOF,
             rotation=(0, 0, math.radians(45)))


# --------------------------------------------------------------------------
# Blocky characters
# --------------------------------------------------------------------------
def make_character(name, position, skin, hair, shirt, pants, scale=1.0):
    root = empty(name, position)
    skin_m = material(f"{name}_skin", skin)
    hair_m = material(f"{name}_hair", hair)
    shirt_m = material(f"{name}_shirt", shirt)
    pants_m = material(f"{name}_pants", pants)

    parts = {"root": root}
    parts["leg_l"] = cube(f"{name}_leg_l", (-0.34, 0, 0.58),
                          (0.56, 0.62, 1.16), pants_m, parent=root)
    parts["leg_r"] = cube(f"{name}_leg_r", (0.34, 0, 0.58),
                          (0.56, 0.62, 1.16), pants_m, parent=root)
    parts["torso"] = cube(f"{name}_torso", (0, 0, 1.88),
                          (1.42, 0.72, 1.45), shirt_m, parent=root)
    parts["arm_l"] = cube(f"{name}_arm_l", (-0.98, 0, 1.88),
                          (0.46, 0.54, 1.42), shirt_m, parent=root)
    parts["arm_r"] = cube(f"{name}_arm_r", (0.98, 0, 1.88),
                          (0.46, 0.54, 1.42), shirt_m, parent=root)
    parts["hand_l"] = cube(f"{name}_hand_l", (-0.98, 0, 1.10),
                           (0.48, 0.56, 0.30), skin_m, parent=root)
    parts["hand_r"] = cube(f"{name}_hand_r", (0.98, 0, 1.10),
                           (0.48, 0.56, 0.30), skin_m, parent=root)
    parts["head"] = cube(f"{name}_head", (0, 0, 3.22),
                         (1.14, 1.02, 1.14), skin_m, parent=root)
    # Hair: top slab + fringe + back, classic blocky look.
    cube(f"{name}_hair_top", (0, 0.04, 3.86), (1.24, 1.12, 0.30), hair_m,
         parent=root)
    cube(f"{name}_hair_front", (0, -0.50, 3.62), (1.24, 0.16, 0.42), hair_m,
         parent=root)
    cube(f"{name}_hair_back", (0, 0.52, 3.35), (1.24, 0.16, 0.95), hair_m,
         parent=root)
    # Face on the -Y side (toward camera).
    cube(f"{name}_eye_l", (-0.27, -0.53, 3.28), (0.15, 0.05, 0.26), BLACK,
         parent=root)
    cube(f"{name}_eye_r", (0.27, -0.53, 3.28), (0.15, 0.05, 0.26), BLACK,
         parent=root)
    cube(f"{name}_mouth", (0, -0.53, 2.92), (0.34, 0.05, 0.09), BLACK,
         parent=root)
    root.scale = (scale, scale, scale)
    return parts


# --------------------------------------------------------------------------
# Crystal, shards, text
# --------------------------------------------------------------------------
def build_crystal():
    root = empty("crystal_root", (3.6, 3.2, 0))
    cylinder("crystal_base", (0, 0, 0.45), 0.95, 0.9, STONE_DARK, parent=root)
    top = cone("crystal_top", (0, 0, 2.45), 0.85, 0.0, 2.3, CRYSTAL,
               parent=root, vertices=6)
    bottom = cone("crystal_bottom", (0, 0, 1.25), 0.0, 0.85, 1.1, CRYSTAL,
                  parent=root, vertices=6)
    # Orbiting mini crystals.
    minis = []
    for i in range(3):
        angle = i * math.tau / 3
        mini = cone(f"crystal_mini_{i}",
                    (math.cos(angle) * 1.5, math.sin(angle) * 1.5, 2.2),
                    0.28, 0.0, 0.8, CRYSTAL, parent=root, vertices=6)
        minis.append(mini)
    # Explosion shards, hidden (tiny) until the blast.
    shards = []
    for i in range(14):
        angle = i * math.tau / 14
        shard = cone(f"shard_{i}", (3.6, 3.2, 2.2), 0.22, 0.0, 0.85,
                     CRYSTAL, vertices=5)
        shard.scale = (0.001, 0.001, 0.001)
        shards.append((shard, angle))
    # Purple point light inside the crystal.
    light_data = bpy.data.lights.new("crystal_light", type="POINT")
    light_data.energy = 60
    light_data.color = (0.62, 0.25, 1.0)
    light = bpy.data.objects.new("crystal_light", light_data)
    light.location = (3.6, 2.4, 2.6)
    bpy.context.collection.objects.link(light)
    return root, top, bottom, minis, shards, light


def make_text(name, body, location, size, mat):
    curve = bpy.data.curves.new(name, type="FONT")
    curve.body = body
    curve.size = size
    curve.align_x = "CENTER"
    curve.align_y = "CENTER"
    curve.extrude = 0.04
    obj = bpy.data.objects.new(name, curve)
    obj.location = location
    # Face the camera (-Y) while keeping text upright.
    obj.rotation_euler = (math.radians(90), 0, 0)
    bpy.context.collection.objects.link(obj)
    curve.materials.append(mat)
    obj.scale = (0.001, 0.001, 0.001)
    return obj


# --------------------------------------------------------------------------
# Lighting, world, camera
# --------------------------------------------------------------------------
def build_lights_and_camera():
    world = bpy.data.worlds.new("world") if not bpy.data.worlds else bpy.data.worlds[0]
    bpy.context.scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes["Background"]
    bg.inputs[0].default_value = (0.45, 0.65, 0.95, 1.0)  # sky blue
    bg.inputs[1].default_value = 0.55

    sun_data = bpy.data.lights.new("sun", type="SUN")
    sun_data.energy = 3.2
    sun_data.angle = 0.25
    sun = bpy.data.objects.new("sun", sun_data)
    sun.rotation_euler = (math.radians(52), 0, math.radians(-32))
    bpy.context.collection.objects.link(sun)

    fill_data = bpy.data.lights.new("fill", type="AREA")
    fill_data.energy = 350
    fill_data.shape = "RECTANGLE"
    fill_data.size = 10
    fill = bpy.data.objects.new("fill", fill_data)
    fill.location = (0, -13, 9)
    fill.rotation_euler = (math.radians(65), 0, 0)
    bpy.context.collection.objects.link(fill)

    cam_data = bpy.data.cameras.new("camera")
    cam_data.lens = 34
    camera = bpy.data.objects.new("camera", cam_data)
    bpy.context.collection.objects.link(camera)
    bpy.context.scene.camera = camera
    return camera


def camera_key(camera, frame, location, look_at):
    camera.location = location
    direction = Vector(look_at) - Vector(location)
    camera.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    camera.keyframe_insert(data_path="location", frame=frame)
    camera.keyframe_insert(data_path="rotation_euler", frame=frame)


# --------------------------------------------------------------------------
# Animation: weakest student -> challenge -> wristband off -> awakening
# --------------------------------------------------------------------------
def animate(hero, rival, students, crystal, camera):
    root, top, bottom, minis, shards, light = crystal
    hero_root, rival_root = hero["root"], rival["root"]

    # Hero starts small/crouched in the arena, then stands and steps forward.
    for frac, loc, scl in (
            (0.00, (0.4, -0.6, 0), (0.92, 0.92, 0.80)),
            (0.30, (0.4, -0.6, 0), (0.92, 0.92, 0.80)),
            (0.46, (0.4, -0.9, 0), (0.98, 0.98, 0.98)),
            (0.60, (0.4, -1.5, 0), (1.02, 1.02, 1.02)),
            (1.00, (0.4, -1.7, 0), (1.05, 1.05, 1.05))):
        key(hero_root, frame_at(frac), location=loc, scale=scl)
    # Hero arms: hanging -> thrown wide at the reveal.
    for arm, sign in ((hero["arm_l"], 1), (hero["arm_r"], -1)):
        key(arm, frame_at(0.0), rotation=(0, 0, 0))
        key(arm, frame_at(0.55), rotation=(0, 0, 0))
        key(arm, frame_at(0.66),
            rotation=(0, sign * math.radians(68), 0))
        key(arm, frame_at(1.0),
            rotation=(0, sign * math.radians(58), 0))
    # Head lifts.
    key(hero["head"], frame_at(0.0), rotation=(math.radians(16), 0, 0))
    key(hero["head"], frame_at(0.46), rotation=(0, 0, 0))

    # Black wristband on the hero's left wrist; it falls at the reveal.
    band = cube("wristband", (-0.58, -1.5, 1.28), (0.58, 0.66, 0.30), BLACK)
    key(band, frame_at(0.0), location=(-0.58, -0.6, 1.05),
        rotation=(0, 0, 0))
    key(band, frame_at(0.56), location=(-0.58, -1.5, 1.28),
        rotation=(0, 0, 0))
    key(band, frame_at(0.63), location=(-0.95, -1.9, 0.45),
        rotation=(math.radians(70), 0, math.radians(40)))
    key(band, frame_at(0.68), location=(-1.15, -2.1, 0.16),
        rotation=(math.radians(90), 0, math.radians(40)))
    key(band, frame_at(1.0), location=(-1.15, -2.1, 0.16),
        rotation=(math.radians(90), 0, math.radians(40)))

    # Rival walks in from the left, points and laughs (head bob), recoils.
    for frac, loc in ((0.00, (-6.5, 1.2, 0)), (0.28, (-3.1, 0.2, 0)),
                      (0.62, (-3.1, 0.2, 0)), (0.72, (-3.9, 0.9, 0.25)),
                      (0.80, (-4.1, 1.1, 0)), (1.00, (-4.1, 1.1, 0))):
        key(rival_root, frame_at(frac), location=loc)
    # Leg swing while walking in.
    for i in range(7):
        frac = 0.02 + i * 0.04
        swing = math.radians(26) * (1 if i % 2 == 0 else -1)
        key(rival["leg_l"], frame_at(frac), rotation=(swing, 0, 0))
        key(rival["leg_r"], frame_at(frac), rotation=(-swing, 0, 0))
    key(rival["leg_l"], frame_at(0.30), rotation=(0, 0, 0))
    key(rival["leg_r"], frame_at(0.30), rotation=(0, 0, 0))
    # Pointing arm + laughing head, then hands up in shock.
    key(rival["arm_r"], frame_at(0.0), rotation=(0, 0, 0))
    key(rival["arm_r"], frame_at(0.34),
        rotation=(math.radians(-82), 0, 0))
    key(rival["arm_r"], frame_at(0.58),
        rotation=(math.radians(-82), 0, 0))
    key(rival["arm_r"], frame_at(0.70),
        rotation=(0, math.radians(-150), 0))
    key(rival["arm_r"], frame_at(1.0),
        rotation=(0, math.radians(-150), 0))
    for i in range(5):
        frac = 0.34 + i * 0.05
        tilt = math.radians(-13) if i % 2 == 0 else math.radians(4)
        key(rival["head"], frame_at(frac), rotation=(tilt, 0, 0))
    key(rival["head"], frame_at(0.66), rotation=(0, 0, 0))

    # Students bounce/laugh early, then freeze with arms up.
    for idx, student in enumerate(students):
        base = student["root"].location.copy()
        for i in range(6):
            frac = 0.05 + i * 0.07
            lift = 0.16 if (i + idx) % 2 == 0 else 0.0
            key(student["root"], frame_at(frac),
                location=(base.x, base.y, lift))
        key(student["root"], frame_at(0.62),
            location=(base.x, base.y, 0))
        for arm, sign in ((student["arm_l"], 1), (student["arm_r"], -1)):
            key(arm, frame_at(0.55), rotation=(0, 0, 0))
            key(arm, frame_at(0.70),
                rotation=(0, sign * math.radians(155), 0))
            key(arm, frame_at(1.0),
                rotation=(0, sign * math.radians(155), 0))

    # Crystal: gentle pulse, violent growth, explosion into shards.
    for frac, scl in ((0.0, 1.0), (0.25, 1.08), (0.50, 1.0),
                      (0.62, 1.25), (0.70, 1.65), (0.735, 2.3),
                      (0.76, 0.001), (1.0, 0.001)):
        key(root, frame_at(frac), scale=(scl, scl, scl))
    key(root, frame_at(0.0), rotation=(0, 0, 0))
    key(root, frame_at(1.0), rotation=(0, 0, math.radians(140)))
    for mini in minis:
        key(mini, frame_at(0.0), rotation=(0, 0, 0))
        key(mini, frame_at(0.72), rotation=(0, 0, math.radians(300)))
    for shard, angle in shards:
        start = (3.6, 3.2, 2.2)
        end = (3.6 + math.cos(angle) * 4.2,
               3.2 + math.sin(angle) * 2.6,
               2.2 + 1.6 * abs(math.sin(angle * 2)))
        key(shard, frame_at(0.735), location=start,
            scale=(0.001, 0.001, 0.001), rotation=(0, 0, 0))
        key(shard, frame_at(0.80), location=end, scale=(1, 1, 1),
            rotation=(math.radians(160), math.radians(90), angle))
        key(shard, frame_at(1.0),
            location=(end[0], end[1], max(0.25, end[2] - 1.8)),
            scale=(1, 1, 1),
            rotation=(math.radians(260), math.radians(140), angle))
    for frac, energy in ((0.0, 60), (0.55, 90), (0.68, 420),
                         (0.735, 1400), (0.82, 260), (1.0, 180)):
        light.data.energy = energy
        light.data.keyframe_insert(data_path="energy", frame=frame_at(frac))

    # BOOM! then the WARNING title.
    boom = make_text("boom_text", "BOOM!", (3.4, 0.6, 4.6), 1.5, GOLD_TEXT)
    key(boom, frame_at(0.73), scale=(0.001, 0.001, 0.001))
    key(boom, frame_at(0.765), scale=(1.25, 1.25, 1.25))
    key(boom, frame_at(0.83), scale=(0.001, 0.001, 0.001))
    warning = make_text("warning_text", "WARNING:\nTHE CREATOR\nHAS AWAKENED.",
                        (0.4, -4.6, 5.6), 0.92, RED_TEXT)
    key(warning, frame_at(0.84), scale=(0.001, 0.001, 0.001))
    key(warning, frame_at(0.885), scale=(1.06, 1.06, 1.06))
    key(warning, frame_at(0.92), scale=(1.0, 1.0, 1.0))
    key(warning, frame_at(1.0), scale=(1.0, 1.0, 1.0))

    # Camera: academy push-in -> hero -> arena -> reveal shake -> warning.
    camera_key(camera, frame_at(0.00), (0, -21, 8.5), (0, 6, 4.5))
    camera_key(camera, frame_at(0.22), (0.4, -10.5, 3.6), (0.4, -0.6, 2.4))
    camera_key(camera, frame_at(0.42), (-7.5, -14, 5.5), (-1.2, 0.5, 2.2))
    camera_key(camera, frame_at(0.60), (4.5, -12, 4.2), (0.6, 0, 2.4))
    # Shake bursts during the power reveal.
    for i, frac in enumerate((0.66, 0.685, 0.71, 0.735, 0.76)):
        dx = 0.35 if i % 2 == 0 else -0.35
        dz = 0.22 if i % 2 == 0 else -0.18
        camera_key(camera, frame_at(frac), (2.5 + dx, -11.5, 4.0 + dz),
                   (1.2, 0.6, 2.6))
    camera_key(camera, frame_at(0.86), (0.4, -12.5, 4.6), (0.4, -1.2, 3.2))
    camera_key(camera, frame_at(1.00), (0.4, -11.0, 4.2), (0.4, -1.4, 3.0))


# --------------------------------------------------------------------------
# Render setup + main
# --------------------------------------------------------------------------
def setup_render():
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.samples = ARGS.samples
    scene.cycles.device = "CPU"
    scene.cycles.use_denoising = True
    scene.render.resolution_x = ARGS.width
    scene.render.resolution_y = ARGS.height
    scene.render.resolution_percentage = 100
    scene.render.fps = ARGS.fps
    scene.frame_start = 1
    scene.frame_end = TOTAL
    scene.render.image_settings.file_format = "PNG"
    out_dir = os.path.abspath(ARGS.output)
    os.makedirs(out_dir, exist_ok=True)
    scene.render.filepath = os.path.join(out_dir, "frame_")
    scene.render.use_file_extension = True
    try:
        scene.view_settings.view_transform = "AgX"
    except Exception:
        scene.view_settings.view_transform = "Filmic"
    return out_dir


def main():
    # Scene was already cleared at import, before materials were created.
    # Do not clear again here or the palette materials would be purged.
    build_academy()
    build_courtyard()
    hero = make_character(
        "hero", (0.4, -0.6, 0), skin=(0.98, 0.80, 0.62),
        hair=(0.05, 0.05, 0.08), shirt=(0.12, 0.14, 0.30),
        pants=(0.08, 0.08, 0.12))
    rival = make_character(
        "rival", (-6.5, 1.2, 0), skin=(0.98, 0.82, 0.66),
        hair=(0.94, 0.94, 0.98), shirt=(0.75, 0.12, 0.16),
        pants=(0.15, 0.15, 0.35))
    student_specs = (
        ("student_a", (-4.6, 3.4, 0), (0.45, 0.25, 0.12),
         (0.20, 0.55, 0.85), (0.25, 0.25, 0.30)),
        ("student_b", (5.6, 1.6, 0), (0.85, 0.45, 0.10),
         (0.20, 0.75, 0.40), (0.30, 0.20, 0.45)),
        ("student_c", (-5.4, -2.6, 0), (0.10, 0.10, 0.12),
         (0.90, 0.65, 0.15), (0.20, 0.35, 0.60)),
        ("student_d", (5.9, -3.0, 0), (0.55, 0.30, 0.75),
         (0.85, 0.35, 0.55), (0.15, 0.15, 0.20)),
    )
    students = [
        make_character(name, pos, skin=(0.97, 0.79, 0.60), hair=hair,
                       shirt=shirt, pants=pants, scale=0.92)
        for name, pos, hair, shirt, pants in student_specs
    ]
    crystal = build_crystal()
    camera = build_lights_and_camera()
    animate(hero, rival, students, crystal, camera)
    out_dir = setup_render()

    blend_path = os.path.join(out_dir, "scene.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend_path)
    print(f"Rendering {TOTAL} frames at {ARGS.width}x{ARGS.height} "
          f"({ARGS.fps} fps, {ARGS.samples} samples) -> {out_dir}")
    bpy.ops.render.render(animation=True)
    print("Render complete.")


if __name__ == "__main__":
    main()
