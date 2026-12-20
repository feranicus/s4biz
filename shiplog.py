"""
shiplog.py -- every ship leaves its whole console log behind, and it is SENT. BUILDING BLOCK of ship.py.

    python ship.py            records itself through this, always
    python ship.py --no-send  records, but does not mail or Telegram the log

WHY. The operator was copy-pasting 800 lines out of PowerShell after every ship so that somebody
could read what happened. The log is the evidence; it should not depend on a clipboard.

HOW. ship.py re-runs itself as a child with its output on a pipe, and this file copies every byte
to the console AND to the log. A re-run, not sys.stdout patching, because ship.py's steps are
SUBPROCESSES (pytest, node gates, ssh, docker build) that write to the file descriptor directly,
and a Python-level tee would record ship.py's own prints and miss everything that matters.
Chunks, not lines: a prompt without a newline must still reach the console while it waits.

WHERE IT GOES.
    release-logs/<YYYY-mm-dd_HHMMSS>_<sha>_<STATUS>.log   (gitignored: it names hosts and paths)
    release-logs/latest.log                               (the same bytes)
    feranicus@s4biz.io (attached) and Telegram (as a document), from the PRODUCTION s4biz-web
    container, because the Gmail and Telegram credentials live there and never on this machine.
    One ssh session; the log travels base64 inside the script, nothing else on stdin.

IT CANNOT FAIL A SHIP. The exit code returned is the ship's own. A delivery failure is printed and
recorded in the local log; the file on disk is the copy that always survives.
"""
import base64
import datetime
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(HERE, "release-logs")
RECIPIENT = "feranicus@s4biz.io"
CHILD_ENV = "S4_SHIPLOG_CHILD"
KEEP = 60                       # local logs kept; older ones are pruned
MAX_SEND = 4 * 1024 * 1024      # bytes sent; a longer log is sent as its LAST 4 MB

STATUS = {0: "OK", 1: "FAILED", 2: "HALTED", 130: "INTERRUPTED"}

# The log leaves this machine, so anything shaped like a credential is masked first. ship.py is
# not supposed to print one; this is the second line of defence, not the first.
_REDACT = [
    (re.compile(r"\b\d{6,12}:[A-Za-z0-9_-]{30,}\b"), "[telegram-token]"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{12,}"), r"\1[redacted]"),
    # An ENV-STYLE assignment only (UPPER_CASE=value), so "92 passed" or "key: value" prose in a
    # gate's output is never mangled.
    (re.compile(r"\b([A-Z][A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|_B64)[A-Z0-9_]*\s*=\s*)"
                r"(?!\[redacted\])\S{6,}"), r"\1[redacted]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"), "[redacted]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"), "[redacted]"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
     "[private key redacted]"),
]


def redact(text):
    for rx, rep in _REDACT:
        text = rx.sub(rep, text)
    return text


def status_of(rc):
    return STATUS.get(rc, "EXIT%d" % rc)


def _sha():
    try:
        r = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=HERE, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=20)
        return (r.stdout or "").strip() or "nosha"
    except Exception:
        return "nosha"


def _console(b):
    """Write raw bytes to the console. Never raises: a console that cannot render a character
    must not stop a deploy halfway."""
    try:
        sys.stdout.buffer.write(b)
        sys.stdout.buffer.flush()
    except Exception:
        try:
            sys.stdout.write(b.decode("utf-8", "replace"))
            sys.stdout.flush()
        except Exception:
            pass


def tee(cmd, env=None):
    """Run cmd, stream every byte to the console, return (rc, captured bytes)."""
    buf = bytearray()
    proc = subprocess.Popen(cmd, cwd=HERE, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, bufsize=0)
    try:
        while True:
            chunk = proc.stdout.read(65536)
            if not chunk:
                break
            buf += chunk
            _console(chunk)
        rc = proc.wait()
    except KeyboardInterrupt:
        # The child shares the console and got the same Ctrl+C. Let it finish its own handling,
        # then keep whatever it printed: an interrupted ship is the one whose log matters most.
        try:
            rest = proc.communicate(timeout=30)[0] or b""
            buf += rest
            _console(rest)
        except Exception:
            proc.kill()
        rc = 130
    return rc, bytes(buf)


def save(text, status, sha, stamp=None):
    """Write the log and latest.log. Returns the path."""
    os.makedirs(LOG_DIR, exist_ok=True)
    stamp = stamp or datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    path = os.path.join(LOG_DIR, "%s_%s_%s.log" % (stamp, sha, status))
    data = text.encode("utf-8")
    for p in (path, os.path.join(LOG_DIR, "latest.log")):
        tmp = p + ".tmp"
        with open(tmp, "wb") as fh:          # bytes: the log is hashed and diffed by humans later
            fh.write(data)
        os.replace(tmp, p)
    prune()
    return path


def prune(keep=KEEP):
    try:
        logs = sorted(f for f in os.listdir(LOG_DIR) if f.endswith(".log") and f != "latest.log")
        for f in logs[:-keep] if len(logs) > keep else []:
            try:
                os.remove(os.path.join(LOG_DIR, f))
            except OSError:
                pass
    except OSError:
        pass


def summary(text, n=30):
    """The part a phone screen should show: the SUMMARY block if the ship got that far, otherwise
    the last lines, which is where a halt explains itself."""
    i = text.rfind("  SUMMARY")
    tail = text[i:] if i >= 0 else text
    lines = [l.rstrip() for l in tail.splitlines() if l.strip() and not set(l.strip()) <= set("=")]
    return "\n".join(lines[-n:])


PROGRAM = r'''import json, sys, base64
sys.path.insert(0, "/app")
from app import notify
meta = json.load(open(sys.argv[1], encoding="utf-8"))
log = open(sys.argv[2], "rb").read()
name, subject, body, to = meta["name"], meta["subject"], meta["body"], meta["to"]

mail = "not configured"
sess = notify._service()
if sess is not None:
    try:
        from email.mime.multipart import MIMEMultipart
        from email.mime.text import MIMEText
        from email.mime.application import MIMEApplication
        m = MIMEMultipart()
        m["To"], m["From"], m["Subject"] = to, notify.GMAIL_SENDER, subject
        m.attach(MIMEText(body, "plain", "utf-8"))
        a = MIMEApplication(log, Name=name)
        a["Content-Disposition"] = 'attachment; filename="%s"' % name
        m.attach(a)
        r = sess.post("https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                      json={"raw": base64.urlsafe_b64encode(m.as_bytes()).decode()}, timeout=60)
        mail = "sent" if 200 <= r.status_code < 300 else "HTTP %s %s" % (r.status_code, r.text[:200])
    except Exception as e:
        mail = "failed %r" % (e,)

tg = "not configured"
if notify.BOT_TOKEN and notify.ALERT_TG_CHAT:
    try:
        import requests
        r = requests.post("https://api.telegram.org/bot%s/sendDocument" % notify.BOT_TOKEN,
                          data={"chat_id": notify.ALERT_TG_CHAT, "caption": body[:1000]},
                          files={"document": (name, log, "text/plain")}, timeout=60)
        tg = "sent" if 200 <= r.status_code < 300 else "HTTP %s %s" % (r.status_code, r.text[:200])
    except Exception as e:
        tg = "failed %s" % type(e).__name__
print("SHIPLOG mail=%s | telegram=%s" % (mail, tg))
'''


def remote_script(meta_b64, log_b64, prog_b64):
    """The bash run on the droplet. Every payload travels base64 inside the script and is handed
    over BY PATH, because `bash -s` reads its script from stdin and nothing else may."""
    return ('''set -e
C=s4biz-web
docker inspect -f . "$C" >/dev/null 2>&1 || { echo "SHIPLOG no $C container on this host"; exit 1; }
base64 -d > /tmp/s4_shiplog_meta.json <<'METAEOF'
''' + meta_b64 + '''
METAEOF
base64 -d > /tmp/s4_shiplog.log <<'LOGEOF'
''' + log_b64 + '''
LOGEOF
base64 -d > /tmp/s4_shiplog.py <<'PROGEOF'
''' + prog_b64 + '''
PROGEOF
for f in s4_shiplog_meta.json s4_shiplog.log s4_shiplog.py; do docker cp /tmp/$f "$C":/tmp/$f >/dev/null; done
docker exec "$C" python3 /tmp/s4_shiplog.py /tmp/s4_shiplog_meta.json /tmp/s4_shiplog.log || true
docker exec "$C" rm -f /tmp/s4_shiplog_meta.json /tmp/s4_shiplog.log /tmp/s4_shiplog.py || true
rm -f /tmp/s4_shiplog_meta.json /tmp/s4_shiplog.log /tmp/s4_shiplog.py
''')


def _b64(b):
    # Wrapped at 76 columns so no heredoc line is absurdly long.
    s = base64.b64encode(b).decode("ascii")
    return "\n".join(s[i:i + 76] for i in range(0, len(s), 76))


def send(path, status, sha, text, seconds):
    """Mail and Telegram the log through the production container. Returns a one-line result."""
    import quorum   # ONE HOME for the ssh invocation, the host and the identity

    data = open(path, "rb").read()
    if len(data) > MAX_SEND:
        data = b"[... first %d bytes cut, full log in release-logs ...]\n" % (len(data) - MAX_SEND) \
            + data[-MAX_SEND:]
    name = os.path.basename(path)
    body = "s4biz.io ship %s  %s  (%ds)\n\n%s\n\nFull log attached: %s" % (
        status, sha, seconds, summary(text), name)
    meta = {"name": name, "to": RECIPIENT, "body": body,
            "subject": "s4biz.io ship %s %s %s" % (status, sha, name[:17])}
    script = remote_script(_b64(json.dumps(meta).encode("utf-8")), _b64(data),
                           _b64(PROGRAM.encode("utf-8")))
    try:
        r = subprocess.run(quorum.SSH + ["%s@%s" % (quorum.USER, quorum.HOST), "bash -s"],
                           input=script.encode("utf-8"), timeout=180,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        out = r.stdout.decode("utf-8", "replace")
        line = [l for l in out.splitlines() if l.startswith("SHIPLOG")]
        if line:
            return line[-1][len("SHIPLOG "):]
        return "no answer from the droplet (ssh rc=%d): %s" % (r.returncode, out.strip()[-300:])
    except subprocess.TimeoutExpired:
        return "the droplet did not answer within 3 minutes"
    except Exception as e:
        return "could not reach the droplet: %r" % (e,)


def wrap(script_path, argv):
    """Run ship.py as a recorded child. Returns the ship's own exit code."""
    no_send = "--no-send" in argv
    args = [a for a in argv if a != "--no-send"]
    env = dict(os.environ, **{CHILD_ENV: "1", "PYTHONUNBUFFERED": "1",
                              "PYTHONIOENCODING": "utf-8"})
    t0 = time.time()
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    rc, raw = tee([sys.executable, script_path] + args, env=env)
    secs = int(time.time() - t0)
    status, sha = status_of(rc), _sha()
    header = "s4biz.io ship  %s  %s  rc=%d  %ds  python ship.py %s\n%s\n" % (
        stamp, sha, rc, secs, " ".join(argv), "-" * 74)
    text = redact(header + raw.decode("utf-8", "replace").replace("\r\n", "\n"))
    try:
        path = save(text, status, sha, stamp)
    except Exception as e:
        _console(("\n[!] could not save the ship log: %r\n" % (e,)).encode("utf-8"))
        return rc
    _console(("\nlog: %s\n" % path).encode("utf-8"))

    if no_send:
        result = "not sent (--no-send)"
    elif os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"):
        result = "not sent (CI run: no droplet access, and nobody to read it)"
    else:
        _console(("sending the log to %s and Telegram ...\n" % RECIPIENT).encode("utf-8"))
        result = send(path, status, sha, text, secs)
    _console(("  %s\n" % result).encode("utf-8"))
    for p in (path, os.path.join(LOG_DIR, "latest.log")):
        try:
            with open(p, "ab") as fh:
                fh.write(("\ndelivery: %s\n" % result).encode("utf-8"))
        except OSError:
            pass
    return rc


if __name__ == "__main__":
    sys.exit("shiplog.py is a building block. Run: python ship.py")
