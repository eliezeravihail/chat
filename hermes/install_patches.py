#!/usr/bin/env python3
"""Build the patched Hermes aside, test it, and only then install it.

Usage: python install_patches.py <site-packages> [--check] [--diff]

1. Copies the packages the patches touch to a temporary directory.
2. Applies hermes_patches.py to the ORIGINAL files, never on top of an earlier
   patch, so an edited or removed patch takes effect on the next run. A file is
   original when its hash matches the one hermes-agent was installed with.
3. Runs selftest.py on that copy.
4. Replaces only the installed files that differ. A failure at any step before
   this one leaves the running bot exactly as it was.

--check stops after step 3: it lists what would change, and changes nothing.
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
VERSION = (HERE / "HERMES_VERSION").read_text().strip()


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
             f"  ~/hermes-env/bin/pip install --force-reinstall --no-deps hermes-agent=={VERSION}")


def warn_foreign_plugins(sp, hashes):
    """Hermes turns the tools of a plugin in its own plugins/ on for every chat."""
    known = {rel.split("/")[1] for rel in hashes if rel.startswith("plugins/")} | set(hermes_patches.PLUGINS)
    for d in (sp / "plugins").iterdir():
        if d.is_dir() and d.name not in known and (d / "plugin.yaml").exists():
            print(f"    WARNING: plugin '{d.name}' is neither Hermes' nor ours")


def plugin_files(name):
    return [p.relative_to(HERE).as_posix() for p in sorted((HERE / name).rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts]


def main():
    args = [a for a in sys.argv[1:] if a not in ("--check", "--diff")]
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
        ours = [f"gateway/{name}" for name in hermes_patches.MODULES]
        for name in hermes_patches.PLUGINS:
            for rel in plugin_files(name):
                (stage / "plugins" / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(HERE / rel, stage / "plugins" / rel)
                ours.append(f"plugins/{rel}")
        changed = [rel for rel in [*originals, *ours]
                   if not (sp / rel).exists() or (sp / rel).read_bytes() != (stage / rel).read_bytes()]
        print(f"    built aside: {len(originals)} files patched, {len(ours)} of ours added")

        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        for test in ("selftest.py", "test_compare.py", "test_hebrew.py", "test_delete.py"):
            if subprocess.run([sys.executable, "-X", "utf8", str(HERE / test), str(stage)], env=env).returncode:
                sys.exit(f"    {test} failed. Nothing was installed.")
        node = shutil.which("node") or shutil.which("node", path=os.path.expanduser("~/.hermes/node/bin"))
        if node:
            for js in (stage / "scripts/whatsapp-bridge").glob("*.js"):
                if subprocess.run([node, "--check", str(js)]).returncode:
                    sys.exit(f"    {js.name} is not valid JavaScript. Nothing was installed.")
        warn_foreign_plugins(sp, hashes)
        if "--diff" in sys.argv:
            for rel in changed:
                subprocess.run(["diff", "-u", str(sp / rel), str(stage / rel)])
        print("    differs from what is installed: " + (", ".join(changed) or "nothing"))
        if "--check" in sys.argv:
            print("    check only: nothing was installed")
            return

        for rel, data in originals.items():
            (sp / (rel + ".orig")).write_bytes(data)
        for rel in changed:
            target = sp / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            new = target.with_name(target.name + ".new")
            shutil.copyfile(stage / rel, new)
            if target.exists():
                shutil.copymode(target, new)
            os.replace(new, target)
        print("    installed")


if __name__ == "__main__":
    main()
