"""מרכיב את קבצי האתר האישי לתיקייה אחת: הקוד מ-private/site, והעיצוב והפונטים המשותפים מ-docs"""
import os
import shutil
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def bundle(out):
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(os.path.join(ROOT, "private", "site"), out)
    os.makedirs(os.path.join(out, "shared"))
    shutil.copy(os.path.join(ROOT, "docs", "app.css"), os.path.join(out, "shared"))
    shutil.copytree(os.path.join(ROOT, "docs", "vendor", "fonts"), os.path.join(out, "shared", "fonts"))
    return out


if __name__ == "__main__":
    print(bundle(sys.argv[1] if len(sys.argv) > 1 else "private_out"))
