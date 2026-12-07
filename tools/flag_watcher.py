"""Imperium flag watcher: reads the portal's log from journald and tells the operator on Discord when something needs a look.

    python3 -I -B tools/flag_watcher.py --webhook-file /etc/imperium/discord-webhook

A SEPARATE process from the portal, on purpose: the portal's only outbound connection must stay Steam's sign-in check, and the
Discord webhook URL is a post-only secret that only this process holds (a file only its own user can read). It posts to ONE
private channel; a webhook cannot send a literal direct message.

What it posts is fixed text, never a log line copied through, with ONE exception that is checked: the start-up FLAG lines, which
must be exactly one of the portal's four known texts (counts only: no id, no name, no position). Anything else in the log is
ignored. The same message is sent at most once an hour; a message that could not be sent is tried again every half minute. No
address, no id, no path and no URL is ever printed or logged by this tool. The connection is made directly (no proxy, no
redirects), to the host named by the checked webhook address only.
"""
import argparse, http.client, json, os, queue, re, ssl, subprocess, sys, threading, time

JOURNAL = ["journalctl", "-u", "imperium", "-f", "-n", "0", "-o", "cat", "--no-pager"]
WEBHOOK = re.compile(r"https://((?:(?:canary|ptb)\.)?discord(?:app)?\.com)(/api/webhooks/[0-9]{15,25}/[A-Za-z0-9_-]{20,100})")
N = r"[0-9]{1,5}"
FLAG_TEXTS = [re.compile(p) for p in (
    r"FLAG: %s link rows? ignored: not a Steam id, a dataset file token and a status(?: \(%s of them name a usable dataset file: frozen\))?" % (N, N),
    r"FLAG: %s datasets? claimed by more than one Steam id: frozen for every claimant" % N,
    r"FLAG: %s links? marked disputed: frozen" % N,
    r"FLAG: %s Steam ids? linked to more than %s datasets: the rest are ignored" % (N, N),
)]
EVENT = re.compile(r"[0-9T:Z-]{20} event=([a-z-]+) status=([0-9]{3}) rid=[0-9a-f]{8} ref=(?:[0-9a-f]{8}|-) err=([A-Za-z-]{0,40}) ms=[0-9]+")
FIXED = {
    ("links-flag", "200", "Flagged"): "the link table has rows the portal froze or ignored: read the log at the last start",
    ("orphans-flag", "200", "Flagged"): "dataset files on the host that no link row names (not served): look at the datasets folder",
    ("links", "500", "StateMissing"): "the revoked list is missing: NOBODY is served until it is restored",
    ("links", "500", "StateUnreadable"): "the revoked list cannot be read or has the wrong shape: NOBODY is served until it is put right",
    ("links", "500", "LinksUnreadable"): "the link table cannot be read: NOBODY is served until it is put right",
    ("unlink", "500", "LinkRowsKept"): "the link table still holds the row of a player who deleted their data and the portal could not remove it (it tries again every hour): give the portal's user write access to the link table's folder, or run the pilot with --purge-deleted-rows; the player is refused meanwhile",
    ("sweep", "500", ""): "the background sweep is failing: revoked files may not be removed",
}
SAME_MESSAGE_EVERY = 3600     # seconds
RETRY_EVERY = 30              # seconds between tries for a message that could not be sent
MAX_PENDING = 20
SEND_TIMEOUT = 10


def message_for(line):
    """The text to post for one log line, or None. Fixed text for the structured events; a start-up FLAG text only when it is
    exactly one of the four the portal writes."""
    line = line.strip()
    if any(p.fullmatch(line) for p in FLAG_TEXTS):
        return "portal start-up note: " + line[len("FLAG: "):]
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
    """The webhook URL from its file. Raises ValueError with a message that holds neither the path nor the URL. On a POSIX system
    the file must not be readable by anyone, and by a group only when that group is this process's own."""
    try:
        if os.name == "posix":
            st = os.stat(path)
            if st.st_mode & 0o007:
                raise ValueError("the webhook file can be read by anyone: make it readable by this tool's user alone")
            if st.st_mode & 0o070 and st.st_gid != os.getegid():
                raise ValueError("the webhook file is readable by a group that is not this tool's own")
        with open(path, encoding="utf-8") as f:
            url = f.read().strip()
    except OSError:
        raise ValueError("the webhook file cannot be read")
    if not webhook_ok(url):
        raise ValueError("the webhook file does not hold a Discord webhook address")
    return url


def post(url, text):
    """Send one message. Returns None on success, or a short error class (never the address or any reply text). One direct TLS
    connection to the checked host; no proxy is used and no redirect is followed."""
    m = WEBHOOK.fullmatch(url)
    if not m:
        return "BadAddress"
    body = json.dumps({"content": "Imperium: " + text, "allowed_mentions": {"parse": []}}).encode()
    conn = http.client.HTTPSConnection(m.group(1), timeout=SEND_TIMEOUT, context=ssl.create_default_context())  # nosemgrep: python.lang.security.audit.httpsconnection-detected.httpsconnection-detected  (default context: certificate and host name checked)
    try:
        conn.request("POST", m.group(2), body, {"Content-Type": "application/json", "User-Agent": "imperium-flag-watcher/1"})
        status = conn.getresponse().status
        return None if 200 <= status < 300 else "Http%d" % status
    except Exception as e:
        return re.sub(r"[^A-Za-z]", "", type(e).__name__)[:40] or "Error"
    finally:
        conn.close()


class Watcher:
    def __init__(self, send, clock=time.time, out=None):
        self.send, self.clock, self.out = send, clock, out if out is not None else sys.stderr
        self.last = {}      # message -> time it was last sent
        self.pending = []   # messages waiting to be sent (up to MAX_PENDING)
        self.tried = None   # when a failed send was last tried

    def say(self, text):
        print("flag-watcher: " + text, file=self.out, flush=True)

    def handle(self, line):
        text = message_for(line)
        if text is None:
            return
        if text in self.pending:
            self.retry()
            return
        now = self.clock()
        if text in self.last and now - self.last[text] < SAME_MESSAGE_EVERY:
            return
        if len(self.pending) < MAX_PENDING:
            self.pending.append(text)
        self.flush()

    def retry(self):
        """Called often (about every second at most): try again a message that failed, at most every RETRY_EVERY seconds."""
        if self.pending and (self.tried is None or self.clock() - self.tried >= RETRY_EVERY):
            self.flush()

    def flush(self):
        while self.pending:
            error = self.send(self.pending[0])
            if error:
                self.tried = self.clock()
                self.say("could not post (%s); will try again" % error)
                return
            self.last[self.pending.pop(0)] = self.clock()
        self.tried = None


def lines_from(command):
    """Lines of a command's output as they arrive; ends when the command does."""
    proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        for raw in proc.stdout:
            yield raw.decode("utf-8", "replace")
    finally:
        proc.terminate()


def run(lines, watcher, tick=1.0):
    """Feed lines to the watcher while also retrying failed sends on a timer: a reader thread fills a queue, so a quiet log does
    not stop the retries. Returns when the line source ends."""
    q = queue.Queue()
    done = object()

    def read():
        try:
            for line in lines:
                q.put(line)
        finally:
            q.put(done)
    threading.Thread(target=read, daemon=True).start()
    while True:
        try:
            item = q.get(timeout=tick)
        except queue.Empty:
            watcher.retry()
            continue
        if item is done:
            return
        watcher.handle(item)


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
    run(lines_from(JOURNAL), watcher)
    sys.exit("flag-watcher: the log stream ended")


if __name__ == "__main__":
    main()
