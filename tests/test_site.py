"""האתר הציבורי: מה הוא קורא, ושהקבצים שלו שלמים. הבדיקות בדפדפן עצמו ב-tests/site/check.cjs"""
import json
import os
import re
import struct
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

    def test_home_screen_logo(self):
        """כל דף שאפשר להוסיף למסך הבית מצהיר על הלוגו: PNG רגיל בלי שקיפות, 180 על 180. בלי זה האייפון מציג אות"""
        for page in ("docs/index.html", "docs/report.html", "private/site/index.html"):
            path = os.path.join(ROOT, page)
            with open(path, encoding="utf-8") as f:
                head = f.read().split("</head>")[0]
            icon, = re.findall(r'<link rel="apple-touch-icon" sizes="180x180" href="([^"]+)">', head)
            with open(os.path.join(os.path.dirname(path), icon), "rb") as f:
                png = f.read(26)
            self.assertEqual((png[:8], struct.unpack(">II", png[16:24]), png[24:26]), (b"\x89PNG\r\n\x1a\n", (180, 180), b"\x08\x02"), page)
            self.assertNotIn('rel="icon" href="data:', head, page)
        manifest = json.loads(read("manifest.webmanifest"))
        for i in manifest["icons"]:
            self.assertTrue(os.path.exists(os.path.join(DOCS, i["src"])), i["src"])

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
