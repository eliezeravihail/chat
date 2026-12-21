#!/usr/bin/env python3
"""Build the patched Hermes aside, test it, and only then install it.

Usage: python install_patches.py <site-packages> [--check]

1. Copies the packages the patches touch to a temporary directory.
2. Applies hermes_patches.py to the ORIGINAL files, never on top of an earlier
   patch, so an edited or removed patch takes effect on the next run. A file is
   original when its hash matches the one hermes-agent was installed with.
3. Runs selftest.py on that copy.
4. Replaces the installed files, and moves aside any plugin in Hermes' own
   plugins/ that did not come with hermes-agent: Hermes turns such a plugin's
   tools on for every chat. A failure at any step before this one leaves
   the running bot exactly as it was.

--check stops after step 3: it says whether the patches fit, and changes nothing.
"""
import base64
import csv
import hashlib
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import hermes_patches

TOUCHED = ("agent", "gateway", "tools", "plugins", "scripts/whatsapp-bridge")
MARK = b"Aharon:"


def installed_hashes(sp):
    """{path: sha256} as recorded by pip for hermes-agent."""
    records = list(sp.glob("hermes_agent-*.dist-info/RECORD"))
    if len(records) != 1:
        sys.exit(f"expected one hermes-agent installation in {sp}, found {len(records)}")
    with records[0].open(encoding="utf-8", newline="") as f:
        return {row[0]: row[1].partition("=")[2] for row in csv.reader(f) if row[1].startswith("sha256=")}


def digest(data):
    return base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")


def original(sp, rel, hashes):
    """The file's content before any patch."""
    path = sp / rel
    candidates = [p.read_bytes() for p in (path, path.with_name(path.name + ".orig")) if p.exists()]
    for data in candidates:
        # The WhatsApp bridge is not in the wheel, so it has no recorded hash.
        if digest(data) == hashes[rel] if rel in hashes else MARK not in data:
            return data
    sys.exit(f"{rel}: no original copy. Reinstall and run again:\n"
             "  ~/hermes-env/bin/pip install --force-reinstall --no-deps hermes-agent==0.19.0")


def move_foreign_plugins(sp, hashes):
    ours = {rel.split("/")[1] for rel in hashes if rel.startswith("plugins/")}
    for d in (sp / "plugins").iterdir():
        if d.is_dir() and d.name not in ours and (d / "plugin.yaml").exists():
            aside = sp / "plugins-removed" / d.name
            shutil.rmtree(aside, ignore_errors=True)
            aside.parent.mkdir(exist_ok=True)
            shutil.move(str(d), str(aside))
            print(f"    plugin '{d.name}' is not part of Hermes: moved to {aside}")


def main():
    args = [a for a in sys.argv[1:] if a != "--check"]
    if len(args) != 1:
        sys.exit(__doc__)
    sp = pathlib.Path(args[0]).resolve()
    hashes = installed_hashes(sp)

    with tempfile.TemporaryDirectory(prefix="aharon-patch-") as tmp:
        stage = pathlib.Path(tmp)
        for name in TOUCHED:
            shutil.copytree(sp / name, stage / name, symlinks=True, ignore=shutil.ignore_patterns(
                "node_modules", "__pycache__", "*.orig"))

        originals = {}
        # Start every file an earlier run patched from its original, also one
        # that no patch touches any more.
        for orig in sp.glob("**/*.orig"):
            rel = orig.relative_to(sp).as_posix()[:-len(".orig")]
            if rel.startswith(tuple(n + "/" for n in TOUCHED)) and (sp / rel).exists():
                originals[rel] = original(sp, rel, hashes)
                (stage / rel).write_bytes(originals[rel])

        def patch(rel, old, new, tag):
            if rel not in originals:
                originals[rel] = original(sp, rel, hashes)
                (stage / rel).write_bytes(originals[rel])
            text = (stage / rel).read_bytes().decode("utf-8")
            if old not in text:
                sys.exit(f"    {rel}: '{tag}' does not fit, Hermes changed. Nothing was installed.")
            (stage / rel).write_bytes(text.replace(old, new, 1).encode("utf-8"))

        hermes_patches.apply(patch)
        for name in hermes_patches.MODULES:
            shutil.copy(HERE / name, stage / "gateway" / name)
        print(f"    built aside: {len(originals)} files patched, {len(hermes_patches.MODULES)} added")

        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        if subprocess.run([sys.executable, str(HERE / "selftest.py"), str(stage)], env=env).returncode:
            sys.exit("    self-test failed. Nothing was installed.")
        node = shutil.which("node")
        if node:
            for js in (stage / "scripts/whatsapp-bridge").glob("*.js"):
                if subprocess.run([node, "--check", str(js)]).returncode:
                    sys.exit(f"    {js.name} is not valid JavaScript. Nothing was installed.")
        if "--check" in sys.argv:
            print("    check only: nothing was installed")
            return

        for rel, data in originals.items():
            (sp / (rel + ".orig")).write_bytes(data)
        for rel in [*originals, *(f"gateway/{m}" for m in hermes_patches.MODULES)]:
            target = sp / rel
            new = target.with_name(target.name + ".new")
            shutil.copyfile(stage / rel, new)
            if target.exists():
                shutil.copymode(target, new)
            os.replace(new, target)
        move_foreign_plugins(sp, hashes)
        print("    installed")


if __name__ == "__main__":
    main()
