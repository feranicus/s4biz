"""
fe_deps.py -- is webapp/frontend/node_modules the tree the committed lockfile describes?

Building block for ship.py and preview.py. Never run on its own.

WHY THIS EXISTS (20 Dec 2026). react-router-dom went 6 -> 7 for CVE-2026-139998. The lockfile said
7.18.8, node_modules on the operator's PC still held 6.30.4, and the render gate imported
StaticRouter from "react-router-dom", which v6 does not export. Every page "failed" with
"Element type is invalid ... got: undefined": 26 defects that were not in the code at all, only in
a stale install. The same staleness would also have let `python preview.py` keep serving vite
5.4.21, whose dev server has a remote code execution advisory on a LAN (GHSA-p4f5-76q4-ffq7).

So the rule is: before anything runs from node_modules, compare it with the lockfile, and if they
disagree, `npm ci`. That installs exactly the lockfile, for THIS platform, and nothing else.
"""
import json
import os
import shutil
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
FE = os.path.join(HERE, "webapp", "frontend")


def _installed_version(fe, key):
    p = os.path.join(fe, *key.split("/"), "package.json")
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f).get("version")
    except (OSError, ValueError):
        return None


def drift(fe=FE):
    """Every package where node_modules differs from package-lock.json, as (name, want, have).

    Optional entries are skipped: they are the per-platform binaries (@esbuild/win32-x64 and its
    siblings), and only the one for this machine is ever installed.
    """
    with open(os.path.join(fe, "package-lock.json"), encoding="utf-8") as f:
        lock = json.load(f)
    out = []
    for key, meta in (lock.get("packages") or {}).items():
        if not key.startswith("node_modules/") or meta.get("optional") or meta.get("link"):
            continue
        want = meta.get("version")
        have = _installed_version(fe, key)
        if want and have != want:
            out.append((key[len("node_modules/"):], want, have))
    return out


def stale(fe=FE):
    """True when node_modules exists but is not the lockfile's tree."""
    if not os.path.isdir(os.path.join(fe, "node_modules")):
        return False
    return bool(drift(fe))


def sync(fe=FE, say=print):
    """`npm ci`: install exactly the committed lockfile. Returns True on success."""
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if not npm:
        say("  [!] npm is not on PATH, cannot sync node_modules")
        return False
    d = drift(fe) if os.path.isdir(os.path.join(fe, "node_modules")) else []
    if d:
        say("  node_modules is not the committed lockfile (%d package(s)), e.g.:" % len(d))
        for name, want, have in d[:5]:
            say("    %-28s lock %-10s installed %s" % (name, want, have or "missing"))
    say("  npm ci: installing exactly package-lock.json")
    r = subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=fe)
    if r.returncode:
        return False
    left = drift(fe)
    if left:
        say("  [!] still differs after npm ci: %s" % ", ".join(n for n, _, _ in left[:5]))
        return False
    return True
