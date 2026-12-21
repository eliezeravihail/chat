#!/usr/bin/env python3
"""SAFETY.md is the one source of the safety section of every helper.

  python hermes/sync_safety.py          copy it into SOUL.md and YOSEF.md
  python hermes/sync_safety.py --check  exit 1 if a helper's copy differs

The section is copied into each file, not added at runtime, so a helper can
never run without it because a file is missing on the machine.
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
HELPERS = ("SOUL.md", "YOSEF.md")
SECTION = re.compile(r"^# בטיחות\n.*?(?=^# )", re.S | re.M)


def main():
    safety = (ROOT / "SAFETY.md").read_text(encoding="utf-8").strip() + "\n\n"
    stale = []
    for name in HELPERS:
        path = ROOT / name
        text = path.read_text(encoding="utf-8")
        new, n = SECTION.subn(lambda _: safety, text)
        if n != 1:
            sys.exit(f"{name}: expected one '# בטיחות' section, found {n}")
        if new != text:
            stale.append(name)
            if "--check" not in sys.argv:
                path.write_text(new, encoding="utf-8", newline="\n")
    if stale and "--check" in sys.argv:
        sys.exit(f"safety section differs from SAFETY.md in: {', '.join(stale)}. Run: python hermes/sync_safety.py")
    print("safety section:", f"updated {', '.join(stale)}" if stale else "in sync")


if __name__ == "__main__":
    main()
