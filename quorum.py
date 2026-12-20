#!/usr/bin/env python3
"""
quorum.py -- four models review the release, code decides, a human is told. BUILDING BLOCK of ship.py.

    python ship.py            runs this last, after the deploy has verified
    python quorum.py --dry    print what would be sent, contact nothing

THE SAME FOUR AS THE ASSESSMENT PLATFORM, and for the same reason: they come from four different
suppliers, so a rate limit, an outage or a policy change at one of them cannot silence the panel,
and no two of them share a blind spot.

    deepseek-3.2       soldier    measured fastest and contract-valid on a real prompt
    llama-4-maverick   soldier    open weights, different lineage
    gemma-4-31B-it     auditor    has twice caught a check whose detail contradicted its verdict
    kimi-k2.6          auditor    sharpest auditor on record, also the most prone to inventing
                                  architecture it cannot see

WHAT THEY MAY AND MAY NOT DO.

They review DETERMINISTIC FACTS that have already been decided: what changed, what the gates said,
what the site actually returned. They produce reasoning, dissent and prose. **They never hold the
switch.** The deploy has already happened and already verified before this runs, so a rate-limited
model cannot block a good release and an agreeable one cannot wave through a broken one. Both
directions are failures, and only code decides.

THE DETERMINISTIC FACTS ARE THE REPORT. If all four fail, the notes still go out and are still
correct; they simply say `0 of 4 answered`. Same doctrine that keeps a deck honest when enrichment
dies.

IT CAN NEVER FAIL A DEPLOY. It runs last, wrapped, and returns 0 even when delivery fails. The
models sit behind a rate-limited endpoint and the mail gateway is a third party; neither having a
bad day may turn a verified release into a failed one.

WHY IT RUNS ON THE DROPLET. OPENAI_API_KEY and the Gmail credentials live there and deliberately
never enter git or this machine. One ssh session, facts in over stdin, prose out.
"""
import base64
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
HOST = os.environ.get("DROPLET_HOST", "64.225.108.200")
USER = os.environ.get("DROPLET_USER", "root")
KEY = os.environ.get("SSH_KEY", "")

# THE SAME FOUR AS herkos.net's enrich._FALLBACKS (20 Dec 2026), which answered 4 of 4 that day.
# This list named deepseek-3.2, llama-4-maverick and gemma-4-31B-it until a ship HALTED with
# "0 of 4 answered": three HTTP 404s, because DigitalOcean retired llama and gemma on 11 Nov and
# the deepseek id moved on. A model id is a dependency like a package version, and a dead one
# fails as a 404 that reads like plumbing. tests/test_lifecycle.py refuses the retired ids.
PANEL = [
    ("deepseek-v4.1-flash-1017", "soldier"),
    ("openai-gpt-oss-120b", "soldier"),
    ("mistral-3-14B", "auditor"),
    ("kimi-k2.6", "auditor"),
]

# The ids alone, in chain order. AI_MODELS_AND_KEYS.md tells the next person to read
# `quorum.MODELS`, so that name exists rather than the document pointing at nothing.
MODELS = [m for m, _role in PANEL]

# Ids DigitalOcean answered 404 for. Data, so a test can refuse them coming back.
RETIRED = ("deepseek-3.2", "llama-4-maverick", "gemma-4-31B-it")

# What the panel is allowed to know. Giving it MORE EVIDENCE works; giving it more AUTHORITY does
# not, and giving it a map with a hole in it costs a review slot every run, because a reviewer
# reasoning from a gap invents something to fill it.
ARCH = """\
s4biz.io is a corporate marketing website. React and Vite single-page app, FastAPI serving it, one
container called s4biz-web. It has TWO endpoints: POST /api/contact and GET /api/health.

It has NO database, NO login, NO queue, NO inference at runtime, NO scanner and NO bots. Do not
propose changes that assume any of those. It is the sixth project on a shared droplet behind a
shared Caddy proxy; it publishes no host port and joins one docker network.

Verification runs from the operator's machine, not the droplet, because the droplet's monitoring
sits behind the proxy it would be monitoring. The checks below already RAN and already decided.
Your job is to review whether the evidence supports the conclusion, and to name anything the
checks do not cover. You are not deciding whether to release: that has happened.
"""

PROMPT = """%s
Here are the deterministic facts from the release that just completed:

%s

Answer as JSON only, no prose outside it:
{"verdict":"GO|NO-GO|UNSURE",
 "reasons":["at most 3, each one sentence"],
 "risks":["at most 3 things these checks do NOT cover, each one sentence"],
 "summary":"two sentences a non-engineer could read"}

Be specific to the evidence above. If you cannot support a claim from it, say so rather than
inventing a mechanism. A confident answer about something you cannot see is worse than "unsure".
"""

_TMO = ["-o", "ConnectTimeout=10", "-o", "BatchMode=yes",
        "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4"]
SSH = ["ssh", "-o", "StrictHostKeyChecking=accept-new", "-o", "LogLevel=ERROR"] + _TMO
if KEY and os.path.exists(KEY):
    SSH += ["-i", KEY]


def facts(extra=None):
    """The deterministic record. Read from git, not typed."""

    def g(*a):
        try:
            r = subprocess.run(["git"] + list(a), cwd=HERE, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=30)
            return (r.stdout or "").strip()
        except Exception:
            return ""

    sha = g("rev-parse", "--short", "HEAD")
    subject = g("log", "-1", "--pretty=%s")
    # Since the last state that actually reached production, not since the last commit somebody
    # happened to make. That is the honest baseline for "what is new".
    #
    # S4_BASE is where last-known-good pointed BEFORE this run moved it. Without it the range is
    # `HEAD..HEAD`, the diffstat is empty, and the panel is asked to review a change it cannot see:
    # three reviewers said UNSURE for exactly that reason and were right to.
    base = os.environ.get("S4_BASE", "").strip()
    if base:
        rng = "%s..HEAD" % base
    else:
        rng = "last-known-good..HEAD" if g("tag", "-l", "last-known-good") else "HEAD~5..HEAD"
    changed = g("diff", "--name-only", rng) or g("show", "--name-only", "--pretty=", "HEAD")
    stat = g("diff", "--shortstat", rng)

    out = {
        "commit": sha,
        "subject": subject,
        "files_changed": [f for f in changed.splitlines() if f][:40],
        "diffstat": stat,
    }
    # What the deterministic pipeline actually observed. A reviewer handed only a commit sha is
    # not reviewing anything, and will correctly say so.
    try:
        out.update(json.loads(os.environ.get("S4_FACTS") or "{}"))
    except ValueError:
        pass
    if extra:
        out.update(extra)
    return out


def remote(payload_json, dry=False):
    """Ask the panel and send the notes, entirely on the droplet."""
    # THE PANEL RUNS IN OUR OWN CONTAINER, because it now holds the inference key.
    #
    # An earlier version executed this inside the neighbour's container to avoid granting the key
    # here. It worked, and it made every release review depend on another project's container
    # being up and keeping its name. The key is imported to this site now, so the indirection
    # bought nothing and cost a dependency.
    # `bash -s` READS ITS SCRIPT FROM STDIN, so nothing else may use that stream.
    #
    # This shipped as `cat > /tmp/s4_facts.json` on the first line, which consumed the REST OF THE
    # SCRIPT as its input: the facts file got the remaining bash, bash had nothing left to run, and
    # the whole panel produced silence. Not an error, not a timeout, just an empty section under
    # the heading. That is why every run reported "0 of 4 answered".
    #
    # This exact defect is already recorded in the sibling project's notes, where a secret was
    # piped to `bash -s` and the droplet executed the key as a command. Same stream, same cause.
    #
    # The facts now travel INSIDE the script as base64, so stdin is used by exactly one thing. It
    # also removes a quoting layer: the JSON never passes through a shell word.
    # AND THEN IT FAILED AGAIN, ON THE SAME STREAM, ONE LAYER IN.
    #
    #     docker exec -i s4biz-web python3 - <<'PY' ... PY < /tmp/s4_facts.json
    #
    # A command may have a heredoc AND a stdin redirect, and **the LAST redirection wins**. So the
    # heredoc was discarded, `python3 -` read the FACTS as its program, and the container reported
    #     NameError: name 'true' is not defined
    # which is JSON's lowercase `true` being executed as Python. The panel therefore answered 0 of 4
    # for a reason that had nothing to do with the models or the key.
    #
    # THE LESSON IS THE SAME ONE, THIRD TIME: stop routing two different things through stdin and
    # hoping the shell picks the one you meant. Now NEITHER travels on stdin — both files are
    # written on the droplet, copied into the container, and the program is named in ARGV with the
    # facts path as an argument. There is no stream left to get confused about.
    facts_b64 = base64.b64encode(payload_json.encode("utf-8")).decode("ascii")
    prog = PROGRAM % (json.dumps(PANEL), json.dumps(ARCH), json.dumps(PROMPT),
                      "True" if dry else "False")
    prog_b64 = base64.b64encode(prog.encode("utf-8")).decode("ascii")
    return _run(facts_b64, prog_b64)


PROGRAM = r'''import json, os, re, sys, urllib.request, urllib.error

# The app is not on the path when this runs from /tmp, and `from app import notify` at the bottom
# then fails with ModuleNotFoundError AFTER the models have already answered -- so the review
# happens, costs four calls, and nobody receives it.
sys.path.insert(0, "/app")

facts = json.load(open(sys.argv[1], encoding="utf-8"))
PANEL = %s
ARCH  = %s
PROMPT= %s
base  = os.environ.get("OPENAI_BASE_URL", "").rstrip("/")
key   = os.environ.get("OPENAI_API_KEY", "")

def post(payload, tmo=120):
    req = urllib.request.Request(base + "/chat/completions",
                                 data=json.dumps(payload).encode(), method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", "Bearer " + key)
    # Per-model, because a reasoning model legitimately takes minutes and a fast one taking
    # minutes is a fault. One ceiling for both either fails kimi or hides a hang in the others.
    with urllib.request.urlopen(req, timeout=tmo) as r:
        return json.loads(r.read())

_CATALOGUE = []

def catalogue():
    """The ids this gateway will actually serve. Fetched ONCE, and never fatal.

    A 404 from /chat/completions means the MODEL ID, not the endpoint: the same four-model panel
    had kimi answer 200 while three others 404'd, which is only possible per-model. Without this
    the operator reads `<HTTPError 404: 'Not Found'>` four times and has no way to tell a retired
    id from a dead gateway, a bad key or a wrong base URL. That cost one ship.
    """
    global _CATALOGUE
    if _CATALOGUE:
        return _CATALOGUE
    try:
        req = urllib.request.Request(base + "/models")
        req.add_header("Authorization", "Bearer " + key)
        with urllib.request.urlopen(req, timeout=30) as r:
            d = json.loads(r.read())
        _CATALOGUE = sorted(str(m.get("id", "")) for m in (d.get("data") or []) if m.get("id"))
    except Exception as e:
        _CATALOGUE = ["!unreadable: %%r" %% (e,)]
    return _CATALOGUE

def diagnose_denied(model, code):
    """401/403: the KEY was refused, and there are two different keys-worth of repair.

    `<HTTPError 403: 'Forbidden'>` on three models halted a ship, and it is ambiguous in exactly
    the way a 404 is. A container's env is BAKED AT CREATION, so s4biz-web can be holding a copy of
    the shared key taken weeks ago; a rotated key is refused and looks identical to never having
    been entitled. The discriminator is /models: it uses the SAME key, so if the catalogue reads
    the key is live and the refusal is per-model scope, and if it does not the key itself is dead.
    """
    cat = catalogue()
    dead_key = bool(cat) and cat[0].startswith("!unreadable")
    if dead_key:
        return ("%%d for %%s, and /models is refused with the SAME key (%%s). The key itself is "
                "rejected, not this model. A container's env is baked when it is created, so "
                "s4biz-web is most likely holding a STALE copy of a rotated key. Re-import it: "
                "python import_secrets.py" %% (code, model, cat[0]))
    return ("%%d for %%s, but /models reads fine with the same key, so the key is live and this "
            "MODEL is out of scope for it. DigitalOcean model-access keys are scoped per project "
            "and that is a console job. Reachable ids: %%s"
            %% (code, model, ", ".join(cat[:12]) or "none listed"))

def diagnose_404(model):
    """Say WHICH of the two unrelated things this 404 is, and name the repair."""
    cat = catalogue()
    if cat and cat[0].startswith("!unreadable"):
        return ("404 for %%s, and /models is also unreadable (%%s). That points at the gateway, the "
                "key or OPENAI_BASE_URL, not at this model." %% (model, cat[0]))
    if model in cat:
        return ("404 for %%s although the gateway LISTS it. Listed is not callable: this account is "
                "probably not entitled to it." %% model)
    stem = re.split(r"[-_.]", model)[0].lower()
    near = [m for m in cat if m.lower().startswith(stem)]
    return ("404 for %%s: the gateway does not offer that id, so it was RETIRED or RENUMBERED. %%s "
            "Update PANEL in quorum.py." %%
            (model, ("Live ids in that family: " + ", ".join(near[:6])) if near
             else "Nothing in that family is listed; pick a replacement from /models."))

def ask(model):
    payload = {
        "model": model,
        "messages": [{"role": "user",
                      "content": PROMPT %% (ARCH, json.dumps(facts, indent=2)[:6000])}],
        "temperature": 0.2,
        "max_tokens": 1800,
    }
    # kimi only accepts the temperature it names (0.6 since Aug 2026). Sent right the first time;
    # the 400 parser below still follows the server if it changes the number again.
    if model.startswith("kimi"):
        payload["temperature"] = 0.6
    slow = 300 if model.startswith(("kimi", "deepseek")) else 150
    try:
        d = post(payload, slow)
    except urllib.error.HTTPError as e:
        # NEVER DISCARD AN API ERROR BODY. A 4xx is the server telling you what it wants, and
        # kimi-k2.6 answers `HTTPError 400` while the body says, in words,
        #     "temperature must be 0.6 for this model"
        # Throwing that away is how the same reviewer was written off as broken three times.
        #
        # And repair WHAT IT NAMED, in the direction it named it. A blanket "strip fields until
        # something works" retry once disabled a safeguard nobody knew was load-bearing.
        if e.code == 404:
            raise RuntimeError(diagnose_404(model))
        if e.code in (401, 403):
            raise RuntimeError(diagnose_denied(model, e.code))
        if e.code not in (400, 422):
            raise
        msg = ""
        try:
            msg = e.read().decode("utf-8", "replace")
        except Exception:
            pass
        m = re.search(r"temperature must be ([0-9.]+)", msg)
        if m:
            payload["temperature"] = float(m.group(1))
        elif "temperature" in msg:
            payload.pop("temperature", None)
        if "max_tokens" in msg:
            payload.pop("max_tokens", None)
        if not m and "temperature" not in msg and "max_tokens" not in msg:
            raise RuntimeError("400 and the body named nothing we send: " + msg[:200])
        d = post(payload, slow)
    ch = d["choices"][0]
    t = (ch.get("message") or {}).get("content")
    # kimi is a REASONING model: it can spend the whole max_tokens thinking and return content
    # null with finish_reason "length". That surfaced as AttributeError("'NoneType' object has no
    # attribute 'find'"), which names our code instead of the cause. One retry with room to
    # finish, then an error that says what happened.
    if not t and ch.get("finish_reason") == "length" and payload.get("max_tokens", 0) < 6000:
        payload["max_tokens"] = 6000
        d = post(payload, slow)
        ch = d["choices"][0]
        t = (ch.get("message") or {}).get("content")
    if not t:
        raise RuntimeError("empty answer (content=null, finish=%%s)" %% ch.get("finish_reason"))
    i, j = t.find("{"), t.rfind("}")
    if i < 0 or j < 0:
        raise RuntimeError("no JSON in the answer (%%d chars, finish=%%s)"
                           %% (len(t), d["choices"][0].get("finish_reason")))
    return json.loads(t[i:j+1])

reviews = []
for model, role in PANEL:
    try:
        v = ask(model)
        v["model"], v["role"] = model, role
        reviews.append(v)
    except Exception as e:
        reviews.append({"model": model, "role": role, "verdict": "no answer",
                        "error": repr(e)[:160]})

lines = ["s4biz.io release  %%s  \"%%s\"" %% (facts.get("commit","?"), facts.get("subject","")), ""]
lines.append("DETERMINISTIC RESULT (this is the report; the panel only comments on it)")
for k in ("gates", "tests", "deploy", "verify", "certificate"):
    if facts.get(k): lines.append("  %%-12s %%s" %% (k, facts[k]))
if facts.get("diffstat"): lines.append("  %%-12s %%s" %% ("changed", facts["diffstat"]))
lines.append("")
answered = [r for r in reviews if r.get("verdict") not in (None, "no answer")]
lines.append("REVIEW PANEL (%%d of %%d answered)" %% (len(answered), len(PANEL)))
for r in reviews:
    lines.append("  [%%s] %%-18s %%s" %% (r.get("role","?"), r["model"], r.get("verdict","?")))
    for x in (r.get("reasons") or [])[:3]:  lines.append("        + %%s" %% x)
    for x in (r.get("risks") or [])[:3]:    lines.append("        ! %%s" %% x)
    if r.get("error"): lines.append("        . %%s" %% r["error"])
if len(answered) < 3:
    lines += ["", "!! PANEL BELOW QUORUM: fewer than 3 answered, so agreement here means little."]
for r in answered[:1]:
    if r.get("summary"): lines += ["", r["summary"]]
text = "\n".join(lines)
print(text)

if not %s:
    try:
        from app import notify
        notify.telegram(text)
        notify.email("s4biz.io release %%s" %% facts.get("commit","?"), text)
    except Exception as e:
        print("[!] delivery failed: %%r" %% (e,))
'''


def remote_script(facts_b64, prog_b64):
    """The bash that runs on the droplet. Separate so a test can BUILD it and check it.

    Every payload travels base64 inside a heredoc and is then handed over BY PATH. Nothing
    important is on stdin except the script itself, which is what `bash -s` is for.
    """
    return ('''set -e
C=s4biz-web
docker inspect -f . "$C" >/dev/null 2>&1 || { echo "[!] no $C container on this host"; exit 1; }
base64 -d > /tmp/s4_facts.json <<'FACTSEOF'
''' + facts_b64 + '''
FACTSEOF
base64 -d > /tmp/s4_panel.py <<'PROGEOF'
''' + prog_b64 + '''
PROGEOF
docker cp /tmp/s4_facts.json "$C":/tmp/s4_facts.json >/dev/null
docker cp /tmp/s4_panel.py  "$C":/tmp/s4_panel.py  >/dev/null
docker exec "$C" python3 /tmp/s4_panel.py /tmp/s4_facts.json
rm -f /tmp/s4_facts.json /tmp/s4_panel.py
''')


def _run(facts_b64, prog_b64):
    script = remote_script(facts_b64, prog_b64)
    tgt = "%s@%s" % (USER, HOST)
    try:
        # The script is the ONLY thing on stdin now. Bytes, never text mode: on Windows that would
        # rewrite every newline into CRLF and bash would fail on "$'\r': command not found".
        r = subprocess.run(SSH + [tgt, "bash -s"], input=script.encode("utf-8"),
                           timeout=420, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        out = r.stdout.decode("utf-8", "replace")
        if not out.strip():
            # SILENCE IS A FAILURE, and it has to say so. An empty section under a heading reads
            # as "nothing to report" when it actually means the remote script never ran.
            out = ("[!] the panel returned NOTHING. That is not 'no findings', it means the "
                   "remote script produced no output at all.")
        return r.returncode, out
    except subprocess.TimeoutExpired:
        return 1, "the panel did not answer within 7 minutes"


def parse_reviews(text):
    """Pull the per-model verdicts back out of the panel output.

    The remote script prints a line per reviewer as `  [role] model  VERDICT`. Parsing that rather
    than returning JSON keeps ONE format: what the operator reads in the log is exactly what the
    gate reasons about, so the two can never describe different runs.
    """
    import re

    out = []
    for ln in (text or "").splitlines():
        m = re.match(r"\s*\[(soldier|auditor)\]\s+(\S+)\s+(GO|NO-GO|UNSURE|no answer)", ln)
        if m:
            out.append({"role": m.group(1), "model": m.group(2),
                        "verdict": "" if m.group(3) == "no answer" else m.group(3)})
        elif out and ln.strip().startswith("! "):
            out[-1].setdefault("risks", []).append(ln.strip()[2:])
    return out


def main(extra=None, dry=False):
    print("== four-model release review ==", flush=True)
    f = facts(extra)
    rc, out = remote(json.dumps(f), dry=dry)
    print(out, flush=True)
    if rc:
        print("[!] the review did not complete. The release is unaffected: this runs after the "
              "deploy has already verified.")
    return 0  # NEVER fails the ship


if __name__ == "__main__":
    sys.exit(main(dry="--dry" in sys.argv))
