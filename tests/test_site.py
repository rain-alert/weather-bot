"""האתר הציבורי: מה הוא קורא, ושהקבצים שלו שלמים. הבדיקות בדפדפן עצמו ב-tests/site/check.cjs"""
import json
import os
import re
import subprocess
import unittest

from outlook import config
from tests.test_public import PublicFileTests, paths

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DOCS = os.path.join(ROOT, "docs")
CODE = ("app.js", "forecast.js", "map.js", "rain.js", "scene.js", "index.html", "site.css")


def read(name):
    with open(os.path.join(DOCS, name), encoding="utf-8") as f:
        return f.read()


class PublicSite(unittest.TestCase):
    def test_reads_only_public_files(self):
        """האתר הציבורי קורא רק את הקבצים שנועדו לציבור, ואף פעם לא את האתר האישי או את המסד שלו"""
        code = "\n".join(read(f) for f in CODE)
        self.assertEqual(set(re.findall(r"getJson\('status', '([^']+)'\)", code)), {"public.json"})
        self.assertEqual(len(re.findall(r"getJson\('status'", code)), 1)
        for word in ("messages.json", "memory.json", "learning.json", "status.json", "firestore", "firebase", "rain-private", "season.json", "memory_seed"):
            self.assertNotIn(word, code.lower(), word)

    def test_push_only_writes(self):
        """5.8: ההרשמה להתראות היא המקום היחיד שבו האתר פונה למסד. היא רק כותבת, ורק לאוסף push"""
        code = read("push.js")
        self.assertEqual(re.findall(r"https://[^`'\s]+", code), ["https://firestore.googleapis.com/v1/${DB}:commit"])
        self.assertEqual(len(re.findall(r"\bfetch\(", code)), 1)
        self.assertEqual(set(re.findall(r"\$\{DB\}/(\w+)", code)), {"push"})
        self.assertNotIn("firestore", read("sw.js"))
        for name in ("index.html", "app.js", "forecast.js", "map.js", "report.js"):
            self.assertNotIn("rain-private", read(name), name)

    def test_reads_what_the_bot_publishes(self):
        """כל שדה שהאתר קורא מ-public.json באמת נמצא בו, והמצבים שהדפדפן נבדק עליהם בנויים רק מהשדות האלה"""
        code = read("app.js") + read("map.js")
        used = set(re.findall(r"(?<![\w.$])[sS]\.(\w+)", code)) - {"src", "onload", "onerror", "L", "layers"}
        self.assertLessEqual(used, {p for p in PublicFileTests.ALLOWED if "." not in p})
        js = "console.log(JSON.stringify(Object.values(require('./tests/site/fixture.cjs').states(Date.now())).map(x => x[0])))"
        run = subprocess.run(["node", "-e", js], cwd=ROOT, capture_output=True, text=True, check=True)
        states = json.loads(run.stdout)
        self.assertGreater(len(states), 12)
        for s in states:
            self.assertLessEqual(paths(s), PublicFileTests.ALLOWED)

    def test_one_version(self):
        """1.0: מספר אחד לבוט ולאתר. הוא כתוב בתחתית כל עמוד, ואותו מספר מרענן את הקבצים שהדפדפן שמר"""
        from rainbot.config import VERSION
        page = read("index.html")
        self.assertEqual(set(re.findall(r"\?v=([\w.]+)", page)), {VERSION})
        self.assertIn(f"<footer>\n  <p><bdi lang=\"en\">G Weather {VERSION}</bdi>", page)

    def test_one_name(self):
        """השם כתוב בחמישה מקומות: הכותרת, ראש העמוד, מסך הבית (אייפון ואנדרואיד), כותרת הלשונית והתראה בלי כותרת"""
        page, manifest = read("index.html"), json.loads(read("manifest.webmanifest"))
        self.assertEqual({manifest["name"], manifest["short_name"]}, {"G Weather"})
        self.assertEqual(manifest["start_url"], "./index.html")     # הזהות של האתר המותקן בטלפון. שינוי = אפליקציה חדשה
        for text in ("<title>G Weather</title>", 'web-app-title" content="G Weather"', ">G Weather</span>"):
            self.assertIn(text, page)
        self.assertIn("const SITE = 'G Weather'", read("app.js"))
        self.assertIn("|| 'G Weather'", read("sw.js"))

    def test_every_file_exists(self):
        """כל קובץ שהדף, העיצוב או הקוד מבקשים באמת נמצא"""
        page, css, scene, wx = read("index.html"), read("site.css"), read("scene.js"), read("forecast.js")
        files = set(re.findall(r'(?:src|href)="((?!https?:|data:|#)[^"?]+)', page)) - {"/"}
        files |= {f"scene/{n}.webp" for n in re.findall(r"(\w+): \[\d+, \d+\]", re.search(r"FILES = \{(.+?)\}", scene).group(1))}
        files |= {f"scene/{n}{size}.webp" for n in ("day", "gold", "dawn", "grey", "night") for size in ("", "-m")}
        files |= {f"wx/{n}.webp" for n in re.findall(r"'(\w+)'", re.search(r"const WX = Object\.fromEntries\(\[([^\]]+)\]", wx).group(1))}
        files |= {f for f in re.findall(r"url\(\"?((?!data:)[^\")]+)", css)} | {"og.jpg", "manifest.webmanifest"}
        self.assertGreater(len(files), 30)
        for f in sorted(files):
            self.assertTrue(os.path.exists(os.path.join(DOCS, f)), f)

    def test_pictures_are_light(self):
        """הדף נשאר מהיר: אף תמונה לא מעל 300 KB, ובטלפון לא מעל 160"""
        for name in os.listdir(os.path.join(DOCS, "scene")):
            size = os.path.getsize(os.path.join(DOCS, "scene", name))
            self.assertLess(size, 160_000 if name.endswith("-m.webp") else 300_000, name)

    def test_spare_matches_engine(self):
        """כשמנוע התחזית לא זמין, הדפדפן קורא את המודלים בעצמו. אותם מודלים כמו במנוע"""
        spare = json.loads(read("spare.json"))
        self.assertEqual(spare["models"], [{"id": k, "name": m["name"], "about": m["about"], "api": m["api"]} for k, m in config.MODELS.items()])


if __name__ == "__main__":
    unittest.main()
