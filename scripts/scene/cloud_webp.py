# פלט של cloud (בהירות ושקיפות, 2 בתים לפיקסל) -> WebP: python cloud_webp.py c1.raw 1100 480 ../../docs/scene/c1.webp 78
import sys, numpy as np
from PIL import Image
f, W, H, out, q = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4], int(sys.argv[5])
a = np.fromfile(f, np.uint8).reshape(H, W, 2); im = np.dstack([a[..., 0]] * 3 + [a[..., 1]]); im[a[..., 1] == 0] = 0
Image.fromarray(im, 'RGBA').save(out, 'WEBP', quality=q, alpha_quality=80, method=6)
