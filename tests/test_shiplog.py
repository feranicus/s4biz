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

    # post() takes a per-model timeout now; a fake that does not accept it fails as a TypeError
    # inside ask(), which looks like a product defect and is not one.
    def h404(_payload, _tmo=120):
        raise urllib.error.HTTPError("u", 404, "Not Found", None, io.BytesIO(b"{}"))

    ns["post"] = h404

    # 1. the id is gone from the catalogue: retired or renumbered, and name the live siblings.
    ns["_CATALOGUE"] = ["deepseek-v4.1-flash-1214", "deepseek-v4.2", "kimi-k2.6"]
    try:
        ns["ask"]("deepseek-3.2")
        raise AssertionError("a 404 must surface")
    except RuntimeError as e:
        msg = str(e)
    assert "deepseek-3.2" in msg, "the diagnosis must NAME the model it is about"
    assert "RETIRED" in msg or "RENUMBERED" in msg
    assert "deepseek-v4.1-flash-1214" in msg, "it must name a live id in the same family"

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
        ns["ask"]("deepseek-v4.1-flash-1214")
        raise AssertionError("a 404 must surface")
    except RuntimeError as e:
        assert "gateway" in str(e) and "OPENAI_BASE_URL" in str(e)

    # 4. a 500 is not a model problem and must not be dressed up as one.
    def h500(_payload, _tmo=120):
        raise urllib.error.HTTPError("u", 500, "Server Error", None, io.BytesIO(b"{}"))

    ns["post"] = h500
    try:
        ns["ask"]("x")
        raise AssertionError("a 500 must surface")
    except urllib.error.HTTPError as e:
        assert e.code == 500, "a server fault was swallowed into a model diagnosis"


def test_a_denied_key_is_told_apart_from_a_model_out_of_scope():
    """`<HTTPError 403: 'Forbidden'>` on three models halted a ship and named no cause.

    Two unrelated faults share that status. A container's env is baked when the container is
    created, so s4biz-web can hold a copy of a key that has since been rotated; that is refused
    exactly like never having been entitled. /models uses the SAME key, so it is the discriminator:
    catalogue readable means the key is live and the MODEL is out of scope, catalogue refused means
    the key itself is dead.
    """
    import io
    import urllib.error

    ns = _panel_ns()

    def h403(_payload, _tmo=120):
        raise urllib.error.HTTPError("u", 403, "Forbidden", None, io.BytesIO(b"{}"))

    ns["post"] = h403

    ns["_CATALOGUE"] = ["deepseek-v4.1-flash-1214", "kimi-k2.6"]
    try:
        ns["ask"]("openai-gpt-oss-120b")
        raise AssertionError("a 403 must surface")
    except RuntimeError as e:
        live = str(e)
    assert "out of scope" in live and "console" in live, "a live key with a scoped model"
    assert "deepseek-v4.1-flash-1214" in live, "it must name what IS reachable"
    assert "STALE" not in live, "a live key must not be reported as rotated"

    ns["_CATALOGUE"] = ["!unreadable: HTTPError 403"]
    try:
        ns["ask"]("deepseek-v4.1-flash-1214")
        raise AssertionError("a 403 must surface")
    except RuntimeError as e:
        dead = str(e)
    assert "STALE" in dead and "import_secrets" in dead, "a refused key must name the repair"
    assert "out of scope" not in dead


def test_the_secrets_refresh_runs_before_the_staging_gate():
    """A stale key could never be repaired, because the import came AFTER the gate.

    The panel runs inside the container with the key baked in at creation. Importing secrets only
    at 6/8 meant: panel 403s -> below quorum -> run halts -> 6/8 never reached -> same key next
    time. The refresh has to sit ahead of the gate or the loop has no exit.
    """
    ship = open(os.path.join(ROOT, "ship.py"), encoding="utf-8").read()
    first = ship.index("import_secrets.py")
    gate = ship.index("do_stage(fast=a.fast_stage)")
    assert first < gate, (
        "import_secrets runs only after the staging gate, so a rotated key can never be refreshed"
    )
    # And it must not be able to FAIL the ship: it is a refresh, not a deploy step.
    #
    # ASSERT THE PROPERTY, NOT A WORD. The first version looked for "Continuing" or "Non-blocking"
    # in a window around the call, and both live in the COMMENT explaining the rule, so replacing
    # the body with `return 1` still passed. Fifth time a check here has matched its own prose.
    import ast

    tree = ast.parse(ship)
    # The SMALLEST if-block containing the call, because every enclosing one contains it too and
    # main() legitimately returns all over the place. The first version walked them all and failed
    # on correct code.
    holders = [
        n_
        for n_ in ast.walk(tree)
        if isinstance(n_, ast.If) and "import_secrets.py" in ast.dump(n_)
    ]
    assert holders, "no if-block guards the pre-gate refresh"
    block = min(holders, key=lambda n_: len(list(ast.walk(n_))))
    blocks = [x for x in ast.walk(block) if isinstance(x, ast.Return)]
    assert not blocks, (
        "the pre-gate secrets refresh can RETURN, so a credential hiccup fails the whole release. "
        "It is a refresh, not a deploy step: log the problem and let the gate decide."
    )


def test_the_staging_gate_is_not_hidden_behind_another_branch():
    """An `if` spliced between a branch and its `elif` REBINDS the elif.

    Adding the pre-gate secrets refresh as `if not a.no_stage:` directly above
    `elif not do_stage(...)` silently made the staging gate run only when staging was DISABLED.
    Production would have been the first place the release ran. Reading the diff did not show it.

    EXISTENCE IS NOT REACHABILITY. Asserting that some branch tests do_stage() passes even when
    the branch can never be taken, which is how the first version of this check scored the real
    defect as a pass. The property is the SHAPE of the chain: exactly one branch before the gate,
    and that branch is the deliberate --no-stage skip.
    """
    import ast

    tree = ast.parse(open(os.path.join(ROOT, "ship.py"), encoding="utf-8").read())

    # The TOP-LEVEL statement of main() that contains the gate, never the smallest enclosing if.
    # A spliced branch becomes the new chain head, and "smallest enclosing" finds the INNER chain
    # below it and reports the shape as correct. That is how the real defect scored a pass twice.
    fn = next(
        (f for f in ast.walk(tree)
         if isinstance(f, ast.FunctionDef) and f.name == "main"), None)
    assert fn is not None, "main() not found; this check is measuring nothing"
    heads = [st for st in fn.body if isinstance(st, ast.If) and "do_stage" in ast.unparse(st)]
    assert len(heads) == 1, (
        "expected exactly one top-level branch in main() to contain the staging gate, found %d"
        % len(heads)
    )
    head = heads[0]

    assert ast.unparse(head.test).strip() == "a.no_stage", (
        "the branch guarding the staging gate tests %r, not a.no_stage. Anything else means an "
        "extra condition was spliced into the chain and the gate may be unreachable."
        % ast.unparse(head.test)
    )
    assert len(head.orelse) == 1 and isinstance(head.orelse[0], ast.If), (
        "the staging gate is no longer the immediate elif of the --no-stage skip"
    )
    # EXACTLY the gate call, nothing ANDed onto it. `elif a.dns and not do_stage(...)` still
    # "contains do_stage" and still skips the gate on a normal ship.
    gate_test = ast.unparse(head.orelse[0].test).strip()
    assert gate_test == "not do_stage(fast=a.fast_stage)", (
        "the staging gate branch tests %r. Anything beyond the gate call itself is another "
        "condition that can skip validation and send a release straight to production."
        % gate_test
    )


def test_a_stale_inference_key_is_measured_not_guessed():
    """A 403 and "never entitled" are the same status with opposite repairs.

    A container's env is baked at creation, so s4biz-web can serve a key rotated weeks ago. One
    ship was spent inferring which of the two it was. Comparing a sha256 PREFIX of the master
    against the RUNNING container answers it, and a prefix discloses nothing: these repos are
    public and the key must never reach a log, a command line or a chat.
    """
    import import_secrets

    s = import_secrets.remote_script(False)

    assert "sha256sum" in s, "nothing compares the container's key with the master"
    assert "OPENAI_API_KEY" in s

    # The value must never be printable. It may only ever be piped into a digest.
    for bad in ("echo \"$OPENAI_API_KEY\"", "echo $OPENAI_API_KEY",
                "printf '%s' \"$OPENAI_API_KEY\"\n"):
        assert bad not in s, "the key itself reaches stdout: %r" % bad
    assert "cut -c1-12" in s, "the whole digest is printed; a short prefix is enough to compare"

    # RECREATE, never restart: a restart keeps the env the container was created with, which is
    # the entire defect being repaired.
    assert "--force-recreate" in s, "a stale env is repaired by recreating, not restarting"
    assert "restart %s" % import_secrets.CONTAINER not in s

    # And it must CHECK AGAIN afterwards. A repair that reports success without re-measuring is
    # the same class of defect as the one it is fixing.
    assert s.count("sha256sum") >= 3, (
        "the container's key is hashed before the recreate but not after, so 'refreshed' is a "
        "claim rather than a measurement"
    )
    assert "STILL STALE" in s, "there is no path for the repair having failed"


def test_the_panel_ids_match_the_documented_chain():
    """AI_MODELS_AND_KEYS.md and herkos.net's enrich._FALLBACKS are the same four, in order.

    The document tells the next person to read `quorum.MODELS`, so that name has to exist.
    """
    import quorum

    assert quorum.MODELS == [m for m, _ in quorum.PANEL]
    assert quorum.MODELS == [
        "deepseek-v4.1-flash-1214",
        "openai-gpt-oss-120b",
        "mistral-3-14B",
        "kimi-k2.6",
    ]
    assert not set(quorum.MODELS) & set(quorum.RETIRED), "a retired id is back in the panel"
    # TWO AND TWO, not "at least one of each". Three soldiers and one auditor still has two
    # distinct roles and still satisfied the first version of this check, while quietly leaving
    # the review with a single adversary. The split IS the design: two write, two attack.
    roles = [r for _, r in quorum.PANEL]
    assert roles.count("soldier") == 2 and roles.count("auditor") == 2, (
        "the panel is %d soldiers and %d auditors; it must be two of each, because the auditor is "
        "never the author" % (roles.count("soldier"), roles.count("auditor"))
    )
