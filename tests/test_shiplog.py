"""Every ship leaves its full console log in release-logs/ and sends it (shiplog.py)."""
import ast
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import shiplog  # noqa: E402


def _write(p, text):
    with open(p, "wb") as fh:      # bytes: class 21, a fixture is never newline-translated
        fh.write(text.encode("utf-8"))


def test_the_log_holds_what_GRANDCHILD_processes_printed(tmp_path, monkeypatch):
    """The whole point: pytest, node, ssh and docker are SUBPROCESSES of ship.py. A tee of
    sys.stdout would record ship.py's own prints and miss every one of them."""
    monkeypatch.setattr(shiplog, "LOG_DIR", str(tmp_path / "release-logs"))
    monkeypatch.setenv("CI", "1")                                   # never reach a droplet
    fake = tmp_path / "fake_ship.py"
    _write(fake, (
        "import subprocess, sys\n"
        "print('parent line', flush=True)\n"
        "subprocess.call([sys.executable, '-c', \"print('GRANDCHILD 92 passed')\"])\n"
        "print('OPENAI_API_KEY=abcdefghijklmnop', flush=True)\n"
        "sys.exit(2)\n"))
    rc = shiplog.wrap(str(fake), ["--fast-stage"])
    assert rc == 2, "the ship's own exit code must come back unchanged"
    logs = sorted(os.listdir(tmp_path / "release-logs"))
    assert "latest.log" in logs
    halted = [f for f in logs if f.endswith("_HALTED.log")]
    assert halted, "status must be in the file name: %s" % logs
    text = open(tmp_path / "release-logs" / halted[0], "rb").read().decode("utf-8")
    assert "parent line" in text and "GRANDCHILD 92 passed" in text
    assert "abcdefghijklmnop" not in text, "a credential reached the log"
    assert "delivery: not sent (CI run" in text
    assert "\r\n" not in text


def test_redaction_masks_credentials_and_leaves_gate_output_alone():
    gate = ("97 passed in 9.95s\n  body text on the canvas   16.56:1  (min 4.5)\n"
            "  ok   exit 2 (want 2)  Cannot find module 'esbuild'\n  passed: x\n")
    assert shiplog.redact(gate) == gate
    s = shiplog.redact("123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsawZ x\n"
                       "Authorization: Bearer abc.def.ghijklmnop\nGMAIL_SA_B64=eyJ0eXBlIjoic2Vy\n")
    assert "AAHdqTcv" not in s and "ghijklmnop" not in s and "eyJ0eXBl" not in s


def test_status_names():
    assert [shiplog.status_of(c) for c in (0, 1, 2, 130)] == ["OK", "FAILED", "HALTED", "INTERRUPTED"]


def test_summary_prefers_the_summary_block_and_otherwise_the_tail():
    log = "x\n" * 50 + "=" * 74 + "\n  SUMMARY  (300s)\n" + "=" * 74 + "\n  OK    python tests\n"
    assert shiplog.summary(log).startswith("  SUMMARY")
    halted = "\n".join("line %d" % i for i in range(100))
    assert shiplog.summary(halted).splitlines()[-1] == "line 99"


def test_the_log_goes_to_him_and_never_into_git():
    assert shiplog.RECIPIENT == "feranicus@s4biz.io"
    gi = open(os.path.join(ROOT, ".gitignore"), encoding="utf-8").read()
    assert re.search(r"^release-logs/$", gi, re.M), "release-logs/ must be gitignored"


def test_the_remote_script_keeps_stdin_for_the_script_alone():
    s = shiplog.remote_script("TUVUQQ==", "TE9H", "UFJPRw==")
    assert "bash -s" not in s
    assert not re.search(r"^\s*cat > ", s, re.M)
    for tag in ("METAEOF", "LOGEOF", "PROGEOF"):
        assert s.count(tag) == 2


def test_ship_py_records_itself_as_its_last_statement():
    """Wired, not just written (class 9), and in the guard that is the file's LAST statement
    (class 48): a def below the guard would not exist when the script runs."""
    tree = ast.parse(open(os.path.join(ROOT, "ship.py"), encoding="utf-8").read())
    last = tree.body[-1]
    assert isinstance(last, ast.If) and "__main__" in ast.dump(last.test)
    src = ast.unparse(last)
    assert "shiplog.wrap" in src and "S4_SHIPLOG_CHILD" in src


def test_the_review_panel_names_no_retired_model():
    import quorum
    names = [m for m, _ in quorum.PANEL]
    dead = [m for m in names if m in quorum.RETIRED]
    assert not dead, "DigitalOcean answers 404 for %s" % dead


def _panel_ns():
    """Load the remote panel program's helpers here, so its logic is testable without a droplet."""
    import json as _j

    import quorum

    prog = quorum.PROGRAM % (_j.dumps(quorum.PANEL), _j.dumps(quorum.ARCH),
                             _j.dumps(quorum.PROMPT), "True")
    src = prog.split("reviews = []")[0]
    src = src.replace('facts = json.load(open(sys.argv[1], encoding="utf-8"))', "facts = {}")
    src = src.replace('sys.path.insert(0, "/app")', "")
    ns = {}
    exec(compile(src, "<panel>", "exec"), ns)
    ns["base"], ns["key"] = "https://x", "k"
    return ns


def test_a_404_names_the_dead_model_instead_of_reading_as_plumbing():
    """`<HTTPError 404: 'Not Found'>` four times is what halted a ship on 20 Dec 2026.

    A 404 from /chat/completions is about the MODEL ID, not the endpoint: kimi answered 200 in the
    same run, which is only possible per model. But the operator cannot see that from the text, so
    a retired id, a gateway outage, a bad key and a wrong base URL all read identically. Three
    unrelated causes, three different repairs, one message.
    """
    import io
    import urllib.error

    ns = _panel_ns()

    def h404(_payload):
        raise urllib.error.HTTPError("u", 404, "Not Found", None, io.BytesIO(b"{}"))

    ns["post"] = h404

    # 1. the id is gone from the catalogue: retired or renumbered, and name the live siblings.
    ns["_CATALOGUE"] = ["deepseek-v4.1-flash-1017", "deepseek-v4.2", "kimi-k2.6"]
    try:
        ns["ask"]("deepseek-3.2")
        raise AssertionError("a 404 must surface")
    except RuntimeError as e:
        msg = str(e)
    assert "deepseek-3.2" in msg, "the diagnosis must NAME the model it is about"
    assert "RETIRED" in msg or "RENUMBERED" in msg
    assert "deepseek-v4.1-flash-1017" in msg, "it must name a live id in the same family"

    # 2. listed but refused is a DIFFERENT fault with a different repair.
    ns["_CATALOGUE"] = ["anthropic-claude-opus"]
    try:
        ns["ask"]("anthropic-claude-opus")
        raise AssertionError("a 404 must surface")
    except RuntimeError as e:
        assert "LISTS it" in str(e) and "entitled" in str(e)

    # 3. if /models is also unreadable the fault is NOT the model, and it must say so.
    ns["_CATALOGUE"] = ["!unreadable: TimeoutError()"]
    try:
        ns["ask"]("deepseek-v4.1-flash-1017")
        raise AssertionError("a 404 must surface")
    except RuntimeError as e:
        assert "gateway" in str(e) and "OPENAI_BASE_URL" in str(e)

    # 4. a 500 is not a model problem and must not be dressed up as one.
    def h500(_payload):
        raise urllib.error.HTTPError("u", 500, "Server Error", None, io.BytesIO(b"{}"))

    ns["post"] = h500
    try:
        ns["ask"]("x")
        raise AssertionError("a 500 must surface")
    except urllib.error.HTTPError as e:
        assert e.code == 500, "a server fault was swallowed into a model diagnosis"
