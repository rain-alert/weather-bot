# הציור שבראש האתר הציבורי

הדפדפן לא מריץ שום דבר מכאן. אלה המקורות שמהם נוצרו `docs/scene/*.webp`, `docs/wx/*.webp` ו-`docs/og.jpg`, למקרה שרוצים לשנות את הציור.

| קובץ | מה הוא עושה |
|---|---|
| `city.py` | בונה את העיר בתלת-ממד ב-Blender (מודול `bpy`, גרסה 5.3) ומצייר אותה באור אחד: `day`, `gold`, `dawn`, `grey`, `night`. לצד התמונה נשמר גם קובץ מרחק (`_z.png`) |
| `pack.py` | הופך את המרחק לשקיפות, כדי שהאובך יקבל את צבע השמיים של הרגע, מוסיף הילה לאורות, ושומר WebP למחשב ולטלפון |
| `cloud.c` | עננים נפחיים. הפלט הוא רק בהירות ושקיפות, והאתר צובע אותם לפי השעה |
| `cloud_webp.py` | הפלט של `cloud` ל-WebP |
| `icons.py` | 12 סמלי מזג האוויר |
| `og.cjs` | תמונת השיתוף, מהשמיים ומהעיר של האתר עצמו |

```sh
pip install bpy opencv-python-headless pillow numpy
python city.py night 2880 44 night.png            # כ-3 דקות לתמונה על 4 ליבות
python pack.py night night.png ../../docs/scene
gcc -O3 -march=native -fopenmp cloud.c -lm -o cloud
python icons.py out 256 48
node og.cjs
```

העיר היא ציור, לא צילום ולא מפה: מבט צפונה, הים ותל אביב משמאל, הגבעה והמגדלים מימין.
