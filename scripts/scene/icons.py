# סמלי מזג האוויר בתלת-ממד, באותו אור של העיר
import bpy, math, sys
from mathutils import Vector
OUT, PX, SPP = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); ONLY = sys.argv[4:]
def srgb(h): h = h.lstrip('#'); c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]; return [(x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4) for x in c] + [1]
def scene():
    bpy.ops.wm.read_factory_settings(use_empty=True); S = bpy.context.scene
    w = bpy.data.worlds.new('w'); S.world = w; w.use_nodes = True; b = w.node_tree.nodes['Background']; b.inputs[0].default_value = srgb('#d3e4f7'); b.inputs[1].default_value = .8
    def area(loc, e, size, col):
        l = bpy.data.lights.new('a', 'AREA'); l.energy = e; l.size = size; l.color = srgb(col)[:3]; o = bpy.data.objects.new('a', l); o.location = loc; o.rotation_euler = (-Vector(loc)).to_track_quat('-Z', 'Y').to_euler(); S.collection.objects.link(o)
    area((-5, -5, 8), 1000, 3, '#fff3dc'); area((6, -7, 1.5), 170, 6, '#d5e6ff'); area((2, 5, 5), 260, 4, '#ffffff')
    c = bpy.data.cameras.new('c'); c.type = 'ORTHO'; c.ortho_scale = 4.5; o = bpy.data.objects.new('c', c); o.location = (0, -12, 1.6); o.rotation_euler = (Vector((0, 0, 0)) - o.location).to_track_quat('-Z', 'Y').to_euler(); S.collection.objects.link(o); S.camera = o
    S.render.engine = 'CYCLES'; k = S.cycles; k.samples = SPP; k.use_denoising = True; k.max_bounces = 6; S.render.film_transparent = True; S.render.resolution_x = S.render.resolution_y = PX; S.view_settings.view_transform = 'Khronos PBR Neutral'; S.render.image_settings.color_mode = 'RGBA'
    return S
def mat(col, rough=.38, emit=0, sss=0, spec=.5):
    m = bpy.data.materials.new('m'); m.use_nodes = True; p = m.node_tree.nodes['Principled BSDF']; p.inputs['Base Color'].default_value = srgb(col); p.inputs['Roughness'].default_value = rough; p.inputs['Specular IOR Level'].default_value = spec
    if emit: p.inputs['Emission Color'].default_value = srgb(col); p.inputs['Emission Strength'].default_value = emit
    if sss: p.inputs['Subsurface Weight'].default_value = sss; p.inputs['Subsurface Radius'].default_value = (.5, .6, .8)
    return m
def link(o, m=None): bpy.context.scene.collection.objects.link(o); (o.data.materials.append(m) if m else None); return o
def meta(balls, m, loc=(0, 0, 0), s=1):
    mb = bpy.data.metaballs.new('mb'); mb.resolution = .07; mb.render_resolution = .05; mb.threshold = .62
    for x, y, z, r in balls: e = mb.elements.new(); e.co = (x, y, z); e.stiffness = 10; e.radius = r * 1.3
    o = link(bpy.data.objects.new('mb', mb), m); o.location = loc; o.scale = (s,) * 3; return o
def cloud(col='#ffffff', loc=(0, 0, 0), s=1):
    B = [(-1.26, 0, -.3, .5), (-.62, .05, .06, .66), (.32, .05, .3, .9), (1.2, 0, -.14, .64), (-.7, 0, -.4, .42), (-.1, 0, -.42, .42), (.6, 0, -.4, .44), (-.2, -.52, -.14, .52), (.66, -.52, -.06, .5), (-.86, -.36, -.36, .4), (1.24, -.3, -.4, .4)]
    return meta(B, mat(col, .62, sss=.12, spec=.25), loc, s)
def sphere(r, loc, m, sc=(1, 1, 1)):
    import bmesh
    me = bpy.data.meshes.new('s'); bm = bmesh.new(); bmesh.ops.create_uvsphere(bm, u_segments=48, v_segments=28, radius=r)
    for f in bm.faces: f.smooth = True
    bm.to_mesh(me); bm.free(); o = link(bpy.data.objects.new('s', me), m); o.location = loc; o.scale = sc; return o
def tube(pts, r, m, closed=False):
    c = bpy.data.curves.new('c', 'CURVE'); c.dimensions = '3D'; c.bevel_depth = r; c.bevel_resolution = 8; c.use_fill_caps = True; c.resolution_u = 24; s = c.splines.new('BEZIER'); s.bezier_points.add(len(pts) - 1)
    for b, p in zip(s.bezier_points, pts): b.co = p; b.handle_left_type = b.handle_right_type = 'AUTO'
    o = link(bpy.data.objects.new('c', c), m)
    for p in (pts[0], pts[-1]): sphere(r, p, m)
    return o
def sun(loc=(0, 0, 0), s=1, rays=True):
    m = mat('#ffbe1e', .42, .32); sphere(.98 * s, loc, m)
    if rays:
        for i in range(10):
            a = 2 * math.pi * i / 10 + .16; d = Vector((math.cos(a), 0, math.sin(a))); p, q = Vector(loc) + d * 1.36 * s, Vector(loc) + d * 1.78 * s; tube([tuple(p), tuple(q)], .13 * s, mat('#ffa914', .42, .3))
def moon(loc=(0, 0, 0), s=1):
    n = 24; c = bpy.data.curves.new('m', 'CURVE'); c.dimensions = '3D'; c.bevel_depth = .5; c.bevel_resolution = 12; c.use_fill_caps = True; sp = c.splines.new('POLY'); sp.points.add(n)
    for i, q in enumerate(sp.points): t = i / n; a = math.radians(52 + 236 * t); k = math.sin(math.pi * t); q.co = (math.cos(a) * (1.12 - .1 * k) * 1.05, 0, math.sin(a) * (1.12 - .1 * k) * 1.05, 1); q.radius = .05 + .95 * k ** .82
    sp.use_smooth = True; o = link(bpy.data.objects.new('m', c), mat('#ffe39a', .5, .22)); o.location = (loc[0] + .3 * s, loc[1], loc[2]); o.rotation_euler = (0, .3, 0); o.scale = (s * 1.18,) * 3
def drop(x, z, s=1, y=-.35, col='#2f86f0'):
    n = 36; k = 22; v, f = [], []
    for i in range(k + 1):
        t = math.pi * i / k; r = .5 * math.sin(t) * math.sin(t / 2) ** 1.5; h = -.62 * math.cos(math.pi - t) if False else .62 * math.cos(t)
        for j in range(n): a = 2 * math.pi * j / n; v.append((r * math.cos(a), r * math.sin(a), h))
    for i in range(k):
        for j in range(n): f.append((i * n + j, i * n + (j + 1) % n, (i + 1) * n + (j + 1) % n, (i + 1) * n + j))
    me = bpy.data.meshes.new('d'); me.from_pydata(v, [], f); me.polygons.foreach_set('use_smooth', [True] * len(f)); o = link(bpy.data.objects.new('d', me), mat(col, .16, .16, spec=.7)); o.location = (x, y, z); o.scale = (s,) * 3; o.rotation_euler = (0, .24, 0)
def bolt(loc, s=1):
    P = [(.12, 1), (-.62, -.12), (-.1, -.12), (-.34, -1.1), (.62, .24), (.08, .24), (.5, 1)]; c = bpy.data.curves.new('b', 'CURVE'); c.dimensions = '2D'; c.fill_mode = 'BOTH'; c.extrude = .12; c.bevel_depth = .06; c.bevel_resolution = 4; sp = c.splines.new('POLY'); sp.points.add(len(P) - 1); sp.use_cyclic_u = True
    for q, (x, y) in zip(sp.points, P): q.co = (x, y, 0, 1)
    o = link(bpy.data.objects.new('b', c), mat('#ffc21a', .35, .55)); o.location = loc; o.rotation_euler = (math.pi / 2, 0, 0); o.scale = (s,) * 3
def flake(x, z, s): 
    m = mat('#bfe0ff', .3, .12)
    for i in range(3): a = math.pi * i / 3 + .3; d = Vector((math.cos(a), 0, math.sin(a))) * .36 * s; c = Vector((x, -.4, z)); tube([tuple(c - d), tuple(c + d)], .075 * s, m)
G1, G2, G3 = '#f1f5fa', '#c3d0de', '#8c9fb4'
DRAW = {
 'sun': lambda: sun((0, 0, 0), 1.08), 'moon': lambda: moon((0, 0, 0), 1.06),
 'part': lambda: (sun((.72, .9, .72), .82), cloud('#ffffff', (-.18, -.2, -.42), 1.02)), 'partn': lambda: (moon((.82, .9, .72), .78), cloud('#eef4fb', (-.18, -.2, -.42), 1.02)),
 'cloud': lambda: (cloud(G2, (.55, 1, .52), .78), cloud('#ffffff', (-.12, -.1, -.16), 1.1)),
 'fog': lambda: (cloud(G1, (0, .2, .52), 1.02), [tube([(-1.5 + d, -.3, z), (1.5 + d, -.3, z)], .13, mat('#a9bdd2', .5)) for z, d in ((-.72, .12), (-1.16, -.16), (-1.6, .22))]),
 'wind': lambda: [tube(p, .15, mat(c, .45)) for p, c in (([(-1.9, 0, .55), (.2, 0, .55), (.95, 0, .72), (1.02, 0, 1.3), (.5, 0, 1.52), (.12, 0, 1.18)], '#b9cde2'), ([(-1.6, 0, 0), (.9, 0, 0), (1.72, 0, -.18), (1.72, 0, -.86), (1.14, 0, -1.02), (.84, 0, -.66)], '#94b0ce'), ([(-1.9, 0, -.56), (-.2, 0, -.56), (.28, 0, -.78), (.2, 0, -1.3), (-.22, 0, -1.34)], '#b9cde2'))],
 'drizzle': lambda: (cloud(G1, (0, 0, .5), 1.12), drop(-.62, -1.12, .7), drop(.62, -1.34, .7)),
 'rain': lambda: (cloud('#dde6ef', (0, 0, .56), 1.12), drop(-.92, -1.02, .74), drop(.04, -1.4, .74), drop(.98, -1.02, .74)),
 'heavy': lambda: (cloud(G3, (0, 0, .62), 1.14), [drop(x, z, .74, col='#1f6fe0') for x, z in ((-1.12, -.86), (-.4, -1.32), (.36, -.92), (1.1, -1.34), (-1.2, -1.74), (.38, -1.82))]),
 'storm': lambda: (cloud('#8295aa', (0, 0, .66), 1.14), bolt((.06, -.55, -.98), .98), drop(-1.08, -1.1, .72, col='#1f6fe0'), drop(1.16, -1.1, .72, col='#1f6fe0')),
 'snow': lambda: (cloud('#eef4fa', (0, 0, .56), 1.12), flake(-.92, -1.02, 1), flake(.05, -1.44, 1), flake(1, -1.02, 1))}
for n, f in DRAW.items():
    if ONLY and n not in ONLY: continue
    S = scene(); f(); S.render.filepath = f'{OUT}/{n}.png'; bpy.ops.render.render(write_still=True)
print('DONE')
