"""5.0: אילו הודעות השתנו בין שתי הרצות חוזרות (replay_full.py). python scripts/replay_diff.py old.json new.json [--text]"""
import sys

from replay_full import load


def key(m, text):
    return (m["kind"], m.get("why"), m.get("stage")) + ((m["text"],) if text else ())


def main():
    text = "--text" in sys.argv
    old, new = ([m for m in load(p)["messages"]] for p in [x for x in sys.argv[1:] if x != "--text"][:2])
    a, b = {m["t"]: key(m, text) for m in old}, {m["t"]: key(m, text) for m in new}
    changed = [t for t in sorted(set(a) | set(b)) if a.get(t) != b.get(t)]
    for t in changed:
        show = lambda k: " ".join(str(x) for x in k[:3]) if k else "-"
        print(f"{t[5:16]}  {show(a.get(t)):40} -> {show(b.get(t))}")
    print(f"הודעות: {len(old)} -> {len(new)}, הפרשים: {len(changed)}")


if __name__ == "__main__":
    main()
