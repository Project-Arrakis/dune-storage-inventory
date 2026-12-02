"""Imperium flag watcher: reads the portal's log from journald and tells the operator on Discord when something needs a look.

    python3 -I -B tools/flag_watcher.py --webhook-file /etc/imperium/discord-webhook

A SEPARATE process from the portal, on purpose: the portal's only outbound connection must stay Steam's sign-in check, and the
Discord webhook URL is a post-only secret that only this process holds (a file only its own user can read). It posts to ONE
private channel; a webhook cannot send a literal direct message.

What it posts is fixed text, never a log line copied through, with ONE exception that is checked: the start-up FLAG lines
(counts only, no id, no name, no position), which must match a strict pattern and hold no run of ten or more digits. Anything
else in the log is ignored. The same message is sent at most once an hour. No address, no id, no path and no URL is ever
printed or logged by this tool.
"""
import argparse, json, os, re, subprocess, sys, time, urllib.error, urllib.request

JOURNAL = ["journalctl", "-u", "imperium", "-f", "-n", "0", "-o", "cat", "--no-pager"]
WEBHOOK = re.compile(r"https://(?:(?:canary|ptb)\.)?discord(?:app)?\.com/api/webhooks/[0-9]{15,25}/[A-Za-z0-9_-]{20,100}")
FLAG_TEXT = re.compile(r"FLAG: ([A-Za-z0-9 ,.:;()%/_=+'-]{1,300})")
LONG_DIGITS = re.compile(r"[0-9]{10,}")  # an id-shaped number: never posted, whatever else matched
EVENT = re.compile(r"[0-9T:Z-]{20} event=([a-z-]+) status=([0-9]{3}) rid=[0-9a-f]{8} ref=(?:[0-9a-f]{8}|-) err=([A-Za-z-]{0,40}) ms=[0-9]+")
FIXED = {
    ("links-flag", "200", "Flagged"): "the link table has rows the portal froze or ignored: read the log at the last start",
    ("orphans-flag", "200", "Flagged"): "dataset files on the host that no link row names (not served): look at the datasets folder",
    ("links", "500", "StateMissing"): "the revoked list is missing: NOBODY is served until it is restored",
    ("links", "500", "StateUnreadable"): "the revoked list cannot be read or has the wrong shape: NOBODY is served until it is put right",
    ("links", "500", "LinksUnreadable"): "the link table cannot be read: NOBODY is served until it is put right",
    ("sweep", "500", ""): "the background sweep is failing: revoked files may not be removed",
}
SAME_MESSAGE_EVERY = 3600     # seconds
MAX_PENDING = 20
SEND_TIMEOUT = 10


def message_for(line):
    """The text to post for one log line, or None. Fixed text for the structured events; the start-up FLAG text only when it is
    plainly counts."""
    line = line.strip()
    m = FLAG_TEXT.fullmatch(line)
    if m:
        return None if LONG_DIGITS.search(m.group(1)) else "portal start-up note: " + m.group(1)
    m = EVENT.fullmatch(line)
    if not m:
        return None
    event, status, err = m.groups()
    if event == "sweep":
        err = ""
    return FIXED.get((event, status, err))


def webhook_ok(url):
    return bool(WEBHOOK.fullmatch(url or ""))


def read_webhook(path):
    """The webhook URL from its file. Raises ValueError with a message that holds neither the path nor the URL."""
    try:
        if os.name == "posix" and os.stat(path).st_mode & 0o007:
            raise ValueError("the webhook file can be read by anyone: make it readable by this tool's user alone")
        with open(path, encoding="utf-8") as f:
            url = f.read().strip()
    except OSError:
        raise ValueError("the webhook file cannot be read")
    if not webhook_ok(url):
        raise ValueError("the webhook file does not hold a Discord webhook address")
    return url


def post(url, text):
    """Send one message. Returns None on success, or a short error class (never the address or any reply text)."""
    body = json.dumps({"content": "Imperium: " + text, "allowed_mentions": {"parse": []}}).encode()
    request = urllib.request.Request(url, body, {"Content-Type": "application/json", "User-Agent": "imperium-flag-watcher/1"})
    try:
        with urllib.request.urlopen(request, timeout=SEND_TIMEOUT) as r:
            r.read(1)
        return None
    except urllib.error.HTTPError as e:
        return "Http%d" % e.code
    except Exception as e:
        return re.sub(r"[^A-Za-z]", "", type(e).__name__)[:40] or "Error"


class Watcher:
    def __init__(self, send, clock=time.time, out=None):
        self.send, self.clock, self.out = send, clock, out if out is not None else sys.stderr
        self.last = {}      # message -> time it was last sent
        self.pending = []   # messages waiting to be sent (a send that failed is tried again, up to MAX_PENDING)

    def say(self, text):
        print("flag-watcher: " + text, file=self.out, flush=True)

    def handle(self, line):
        text = message_for(line)
        if text is None or text in self.pending:
            return
        now = self.clock()
        if text in self.last and now - self.last[text] < SAME_MESSAGE_EVERY:
            return
        if len(self.pending) < MAX_PENDING:
            self.pending.append(text)
        self.flush()

    def flush(self):
        while self.pending:
            error = self.send(self.pending[0])
            if error:
                self.say("could not post (%s); will try again" % error)
                return
            self.last[self.pending.pop(0)] = self.clock()


def lines_from(command):
    """Lines of a command's output as they arrive; ends when the command does."""
    proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="replace")
    try:
        for line in proc.stdout:
            yield line
    finally:
        proc.terminate()


def main(argv=None):
    ap = argparse.ArgumentParser(description="Post the Imperium portal's alerts to a private Discord channel (see the module text).")
    ap.add_argument("--webhook-file", required=True, help="a file holding the webhook address only; readable by this tool's user alone")
    ap.add_argument("--self-test", action="store_true", help="send one test message and exit")
    a = ap.parse_args(argv)
    try:
        url = read_webhook(a.webhook_file)
    except ValueError as e:
        sys.exit("flag-watcher: " + str(e))
    send = lambda text: post(url, text)  # noqa: E731
    if a.self_test:
        error = send("watcher test: if you can read this, alerts reach this channel")
        print("sent" if error is None else "not sent (%s)" % error)
        return 0 if error is None else 1
    watcher = Watcher(send)
    watcher.say("watching")
    for line in lines_from(JOURNAL):
        watcher.handle(line)
    sys.exit("flag-watcher: the log stream ended")


if __name__ == "__main__":
    main()
