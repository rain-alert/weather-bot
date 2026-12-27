# מרחק -> שקיפות, הילה סביב האורות, ואז WebP: תמונה רחבה למחשב וחיתוך לטלפון
import sys, os, numpy as np, cv2
from PIL import Image
name, src, out = sys.argv[1:4]; GLOW = {'night': .75, 'gold': .22, 'dawn': .16, 'grey': .3, 'day': 0}[name]
im = np.asarray(Image.open(src).convert('RGBA')).astype(np.float32) / 255; z = cv2.imread(src.replace('.png', '_z.png'), cv2.IMREAD_UNCHANGED).astype(np.float32) / 65535
c, a = im[..., :3], im[..., 3:] * np.exp(-np.clip(z[..., 2:3] * 20000 - 1150, 0, None) / 3600); w = im.shape[1]
if GLOW:
    lum = c.max(-1, keepdims=True); hot = c * np.clip((lum - .62) / .38, 0, 1) * a; g = 0
    for s, q in ((w / 900, .55), (w / 260, .5), (w / 80, .45)): g = g + cv2.GaussianBlur(hot, (0, 0), s) * q
    g = g * GLOW; ga = np.clip(g.max(-1, keepdims=True), 0, 1); al = a + ga * (1 - a); c = (np.clip(c + g, 0, 1) * a + np.where(ga > 0, g / np.maximum(ga, 1e-4), 0) * ga * (1 - a)) / np.maximum(al, 1e-4); a = al
a = np.where(a < .012, 0, a); r = Image.fromarray((np.concatenate([np.clip(c, 0, 1), a], -1) * 255).round().astype(np.uint8))
os.makedirs(out, exist_ok=True); r.save(f'{out}/{name}.webp', 'WEBP', quality=80, alpha_quality=85, method=6)
W, H = r.size; m = r.crop((round(W * .30), 0, W, H)); m = m.resize((round(m.size[0] * .8), round(H * .8)), Image.LANCZOS) if W > 2000 else m
m.save(f'{out}/{name}-m.webp', 'WEBP', quality=76, alpha_quality=80, method=6)
print(name, r.size, os.path.getsize(f'{out}/{name}.webp') // 1024, 'KB; phone', m.size, os.path.getsize(f'{out}/{name}-m.webp') // 1024, 'KB')
