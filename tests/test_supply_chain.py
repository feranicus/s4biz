"""
Supply-chain floors: a fixed CVE must not come back through a lockfile, a range or an install.

Recorded 20 Dec 2026 (docs/decisions/2026-12-cve-toolchain.md). Every floor below is the smallest
version that fixes every advisory on that package. Raise a floor, never lower it.
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FE = os.path.join(ROOT, "webapp", "frontend")
sys.path.insert(0, ROOT)

FLOORS = {
    # CVE-2026-139998 ReDoS, open redirect, constructor injection (HIGH)
    "react-router": "7.18.3",
    "react-router-dom": "7.18.3",
    # dev server RCE on a LAN, fs.deny bypass and path traversal on Windows (CRITICAL)
    "vite": "6.4.6",
    # GHSA-67mh-4wv8-2f99 any website can query the dev server (MEDIUM)
    "esbuild": "0.25.0",
    # GHSA-68fv-2mgg-jv7q event-loop DoS via indexed source maps (HIGH)
    "source-map-js": "1.3.0",
    # GHSA-rfgr-cjwv-66j6 ReDoS in range parsing (MEDIUM)
    "semver": "6.3.2",
}


def _v(s):
    return tuple(int(x) for x in re.findall(r"\d+", s.split("-")[0])[:3])


def _lock():
    with open(os.path.join(FE, "package-lock.json"), encoding="utf-8") as f:
        return json.load(f)


def test_every_copy_in_the_lockfile_is_at_or_above_its_floor():
    bad, seen = [], set()
    for key, meta in _lock()["packages"].items():
        name = key.rsplit("node_modules/", 1)[-1]
        if name in FLOORS:
            seen.add(name)
            if _v(meta["version"]) < _v(FLOORS[name]):
                bad.append("%s %s < %s (%s)" % (name, meta["version"], FLOORS[name], key))
    assert not bad, "vulnerable version back in the lockfile:\n  " + "\n  ".join(bad)
    assert {"react-router", "react-router-dom", "vite", "esbuild"} <= seen


def test_toolchain_and_router_are_exact_pins():
    with open(os.path.join(FE, "package.json"), encoding="utf-8") as f:
        pkg = json.load(f)
    deps = dict(pkg.get("dependencies", {}), **pkg.get("devDependencies", {}))
    for name in ("react-router-dom", "vite", "esbuild", "@vitejs/plugin-react"):
        assert re.fullmatch(r"\d+\.\d+\.\d+", deps[name]), "%s is a range: %s" % (name, deps[name])


def test_python_requirements_are_exact_pins():
    path = os.path.join(ROOT, "webapp", "backend", "requirements.txt")
    bad = []
    for line in open(path, encoding="utf-8"):
        line = line.split("#")[0].strip()
        if line and not re.fullmatch(r"[A-Za-z0-9_.\-]+(\[[a-z,]+\])?==[0-9][0-9A-Za-z.]*", line):
            bad.append(line)
    assert not bad, "not an exact pin (what runs must be provable from git):\n  " + "\n  ".join(bad)
    text = open(path, encoding="utf-8").read()
    assert re.search(r"^h11==", text, re.M), "h11 must be pinned (CVE-2025-43859 below 0.16.0)"


def test_the_image_installs_exactly_the_lockfile():
    df = open(os.path.join(ROOT, "webapp", "Dockerfile"), encoding="utf-8").read()
    runs = [l for l in df.splitlines() if l.strip().startswith("RUN")]
    assert any("npm ci" in l for l in runs), "the image must run `npm ci`"
    assert not any(re.search(r"npm (install|i)\b", l) for l in runs), "`npm install` can drift"


def test_drift_detects_a_stale_install(tmp_path):
    import fe_deps

    fe = tmp_path
    (fe / "package-lock.json").write_text(json.dumps({"packages": {
        "": {},
        "node_modules/react-router-dom": {"version": "7.18.8"},
        "node_modules/@esbuild/win32-x64": {"version": "0.25.12", "optional": True},
    }}), encoding="utf-8")
    assert fe_deps.stale(str(fe)) is False          # nothing installed: not "stale", just absent
    d = fe / "node_modules" / "react-router-dom"
    d.mkdir(parents=True)
    (d / "package.json").write_text('{"version": "6.30.4"}', encoding="utf-8")
    assert fe_deps.drift(str(fe)) == [("react-router-dom", "7.18.8", "6.30.4")]
    (d / "package.json").write_text('{"version": "7.18.8"}', encoding="utf-8")
    assert fe_deps.stale(str(fe)) is False          # optional platform binary is ignored
