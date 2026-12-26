# ציור תלת-ממדי של גבעת שמואל לעמוד הראשי. מבט צפונה: הים ותל אביב משמאל (מערב), הגבעה והמגדלים מימין
import bpy, math, random, sys, time
import numpy as np
from mathutils import Vector, noise, Matrix

args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
VAR = args[0]; WIDTH = int(args[1]); SPP = int(args[2]); OUT = args[3]
ASPECT = 2880 / 640
VT = args[4] if len(args) > 4 else 'Khronos PBR Neutral'; EXP = float(args[5]) if len(args) > 5 else 0
random.seed(11); rnd = random.random
def ur(a, b): return a + (b - a) * rnd()

bpy.ops.wm.read_factory_settings(use_empty=True)
S = bpy.context.scene

# ------------------------------------------------------------------ חומרים
def srgb(h):
    h = h.lstrip('#'); c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return [(x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4) for x in c] + [1]
MATS = {}
def mat(name, color, rough=.7, spec=.3, metal=0, emit=None, power=0, alpha=1, vary=0):
    m = bpy.data.materials.new(name); m.use_nodes = True
    p = m.node_tree.nodes['Principled BSDF']; p.inputs['Base Color'].default_value = srgb(color)
    p.inputs['Roughness'].default_value = rough; p.inputs['Metallic'].default_value = metal; p.inputs['Specular IOR Level'].default_value = spec
    if emit: p.inputs['Emission Color'].default_value = srgb(emit); p.inputs['Emission Strength'].default_value = power
    if alpha < 1: p.inputs['Alpha'].default_value = alpha
    if vary:                                                                   # שונות קטנה בין עצים
        nt = m.node_tree; oi = nt.nodes.new('ShaderNodeObjectInfo'); hs = nt.nodes.new('ShaderNodeHueSaturation'); mr = nt.nodes.new('ShaderNodeMapRange'); mr2 = nt.nodes.new('ShaderNodeMapRange')
        mr.inputs['To Min'].default_value = 1 - vary; mr.inputs['To Max'].default_value = 1 + vary; mr2.inputs['To Min'].default_value = .5 - vary * .07; mr2.inputs['To Max'].default_value = .5 + vary * .05
        nt.links.new(oi.outputs['Random'], mr.inputs['Value']); nt.links.new(oi.outputs['Random'], mr2.inputs['Value'])
        nt.links.new(mr.outputs[0], hs.inputs['Value']); nt.links.new(mr2.outputs[0], hs.inputs['Hue']); hs.inputs['Color'].default_value = srgb(color); nt.links.new(hs.outputs[0], p.inputs['Base Color'])
    MATS[name] = m
    return m
night = VAR == 'night'
glow = {'night': 1, 'gold': .2, 'dawn': .14, 'grey': .34}.get(VAR, 0)
W = lambda p: p * glow
mat('white', '#f3eee4'); mat('cream', '#ead9bd'); mat('sand', '#dcc39c'); mat('grey', '#cfd3d6'); mat('clay', '#c58a66'); mat('blueg', '#8ea6ba')
mat('slab', '#fbf8f2', .6); mat('dark', '#4c5a68', .5)
mat('glass', '#27465f', .08, .8); mat('rail', '#a9cbe0', .1, .6, alpha=.42)
mat('l1', '#27465f', .1, .7, emit='#ffb54f', power=W(2.6)); mat('l2', '#27465f', .1, .7, emit='#ffd894', power=W(1.7)); mat('l3', '#27465f', .1, .7, emit='#ff8f3d', power=W(1.9))
mat('panel', '#1d3350', .15, .7); mat('tank', '#f7f7f5', .3); mat('roof', '#c4603c', .75); mat('roof2', '#a94f33', .75)
mat('road', '#7d8288' if VAR != 'grey' else '#565d66', .8 if VAR != 'grey' else .16); mat('path', '#e6d3ac', .9); mat('line', '#ffffff', .7); mat('trunk', '#7a5a3f', .9); mat('trunkp', '#9a7a58', .9)
mat('pine', '#4a7544', .9, .1, vary=.3); mat('ficus', '#628a45', .9, .1, vary=.34); mat('cyp', '#33573a', .9, .1, vary=.2); mat('leafp', '#6d8f4e', .6, .2, vary=.2); mat('shrub', '#7f9a4c', .9, .1, vary=.3)
mat('far', '#aebfce', .8); mat('farglass', '#8fa9bf', .3); mat('lamp', '#dddddd', .4); mat('bulb', '#fff2d0', .4, emit='#ffd58c', power=60 * glow)
mat('car1', '#d94b3d', .25, .6); mat('car2', '#f4f4f4', .25, .6); mat('car3', '#2d5f94', .25, .6)

# ------------------------------------------------------------------ גאומטריה
class Mesh:
    def __init__(s): s.v = []; s.f = []; s.m = []; s.names = []
    def mi(s, n):
        if n not in s.names: s.names.append(n)
        return s.names.index(n)
    def box(s, x0, y0, z0, x1, y1, z1, m, M=None):
        b = len(s.v); P = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
        s.v += [tuple(M @ Vector(p)) for p in P] if M else P
        s.f += [(b, b + 3, b + 2, b + 1), (b + 4, b + 5, b + 6, b + 7), (b, b + 1, b + 5, b + 4), (b + 1, b + 2, b + 6, b + 5), (b + 2, b + 3, b + 7, b + 6), (b + 3, b, b + 4, b + 7)]
        s.m += [s.mi(m)] * 6
    def quad(s, pts, m, M=None):
        b = len(s.v); s.v += [tuple(M @ Vector(p)) for p in pts] if M else pts; s.f.append(tuple(range(b, b + len(pts)))); s.m.append(s.mi(m))
    def build(s, name, smooth=False):
        me = bpy.data.meshes.new(name); me.from_pydata(s.v, [], s.f)
        for n in s.names: me.materials.append(MATS[n])
        me.polygons.foreach_set('material_index', s.m)
        if smooth: me.polygons.foreach_set('use_smooth', [True] * len(s.f))
        me.update(); return me
def add(name, me, loc=(0, 0, 0), rot=0, scale=1):
    o = bpy.data.objects.new(name, me); o.location = loc; o.rotation_euler = (0, 0, rot); o.scale = (scale,) * 3 if not isinstance(scale, tuple) else scale
    S.collection.objects.link(o); return o

def smooth(a, b, x): t = max(0, min(1, (x - a) / (b - a))); return t * t * (3 - 2 * t)
def ground(x, y):
    hill = 24 * math.exp(-(((x - 270) / 330) ** 2 + ((y - 120) / 300) ** 2)) + 7 * math.exp(-(((x - 20) / 170) ** 2 + ((y + 230) / 190) ** 2))
    base = 6 * smooth(-1100, -350, x) + 1.5 * math.sin(x * .013 + 1.3) * math.cos(y * .011) * smooth(-900, -300, x)
    near = -8 * smooth(-420, -760, y)
    return hill + base + near

# --- הקרקע
def terrain():
    xs = np.concatenate([np.linspace(-6000, -1300, 24), np.linspace(-1250, 900, 216), np.linspace(960, 3000, 14)])
    ys = np.concatenate([np.linspace(-880, 700, 170), np.linspace(760, 9000, 40)])
    v = [(x, y, ground(x, y) if y < 1500 else ground(x, 1500)) for y in ys for x in xs]
    n = len(xs); f = [(j * n + i, j * n + i + 1, (j + 1) * n + i + 1, (j + 1) * n + i) for j in range(len(ys) - 1) for i in range(n - 1)]
    me = bpy.data.meshes.new('ground'); me.from_pydata(v, [], f); me.polygons.foreach_set('use_smooth', [True] * len(f))
    m = mat('grass', '#7fae55', .95, .1); nt = m.node_tree; p = nt.nodes['Principled BSDF']
    tc = nt.nodes.new('ShaderNodeTexCoord'); n1 = nt.nodes.new('ShaderNodeTexNoise'); n1.inputs['Scale'].default_value = .012; n1.inputs['Detail'].default_value = 6
    n2 = nt.nodes.new('ShaderNodeTexNoise'); n2.inputs['Scale'].default_value = .16; n2.inputs['Detail'].default_value = 5
    r = nt.nodes.new('ShaderNodeValToRGB'); e = r.color_ramp.elements; e[0].position = .32; e[0].color = srgb('#5f8443'); e[1].position = .72; e[1].color = srgb('#b8b377'); k = e.new(.52); k.color = srgb('#86a558')
    mx = nt.nodes.new('ShaderNodeMixRGB'); mx.blend_type = 'MULTIPLY'; mx.inputs[0].default_value = .35
    nt.links.new(tc.outputs['Object'], n1.inputs['Vector']); nt.links.new(tc.outputs['Object'], n2.inputs['Vector']); nt.links.new(n1.outputs['Fac'], r.inputs[0]); nt.links.new(r.outputs[0], mx.inputs[1]); nt.links.new(n2.outputs['Fac'], mx.inputs[2]); nt.links.new(mx.outputs[0], p.inputs['Base Color'])
    me.materials.append(m); add('ground', me)
terrain()
# --- הים
sea = Mesh(); mat('sea', {'day': '#125f9f', 'grey': '#54718a', 'night': '#0f2748'}.get(VAR, '#4f6f9a'), .3, .4); sea.quad([(-9000, 1500, 7.5), (-1500, 1900, 7.5), (300, 3500, 7.5), (900, 16000, 7.5), (-9000, 16000, 7.5)], 'sea'); add('sea', sea.build('sea'))

# --- מגדל מגורים
WIN = lambda: random.choices(['l1', 'l2', 'l3', 'glass'], [.15, .11, .06, .68])[0]
def tower(cx, cy, w, d, floors, body, accent, style=0, rot=0, heaters=True):
    F = 3.3; z0 = ground(cx, cy) - 3; H = floors * F + 5; T = Matrix.Translation((cx, cy, z0)) @ Matrix.Rotation(rot, 4, 'Z'); g = Mesh(); x0, x1, y0, y1 = -w / 2, w / 2, -d / 2, d / 2
    g.box(x0, y0, 0, x1, y1, H, body, T)
    if style == 1: g.box(x0 + w * .3, y0 - .9, 0, x0 + w * .52, y0 + .2, H + 3.2, accent, T)                 # פס אנכי
    if style == 2: g.box(x1 - w * .34, y0 - 1.4, 0, x1 + 1.2, y1 - 3, H - F * 3, accent, T)                     # גוש נוסף, נמוך יותר
    if style == 3: g.box(x0 - .8, y0 - .8, 0, x0 + w * .16, y1, H + 1.6, accent, T)
    span = [(x0 + w * a, x0 + w * b) for a, b in {0: [(.04, .34), (.66, .96)], 1: [(.03, .28), (.56, .97)], 2: [(.04, .36)], 3: [(.2, .52), (.62, .96)]}[style]]
    for i in range(floors):
        z = 5 + i * F
        g.box(x0 - .22, y0 - .22, z - .18, x1 + .22, y1 + .22, z + .14, 'slab', T)
        for a, b in span:                                                                                 # מרפסות
            if i < 1: continue
            c0 = (a + b) / 2; wn = WIN(); g.box(a + .6, y0 - .06, z + .2, c0 - .35, y0 + .3, z + 2.5, wn, T); g.box(c0 + .35, y0 - .06, z + (.2 if rnd() < .5 else .9), b - .6, y0 + .3, z + 2.5, wn if rnd() < .5 else WIN(), T)
            g.box(a, y0 - 1.9, z - .2, b, y0, z + .12, 'slab', T); g.box(a, y0 - 1.95, z + .1, b, y0 - 1.85, z + 1.15, 'rail', T)
            g.box(a, y0 - 1.9, z + .1, a + .12, y0, z + 1.15, 'rail', T)
        gaps = {0: [.4, .5], 1: [.38], 2: [.44, .56], 3: [.04, .555]}[style]
        for q in gaps: g.box(x0 + w * q, y0 - (1.0 if style in (1, 3) and q < .4 else .08) , z + .75, x0 + w * q + 1.7, y0 + .2, z + 2.35, WIN(), T)
        if style == 2:
            for q in (.7, .8, .9): g.box(x0 + w * q, y0 - 1.5, z + .75, x0 + w * q + 1.7, y0 - 1.3, z + 2.35, WIN(), T) if i < floors - 3 else None
        n = max(2, int(d / 5))
        for k in range(n):                                                                                # חלונות בצדדים
            y = y0 + 1.6 + k * (d - 2) / n
            for x, s in ((x0, -1), (x1, 1)):
                if style == 3 and s < 0: x = x0 - .8
                if style == 2 and s > 0 and i < floors - 3: x = x1 + 1.2
                g.box(min(x, x + s * .07), y, z + .75, max(x, x + s * .07), y + 1.8, z + 2.35, WIN(), T)
    g.box(x0 - .1, y0 - .1, H, x1 + .1, y0 + .3, H + 1.1, 'slab', T); g.box(x0 - .1, y1 - .3, H, x1 + .1, y1 + .1, H + 1.1, 'slab', T); g.box(x0 - .1, y0, H, x0 + .3, y1, H + 1.1, 'slab', T); g.box(x1 - .3, y0, H, x1 + .1, y1, H + 1.1, 'slab', T)
    g.box(x0 + w * .36, y0 + d * .3, H, x0 + w * .66, y0 + d * .75, H + 4.2, body, T)
    if heaters:
        for k in range(int(w / 5)):
            a = x0 + 1.4 + k * 4.6
            if x0 + w * .3 < a < x0 + w * .64: continue
            g.quad([(a, y0 + 1.2, H + .7), (a + 2, y0 + 1.2, H + .7), (a + 2, y0 + 2.6, H + 2.2), (a, y0 + 2.6, H + 2.2)], 'panel', T); g.box(a, y0 + 2.6, H + 1.9, a + 2.1, y0 + 3.3, H + 2.7, 'tank', T)
    add('tower', g.build('tower'))

T = [  # x, y, רוחב, עומק, קומות, גוף, הדגשה, סגנון, סיבוב
 (58, 150, 25, 22, 15, 'cream', 'sand', 0, .12), (96, 66, 26, 22, 20, 'white', 'clay', 1, .06), (134, 176, 27, 24, 28, 'white', 'blueg', 3, .02), (166, 78, 25, 22, 23, 'cream', 'white', 2, -.03), (204, 196, 28, 24, 32, 'white', 'sand', 1, 0),
 (238, 84, 26, 22, 26, 'white', 'grey', 0, .05), (272, 214, 27, 24, 30, 'cream', 'clay', 3, -.02), (306, 78, 27, 22, 21, 'white', 'blueg', 2, -.06), (342, 184, 27, 24, 27, 'white', 'sand', 0, -.04), (376, 92, 26, 22, 19, 'cream', 'white', 1, -.1),
 (160, 310, 26, 22, 22, 'grey', 'blueg', 0, 0), (240, 330, 26, 22, 27, 'cream', 'sand', 2, 0), (316, 330, 26, 22, 24, 'grey', 'white', 1, 0), (16, 262, 24, 22, 12, 'white', 'sand', 2, .1), (-30, 176, 22, 20, 9, 'cream', 'clay', 1, .14), (408, 214, 26, 22, 23, 'white', 'grey', 3, -.08), (446, 112, 26, 22, 17, 'cream', 'sand', 0, -.1),
 (478, 236, 26, 22, 26, 'white', 'clay', 1, -.1), (512, 120, 26, 22, 21, 'white', 'blueg', 2, -.12), (440, 340, 26, 22, 22, 'grey', 'white', 0, 0), (560, 210, 26, 22, 18, 'cream', 'sand', 0, -.12), (474, 26, 30, 14, 7, 'white', 'grey', 0, -.1),
 (100, 320, 24, 20, 17, 'white', 'clay', 0, .05), (384, 330, 26, 22, 20, 'cream', 'blueg', 2, 0),
 (24, 74, 30, 14, 7, 'white', 'sand', 0, .1), (-24, 96, 28, 13, 6, 'cream', 'white', 0, .16), (130, -6, 30, 14, 7, 'white', 'clay', 0, .03), (200, 6, 32, 14, 8, 'cream', 'sand', 0, 0), (276, 0, 30, 14, 7, 'white', 'blueg', 0, -.04), (344, 8, 32, 14, 8, 'white', 'sand', 0, -.07), (412, 20, 30, 14, 7, 'cream', 'clay', 0, -.1)]
for t in T: tower(*t)

# --- בתים נמוכים עם גגות רעפים
def house(cx, cy, w, d, h, body, rf, rot):
    M = Matrix.Translation((cx, cy, ground(cx, cy) - .6)) @ Matrix.Rotation(rot, 4, 'Z'); g = Mesh(); a, b = w / 2, d / 2
    g.box(-a, -b, 0, a, b, h, body, M)
    o = .7; rh = d * .32; P = [(-a - o, -b - o, h), (a + o, -b - o, h), (a + o, b + o, h), (-a - o, b + o, h), (-a + b * .7, 0, h + rh), (a - b * .7, 0, h + rh)]
    for q in ((0, 1, 5, 4), (1, 2, 5), (2, 3, 4, 5), (3, 0, 4)): g.quad([P[i] for i in q], rf, M)
    for k in range(int(w / 3.6)):
        x = -a + 1.2 + k * 3.4
        for z in ([1.1, 4.2] if h > 6 else [1.1]): g.box(x, -b - .06, z, x + 1.5, -b + .1, z + 1.5, WIN(), M)
    for z in ([1.1, 4.2] if h > 6 else [1.1]): g.box(-a - .06, -.8, z, -a + .1, .8, z + 1.5, WIN(), M)
    g.quad([(-1.2, -b - o * .4, h + .55), (.8, -b - o * .4, h + .55), (.8, -b + 1.2, h + .55 + 1.2 * rh / b), (-1.2, -b + 1.2, h + .55 + 1.2 * rh / b)], 'panel', M)
    add('house', g.build('house'))
HOUSES = []
for _ in range(400):
    x, y = ur(-170, 470), ur(-190, 30)
    if x < 40 and y > -40 or any((x - a) ** 2 + (y - b) ** 2 < 19 ** 2 for a, b in HOUSES) or any(abs(x - t[0]) < 25 and abs(y - t[1]) < 21 for t in T): continue
    HOUSES.append((x, y)); two = rnd() < .6
    house(x, y, ur(12, 17), ur(9, 12), 6.6 if two else 3.8, random.choice(['white', 'cream', 'white', 'sand']), random.choice(['roof', 'roof', 'roof2']), ur(-.35, .35))
    if len(HOUSES) >= 60: break

def town():
    g = Mesh(); r2 = random.Random(9); r3 = random.Random(4)
    for _ in range(1500):
        y = 420 + 2100 * r2.random() ** 1.25; x = r2.uniform(-1700 - y * .25, -60 + (y - 420) * .55); k = noise.noise(Vector((x * .003, y * .003, 3)))
        if k < -.18 or (y < 640 and x > -260): continue
        w, d, h = r2.uniform(12, 26), r2.uniform(10, 18), (r2.choice([9, 12, 12, 15, 15, 18, 24, 30]) if y < 1300 else r2.choice([9, 9, 12, 12, 15])) + (r2.random() < .04) * 24; z = ground(x, min(y, 1500)); M = Matrix.Translation((x, y, z - 2)) @ Matrix.Rotation(r2.uniform(-.25, .25), 4, 'Z')
        g.box(-w / 2, -d / 2, 0, w / 2, d / 2, h + 2, r2.choice(['white', 'white', 'cream', 'grey', 'sand']), M)
        for q in range(int(h / 3.2)):
            z1 = 3 + q * 3.2
            if glow:
                for c in range(int(w / 4.5)):
                    if r3.random() < .34: g.box(-w / 2 + 1 + c * 4.5, -d / 2 - .1, z1, -w / 2 + 3 + c * 4.5, -d / 2, z1 + 1.6, r3.choice(['l1', 'l2', 'l3']), M)
            g.box(-w / 2 + 1, -d / 2 - .06, z1, w / 2 - 1, -d / 2, z1 + 1.4, 'dark', M)
    add('town', g.build('town'))
town()
# --- תל אביב ורמת גן, רחוק
def far():
    g = Mesh(); r2 = random.Random(5)
    for _ in range(150):
        x, y = r2.uniform(-2300, -120), r2.uniform(2500, 3300); h = r2.uniform(12, 40) * (2.2 if r2.random() < .2 else 1); w = r2.uniform(26, 60); g.box(x, y, 0, x + w, y + w, h, 'far')
    y = 2700
    def lit(x, w, h):
        if not glow: return                                                                                 # חלונות מוארים במגדלים הרחוקים
        for k in range(int(h / 9)):
            for c in range(int(w / 7)):
                if r2.random() < .4: g.box(x + 2 + c * 7, y - .6, 8 + k * 9, x + 5.5 + c * 7, y, 11 + k * 9, r2.choice(['l1', 'l2']))
    M = Matrix.Translation((-1230, y + 25, 0)); n = 28                                                     # עזריאלי העגול
    pts = [(27 * math.cos(2 * math.pi * i / n), 27 * math.sin(2 * math.pi * i / n)) for i in range(n)]
    for i in range(n): p, q = pts[i], pts[(i + 1) % n]; g.quad([(*p, 0), (*q, 0), (*q, 187), (*p, 187)], 'far', M)
    g.quad([(*p, 187) for p in pts], 'far', M); lit(-1250, 40, 180)
    g.quad([(-1170, y, 0), (-1118, y, 0), (-1118, y, 169), (-1170, y, 169)], 'far'); g.quad([(-1118, y, 0), (-1090, y + 45, 0), (-1090, y + 45, 169), (-1118, y, 169)], 'farglass'); lit(-1168, 48, 160)          # המשולש
    g.box(-1060, y, 0, -1018, y + 40, 154, 'far'); lit(-1060, 42, 148)                                          # המרובע
    g.box(-1000, y + 60, 0, -950, y + 110, 238, 'farglass'); lit(-998, 46, 225)                                 # עזריאלי שרונה
    for x, w, h in ((-1420, 40, 130), (-1360, 34, 158), (-1500, 44, 105), (-880, 36, 142), (-820, 44, 176), (-1610, 38, 92), (-430, 34, 118), (-370, 30, 96), (-520, 40, 150)): g.box(x, y, 0, x + w, y + 34, h, 'far'); lit(x, w, h - 8)
    for r, z0, z1 in ((22, 0, 200), (17, 200, 222), (3, 222, 262)):                                            # מגדל משה אביב
        P = [(r * math.cos(2 * math.pi * i / 16), r * math.sin(2 * math.pi * i / 16)) for i in range(16)]; M2 = Matrix.Translation((-660, y + 20, 0))
        for i in range(16): p, q = P[i], P[(i + 1) % 16]; g.quad([(*p, z0), (*q, z0), (*q, z1), (*p, z1)], 'far', M2)
        g.quad([(*p, z1) for p in P], 'far', M2)
    lit(-678, 36, 190); add('far', g.build('far'), (330, 0, 0))
far()

# ------------------------------------------------------------------ עצים
import bmesh
def blob(parts, name, m, sub=2, amp=.22, fr=.9, trunk=None):
    bm = bmesh.new()
    for x, y, z, rx, ry, rz in parts:
        n0 = len(bm.verts); r = bmesh.ops.create_icosphere(bm, subdivisions=sub, radius=1)
        for v in r['verts']:
            p = v.co.copy(); k = 1 + amp * noise.fractal(p * fr * 1.7 + Vector((x * 3.1, y * 2.7, z * 1.3)), 1, 2, 3); v.co = Vector((x + p.x * rx * k, y + p.y * ry * k, z + p.z * rz * k))
    for f in bm.faces: f.smooth = True
    me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free(); me.materials.append(MATS[m])
    if trunk:
        r, h, mt = trunk; g = Mesh(); n = 7
        for i in range(n): a, b = 2 * math.pi * i / n, 2 * math.pi * (i + 1) / n; g.quad([(r * math.cos(a), r * math.sin(a), -2), (r * math.cos(b), r * math.sin(b), -2), (r * .6 * math.cos(b), r * .6 * math.sin(b), h), (r * .6 * math.cos(a), r * .6 * math.sin(a), h)], mt)
        t = g.build('t'); bm = bmesh.new(); bm.from_mesh(me); k = len(bm.faces); bm.from_mesh(t); bm.faces.ensure_lookup_table()
        for f in bm.faces[k:]: f.material_index = 1
        bm.to_mesh(me); bm.free(); me.materials.append(MATS[mt])
    return me
PINES = [blob([(ur(-3, 3), ur(-3, 3), ur(8.5, 11), ur(3, 4.6), ur(3, 4.6), ur(1.6, 2.4)) for _ in range(6)] + [(0, 0, 10.8, 4.2, 4.2, 2.3)], f'pine{i}', 'pine', 3, .5, 1.3, (.42, 9.5, 'trunk')) for i in range(4)]
FICUS = [blob([(ur(-2.2, 2.2), ur(-2.2, 2.2), ur(4, 7), ur(2.2, 3.3), ur(2.2, 3.3), ur(2, 3)) for _ in range(6)], f'ficus{i}', 'ficus', 3, .5, 1.3, (.35, 4.5, 'trunk')) for i in range(4)]
CYP = [blob([(0, 0, 6.8, 1.25, 1.25, 7)], f'cyp{i}', 'cyp', 4, .32, 2.4, (.2, 1, 'trunk')) for i in range(3)]
SHRUB = [blob([(ur(-1, 1), ur(-1, 1), .7, ur(.8, 1.4), ur(.8, 1.4), ur(.7, 1.1)) for _ in range(3)], f'shrub{i}', 'shrub', 2, .4, 1.4) for i in range(3)]
def palm(h):
    g = Mesh(); n = 8; px = 0
    for k in range(7):
        z0, z1 = h * k / 7, h * (k + 1) / 7; x0, x1 = .5 * math.sin(k * .35), .5 * math.sin((k + 1) * .35); r = .36 - .014 * k
        for i in range(n): a, b = 2 * math.pi * i / n, 2 * math.pi * (i + 1) / n; g.quad([(x0 + r * math.cos(a), r * math.sin(a), z0 - 1), (x0 + r * math.cos(b), r * math.sin(b), z0 - 1), (x1 + r * math.cos(b), r * math.sin(b), z1), (x1 + r * math.cos(a), r * math.sin(a), z1)], 'trunkp')
        px = x1
    for i in range(26):
        a = 2 * math.pi * i / 13 + ur(-.1, .1); up = .95 if i < 13 else .35; L = ur(4, 4.8); prev = None
        for k in range(7):
            t = k / 6; r = L * t * (1 - .12 * t); z = h + 1.6 * up * math.sin(t * 2.0) * 1.25 - 2.9 * t * t * (1.15 - up * .55); w = .62 * math.sin(math.pi * (t * .86 + .12)); c = Vector((px + r * math.cos(a), r * math.sin(a), z)); s = Vector((-math.sin(a), math.cos(a), 0)) * w
            cur = (c - s - Vector((0, 0, w * .55)), c, c + s - Vector((0, 0, w * .55)))
            if prev: g.quad([tuple(prev[0]), tuple(cur[0]), tuple(cur[1]), tuple(prev[1])], 'leafp'); g.quad([tuple(prev[1]), tuple(cur[1]), tuple(cur[2]), tuple(prev[2])], 'leafp')
            prev = cur
    return g.build('palm', True)
PALM = [palm(h) for h in (9.5, 11, 12.5)]
taken = [(t[0], t[1], 17) for t in T] + [(x, y, 10) for x, y in HOUSES]
def road_x(y): return 40 + 120 * math.sin((y + 760) / 330) - 60 * smooth(-500, -100, y)
def free(x, y, r=3): return all((x - a) ** 2 + (y - b) ** 2 > (q + r) ** 2 for a, b, q in taken) and abs(x - road_x(y)) > 7
def plant(kind, x, y, s): add('tree', random.choice(kind), (x, y, ground(x, y) - .3), ur(0, 6.28), s)
for _ in range(1100):                                                                                  # בין הבתים ועל הגבעה
    x, y = ur(-330, 520), ur(-240, 300)
    if free(x, y): plant(random.choices([PINES, FICUS, CYP, SHRUB], [3, 5, 2, 2])[0], x, y, ur(.6, 1.05)); taken.append((x, y, 2.4))
for _ in range(1500):                                                                                  # המישור ממערב
    x, y = ur(-1150, -100), ur(-190, 1000)
    if noise.noise(Vector((x * .006, y * .006, 1))) > -.02 and free(x, y): plant(random.choices([PINES, FICUS, CYP], [3, 6, 1])[0], x, y, ur(.7, 1.25))
for x, y, k, s in ((-262, -560, PINES, 1.2), (-215, -600, CYP, 1.15), (-206, -590, CYP, .95), (-128, -575, PALM, 1), (-112, -560, PALM, .86), (-60, -610, FICUS, 1.05), (128, -560, PINES, 1.25), (150, -585, SHRUB, 1.4), (196, -590, CYP, 1.2), (205, -583, CYP, 1), (246, -570, PINES, 1.1), (268, -610, FICUS, .9), (300, -560, PALM, 1.05), (-330, -540, FICUS, 1.2), (-160, -600, SHRUB, 1.5), (60, -600, SHRUB, 1.4), (88, -470, PALM, 1), (-20, -480, PINES, 1.15), (-90, -420, CYP, 1.1), (175, -450, FICUS, 1.2), (232, -430, PINES, 1.2), (-190, -440, PINES, 1.1), (-300, -400, FICUS, 1.2), (322, -470, PINES, 1.25)):
    plant(k, x, y, s)
for _ in range(420):
    x, y = ur(-420, 420), ur(-640, -200)
    if noise.noise(Vector((x * .012, y * .012, 7))) > .02 and free(x, y): plant(random.choices([SHRUB, FICUS, PINES], [6, 1.6, 1.4])[0], x, y, ur(.6, 1.1)); taken.append((x, y, 4))

mat('red', '#d8322f', .6); mat('wht', '#f6f1e2', .6)
fl = Mesh()
for _ in range(5200):
    x, y = ur(-330, 330), ur(-610, -260)
    if noise.noise(Vector((x * .02, y * .02, 20))) < .16 or abs(x - road_x(y)) < 9: continue
    z = ground(x, y); q = ur(.2, .42); fl.box(x - q, y - q, z + .1, x + q, y + q, z + .45, 'red' if rnd() < .8 else 'wht')
add('flowers', fl.build('flowers'))
# --- דרך, פנסים ומכוניות
def ribbon(fx, y0, y1, w, m, dz=.18, n=90):
    g = Mesh()
    for i in range(n):
        a, b = y0 + (y1 - y0) * i / n, y0 + (y1 - y0) * (i + 1) / n; xa, xb = fx(a), fx(b)
        g.quad([(xa - w / 2, a, ground(xa, a) + dz), (xa + w / 2, a, ground(xa, a) + dz), (xb + w / 2, b, ground(xb, b) + dz), (xb - w / 2, b, ground(xb, b) + dz)], m)
    add('ribbon', g.build('ribbon'))
ribbon(road_x, -800, 40, 8.5, 'road'); ribbon(lambda y: road_x(y) - 4.6, -800, 40, .5, 'line', .24); ribbon(lambda y: road_x(y) + 4.6, -800, 40, .5, 'line', .24); ribbon(lambda y: road_x(y) + 7.2, -800, 40, 2.6, 'path', .2)
LAMPS = []
for y in range(-700, 40, 46):
    for s in (-1, 1):
        x = road_x(y) + s * 6.2; z = ground(x, y); g = Mesh(); g.box(x - .12, y - .12, z, x + .12, y + .12, z + 8, 'lamp'); g.box(min(x, x - s * 1.8), y - .15, z + 7.9, max(x, x - s * 1.8), y + .15, z + 8.1, 'lamp'); g.box(x - s * 1.8 - .45, y - .28, z + 7.7, x - s * 1.8 + .45, y + .28, z + 7.95, 'bulb'); add('lamp', g.build('lamp')); LAMPS.append((x - s * 1.8, y, z + 7.4))
def car(y, side, m):
    x = road_x(y) + side * 2.1; dx = (road_x(y + 1) - road_x(y - 1)) / 2; M = Matrix.Translation((x, y, ground(x, y) + .25)) @ Matrix.Rotation(-math.atan(dx), 4, 'Z'); g = Mesh(); g.box(-.95, -2.2, .25, .95, 2.2, .95, m, M); g.box(-.8, -1.1, .95, .8, 1.3, 1.55, 'glass', M); g.box(-.78, -1.0, 1.5, .78, 1.2, 1.62, m, M)
    if glow: g.box(-.8, 2.2, .5, -.4, 2.26, .75, 'bulb', M); g.box(.4, 2.2, .5, .8, 2.26, .75, 'bulb', M); g.box(-.8, -2.26, .5, -.4, -2.2, .75, 'bulb' if side < 0 else 'l3', M); g.box(.4, -2.26, .5, .8, -2.2, .75, 'bulb' if side < 0 else 'l3', M)
    add('car', g.build('car'))
for y, s, m in ((-610, 1, 'car1'), (-520, -1, 'car2'), (-380, 1, 'car3'), (-250, -1, 'car1'), (-160, 1, 'car2')): car(y, s, m)

# ------------------------------------------------------------------ אור
wd = bpy.data.worlds.new('w'); S.world = wd; wd.use_nodes = True; nt = wd.node_tree; bg = nt.nodes['Background']
LIGHT = {  # השמש: גובה, כיוון (0 = מאחורי המצלמה, חיובי = משמאל), צבע, עוצמה. השמיים: למעלה, באופק, עוצמה
 'day': (38, 60, '#ffe9c2', 5.4, '#4a90e6', '#d6eafc', 1.0), 'gold': (8, 80, '#ff9f4a', 7.5, '#6f86c4', '#ffc79a', .95), 'dawn': (9, -78, '#ffa964', 6.6, '#7089c6', '#ffd3b4', .95),
 'grey': (60, 40, '#e8eef5', .3, '#a3b1bf', '#c6d0d9', .88), 'night': (48, 60, '#86a8ff', .62, '#132a5c', '#2c4c86', .5)}[VAR]
el, az, sc, sp, top, hor, ws = LIGHT
tc = nt.nodes.new('ShaderNodeTexCoord'); sx = nt.nodes.new('ShaderNodeSeparateXYZ'); rp = nt.nodes.new('ShaderNodeValToRGB'); rp.color_ramp.elements[0].color = srgb(hor); rp.color_ramp.elements[1].color = srgb(top); rp.color_ramp.elements[1].position = .6
nt.links.new(tc.outputs['Generated'], sx.inputs[0]); nt.links.new(sx.outputs['Z'], rp.inputs[0]); nt.links.new(rp.outputs[0], bg.inputs['Color']); bg.inputs['Strength'].default_value = ws
sun = bpy.data.lights.new('sun', 'SUN'); sun.energy = sp; sun.color = srgb(sc)[:3]; sun.angle = math.radians(1.2 if VAR != 'grey' else 25)
so = add('sun', sun); a, e = math.radians(az), math.radians(el); frm = Vector((-math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e))); so.rotation_euler = (-frm).to_track_quat('-Z', 'Y').to_euler()
if glow:
    for x, y, z in LAMPS:
        l = bpy.data.lights.new('p', 'POINT'); l.energy = 2400 * glow; l.color = srgb('#ffcf8a')[:3]; l.shadow_soft_size = .5; add('p', l, (x, y, z))
    if night:
        for t in T[:10] + T[13:15]: l = bpy.data.lights.new('q', 'POINT'); l.energy = 1500; l.color = srgb('#ffc277')[:3]; l.shadow_soft_size = 3; add('q', l, (t[0], t[1] - t[3] / 2 - 9, ground(t[0], t[1]) + 7))

# ------------------------------------------------------------------ מצלמה ורינדור
cam = bpy.data.cameras.new('c'); co = add('cam', cam, (20, -900, 62)); S.camera = co
d = Vector((20, 0, 63)) - co.location; co.rotation_euler = d.to_track_quat('-Z', 'Y').to_euler()
cam.sensor_width = 36; cam.angle = math.radians(46.5); cam.clip_end = 20000; cam.clip_start = 1
S.render.engine = 'CYCLES'; c = S.cycles; c.device = 'CPU'; c.samples = SPP; c.use_denoising = True; c.denoiser = 'OPENIMAGEDENOISE'; c.max_bounces = 5; c.diffuse_bounces = 2; c.glossy_bounces = 2; c.transparent_max_bounces = 6; c.sample_clamp_indirect = 4; c.use_adaptive_sampling = True; c.adaptive_threshold = .02
S.render.film_transparent = True; S.render.resolution_x = WIDTH; S.render.resolution_y = round(WIDTH / ASPECT); S.render.resolution_percentage = 100; S.render.threads_mode = 'FIXED'; S.render.threads = 4
S.view_settings.view_transform = VT; S.view_settings.look = 'None' if VT != 'AgX' else 'AgX - Medium High Contrast'; S.view_settings.exposure = {'day': 0, 'gold': .1, 'dawn': .1, 'grey': 0, 'night': .55}[VAR] + EXP
vl = S.view_layers[0]; vl.use_pass_z = True
S.render.image_settings.file_format = 'PNG'; S.render.image_settings.color_mode = 'RGBA'; S.render.image_settings.color_depth = '8'; S.render.filepath = OUT
t0 = time.time(); bpy.ops.render.render(write_still=True); print('RENDER', VAR, round(time.time() - t0, 1), 's', len(bpy.data.objects), 'objects')

hz = bpy.data.materials.new('hz'); hz.use_nodes = True; nt = hz.node_tree; nt.nodes.clear()
cd = nt.nodes.new('ShaderNodeCameraData'); ma = nt.nodes.new('ShaderNodeMath'); ma.operation = 'DIVIDE'; ma.inputs[1].default_value = 20000; ge = nt.nodes.new('ShaderNodeNewGeometry'); sz = nt.nodes.new('ShaderNodeSeparateXYZ'); lt = nt.nodes.new('ShaderNodeMath'); lt.operation = 'COMPARE'; lt.inputs[1].default_value = 7.5; lt.inputs[2].default_value = .02; mm = nt.nodes.new('ShaderNodeMapRange'); mm.inputs['To Min'].default_value = 1; mm.inputs['To Max'].default_value = .3; mu = nt.nodes.new('ShaderNodeMath'); mu.operation = 'MULTIPLY'; nt.links.new(ge.outputs['Position'], sz.inputs[0]); nt.links.new(sz.outputs['Z'], lt.inputs[0]); nt.links.new(lt.outputs[0], mm.inputs['Value']); nt.links.new(ma.outputs[0], mu.inputs[0]); nt.links.new(mm.outputs[0], mu.inputs[1]); em = nt.nodes.new('ShaderNodeEmission'); ou = nt.nodes.new('ShaderNodeOutputMaterial')
nt.links.new(cd.outputs['View Distance'], ma.inputs[0]); nt.links.new(mu.outputs[0], em.inputs['Color']); nt.links.new(em.outputs[0], ou.inputs['Surface'])
vl.material_override = hz; c.samples = 8; c.use_denoising = False; S.view_settings.view_transform = 'Raw'; S.view_settings.look = 'None'; S.view_settings.exposure = 0
S.render.image_settings.color_depth = '16'; S.render.filepath = OUT.replace('.png', '_z.png'); bpy.ops.render.render(write_still=True)
