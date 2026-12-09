"""Imperium flag watcher: reads the portal's, the collector's and the backup's logs from journald and tells the operator on Discord
when something needs a look.

    python3 -I -B tools/flag_watcher.py --webhook-file /etc/imperium/discord-webhook --collector-silence-minutes 90 --backup-silence-hours 36
    python3 -I -B tools/flag_watcher.py --webhook-file /etc/imperium/discord-webhook --notify portal|collector|backup

The second form is the failure hook of the portal's, the collector's and the backup's units (OnFailure=): it posts one fixed text and exits.

A SEPARATE process from the portal, on purpose: the portal's only outbound connection must stay Steam's sign-in check, and the
Discord webhook URL is a post-only secret that only this process holds (a file only its own user can read). It posts to ONE
private channel; a webhook cannot send a literal direct message.

What it posts is fixed text, never a log line copied through, with ONE exception that is checked: the start-up FLAG lines, which
must be exactly one of the portal's four known texts (counts only: no id, no name, no position). Anything else in the log is
ignored. The same message is sent at most once an hour; a message that could not be sent is tried again every half minute. No
address, no id, no path and no URL is ever printed or logged by this tool. The connection is made directly (no proxy, no
redirects), to the host named by the checked webhook address only.
"""
import argparse, collections, http.client, json, os, queue, re, ssl, subprocess, sys, threading, time

JOURNAL = ["journalctl", "-u", "imperium", "-u", "imperium-collector", "-u", "imperium-backup", "-f", "-n", "0", "-o", "cat", "--no-pager"]
WEBHOOK = re.compile(r"https://((?:(?:canary|ptb)\.)?discord(?:app)?\.com)(/api/webhooks/[0-9]{15,25}/[A-Za-z0-9_-]{20,100})")
N = r"[0-9]{1,5}"
FLAG_TEXTS = [re.compile(p) for p in (
    r"FLAG: %s link rows? ignored: not a Steam id, a dataset file token and a status(?: \(%s of them name a usable dataset file: frozen\))?" % (N, N),
    r"FLAG: %s datasets? claimed by more than one Steam id: frozen for every claimant" % N,
    r"FLAG: %s links? marked disputed: frozen" % N,
    r"FLAG: %s Steam ids? linked to more than %s datasets: the rest are ignored" % (N, N),
)]
EVENT = re.compile(r"[0-9T:Z-]{20} event=([a-z-]+) status=([0-9]{3}) rid=[0-9a-f]{8} ref=(?:[0-9a-f]{8}|-) err=([A-Za-z-]{0,40}) ms=[0-9]+")
# The classic page's files do not match what the server expects (a half-finished checkout, converted line endings): every file of the page,
# the default entry page included, answers 500 to every signed-in player until it is put right.
PAGE_CHANGED = "the portal's default page cannot be served (its files are not what the server expects): every signed-in player gets an error; put the checkout right"
FIXED = {
    ("links-flag", "200", "Flagged"): "the link table has rows the portal froze or ignored: read the log at the last start",
    ("orphans-flag", "200", "Flagged"): "dataset files on the host that no link row names (not served): look at the datasets folder",
    ("links", "500", "StateMissing"): "the revoked list is missing: NOBODY is served until it is restored",
    ("links", "500", "StateUnreadable"): "the revoked list cannot be read or has the wrong shape: NOBODY is served until it is put right",
    ("links", "500", "LinksUnreadable"): "the link table cannot be read: NOBODY is served until it is put right",
    ("unlink", "500", "LinkRowsKept"): "the link table still holds the row of a player who deleted their data and the portal could not remove it (it tries again every hour): give the portal's user write access to the link table's folder, or run the pilot with --purge-deleted-rows; the player is refused meanwhile",
    ("sweep", "500", ""): "the background sweep is failing: revoked files may not be removed",
    ("vendored", "500", "TableRefused"): "the new page's files were refused (they do not match their list): the new page stays off until this is put right",
    ("sessions", "500", "KeyUnusable"): "the session key cannot be used: sessions are not kept across a restart",
    ("sessions", "500", "NotSaved"): "the session store cannot be written: a restart signs everyone out",
    ("sessions", "500", "StaleKept"): "the session store cannot be written or removed: an old copy is left on the host",
    ("sessions", "500", "Unreadable"): "the saved sessions cannot be read: everyone signs in again",
    ("spool", "503", "Full"): "the request spool is full: players' data requests are being dropped",
    ("spool", "503", "Failed"): "the request spool cannot be written: players' data requests are being dropped",
    ("spool", "500", "Failed"): "the request spool failed: players' data requests may be dropped",
    ("portal", "500", "PageChanged"): PAGE_CHANGED,
    ("static", "500", "PageChanged"): PAGE_CHANGED,
}
# Events that are normal now and then and need a look only when they repeat: (event, status) -> (text, lines needed, within seconds).
# The portal writes at most one "busy" line every ten seconds, so three of them mean at least twenty seconds of turning people away.
REPEATED = {
    ("busy", "503"): ("the portal is turning connections away (all places taken): look for a flood or a stuck client", 3, 300),
    ("deadline", "408"): ("many connections are being cut off for taking too long: look for a flood or a stuck client", 10, 300),
}
# Any other 500 (an unexpected failure inside a request: the log holds the error's class only, never a line worth copying): said when it
# repeats. Lines that already have a fixed text above are not counted here (they are said at once), and neither are the three that the portal
# writes as a normal part of its work: a session store whose key was replaced, a link row that changed while a player was deleting their
# data, and a dataset file that could not be removed yet (it is tried again).
ANY_500 = ("the portal keeps answering 500 (an unexpected failure inside requests): read its log", 5, 300)
QUIET_500 = {("sessions", "KeyChanged"), ("unlink", "LinkChanged"), ("unlink", "DeleteFailed")}
# systemd's own lines about the portal's unit (journalctl -u imperium shows them with the portal's own): the start limit was hit and the
# unit gave up, and an automatic restart was scheduled. The first is a backstop for the failure hook (OnFailure= starts a one-shot unit that
# can itself fail to post); the second says a portal that crashes slowly, too slowly to reach the start limit, is restarting again and again.
START_LIMIT_LINE = re.compile(r"imperium\.service: (?:Start request repeated too quickly\.|Failed with result 'start-limit-hit'\.)")
RESTART_LINE = re.compile(r"imperium\.service: Scheduled restart job, restart counter is at [0-9]{1,6}\.")
RESTARTING = ("the portal has restarted by itself several times within the hour: it is crashing slowly (a memory limit, a failing start); read its log", 3, 3600)
# The collector's log lines ("<time> collector event=<name> key=value ...") and its plain start-up refusal ("collector: <text>").
COLLECTOR_EVENT = re.compile(r"[0-9T:Z-]{20} collector event=([a-z-]+)((?: [a-z]+=[A-Za-z0-9_-]{1,40})*)")
COLLECTOR_START_REFUSED = re.compile(r"collector: [ -~]{1,300}")
BACKUP_KEPT = re.compile(r"imperium-backup: kept 20[0-9]{6}T[0-9]{6}Z")
COLLECTOR_TEXTS = {
    "key-refused": "the console refused the collector's key: no data is refreshed until the key is put right (it tries again every five minutes)",
    "start-refused": "the collector could not start: read its log (it tries again every five minutes)",
    "passes-failing": "the collector's last passes all stopped early: players' data is going stale; read its log",
    "silent": "the collector has logged no pass for a long time: players' data is going stale",
    "cut-passes": "the collector's last passes were all cut short with nothing built or refreshed while players wait: players' data is going stale; read its log (the console may be slow or keep saying slow down)",
    "spool-unreadable": "the collector cannot read a file of the portal's data requests: it keeps the file and tries again, so those requests wait; look at the spool folder's permissions",
    "spool-set-aside": "the collector gave up reading a file of the portal's data requests and set it aside in the spool folder: the requests in it were not taken in (it is removed after a day); look at the folder's permissions",
    "spool-rename-failed": "the collector cannot move a file in the spool folder: new data requests wait; give the collector's user write access to the spool folder",
    "spool-remove-failed": "the collector cannot remove a file from the spool folder (or something else stands in the file's place): look at the folder and the collector's write access to it",
    "spool-failed": "the collector had trouble with the request spool or its saved queue in its last pass: data requests may wait; read its log",
    "player-set-aside": "the collector set a player aside because building that player's data does not fit in a pass's time: it is tried again later (the console may be slow); read its log",
    "players-unavailable": "the collector could not read the console's full player list: its pass stopped early; read its log (the console may be refusing the list)",
    "state-reset": "the collector's saved queue could not be read and starts empty: players who were waiting may have to ask again; look at its work folder",
}
# (event, err, why) of a collector log line -> the key of its text in COLLECTOR_TEXTS (an empty err or why: the line has none).
COLLECTOR_FIXED = {
    ("spool", "Unreadable", ""): "spool-unreadable",
    ("spool", "Unreadable", "SetAside"): "spool-set-aside",
    ("spool", "RenameFailed", ""): "spool-rename-failed",
    ("spool", "RemoveFailed", ""): "spool-remove-failed",
    ("unbuildable", "TimeUp", ""): "player-set-aside",
    ("run-stopped", "PlayersUnavailable", ""): "players-unavailable",
    ("run-stopped", "SpoolFailed", ""): "spool-failed",
}
BACKUP_SILENT = "no nightly backup copy has been kept for a day and a half: look at the backup timer and its log"
# What the units' failure hooks post (--notify NAME); the name is checked against this table.
NOTIFY = {
    "portal": "the portal unit has failed and systemd gave up on it (it kept stopping, or it will not start): nobody can use the portal; read its log, put the cause right, then reset and start it",
    "collector": "the collector unit has failed and systemd gave up on it: read its log, then reset and start it",
    "backup": "the nightly backup failed: no new copy was kept (older copies are still pruned on schedule); read its log",
}
PASSES_IN_A_ROW = 3           # collector passes that stopped early, one after another, before it is said
CUT_PASSES_IN_A_ROW = 4       # collector passes that were cut with no progress and players waiting, one after another, before it is said
SAME_MESSAGE_EVERY = 3600     # seconds
RETRY_EVERY = 30              # seconds between tries for a message that could not be sent
MAX_PENDING = 20
SEND_TIMEOUT = 10


def message_for(line):
    """The text to post for one log line, or None. Fixed text for the structured events; a start-up FLAG text only when it is
    exactly one of the four the portal writes."""
    line = line.strip()
    if START_LIMIT_LINE.fullmatch(line):
        return NOTIFY["portal"]
    if any(p.fullmatch(line) for p in FLAG_TEXTS):
        return "portal start-up note: " + line[len("FLAG: "):]
    c = COLLECTOR_EVENT.fullmatch(line)
    if c:
        if c.group(1) == "stopped" and "err=KeyRefused" in c.group(2).split():
            return COLLECTOR_TEXTS["key-refused"]
        if c.group(1) == "state-reset":  # whatever its fields say: the queue was lost
            return COLLECTOR_TEXTS["state-reset"]
        fields = dict(f.split("=", 1) for f in c.group(2).split())
        key = COLLECTOR_FIXED.get((c.group(1), fields.get("err", ""), fields.get("why", "")))
        return COLLECTOR_TEXTS[key] if key else None
    if COLLECTOR_START_REFUSED.fullmatch(line):
        return COLLECTOR_TEXTS["start-refused"]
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
    def __init__(self, send, clock=time.time, out=None, collector_silence=0, backup_silence=0):
        """collector_silence / backup_silence: seconds without a collector pass / a kept backup copy after which it is said (0: not
        watched). The wait counts from the start of the watcher until the first such line is seen."""
        self.send, self.clock, self.out = send, clock, out if out is not None else sys.stderr
        self.last = {}      # message -> time it was last sent
        self.pending = []   # messages waiting to be sent (up to MAX_PENDING)
        self.tried = None   # when a failed send was last tried
        self.repeats = {key: collections.deque() for key in REPEATED}   # when each repeated event was seen lately
        self.stopped_early = False  # the collector's pass in progress has logged "run-stopped"
        self.passes_failing = 0     # collector passes in a row that stopped early
        self.cut = False            # the collector's pass in progress has logged "run-cut"
        self.cut_passes = 0         # collector passes in a row that were cut and made no progress while players waited
        self.any_500 = collections.deque(maxlen=ANY_500[1])   # when a 500 without a fixed text was seen lately (the last few are enough)
        self.restarts = collections.deque(maxlen=RESTARTING[1])   # when systemd scheduled an automatic restart of the portal lately
        now = clock()
        self.silence = {}   # name -> [seconds allowed, time of the last sign of life, text]
        if collector_silence:
            self.silence["collector"] = [collector_silence, now, COLLECTOR_TEXTS["silent"]]
        if backup_silence:
            self.silence["backup"] = [backup_silence, now, BACKUP_SILENT]

    def say(self, text):
        print("flag-watcher: " + text, file=self.out, flush=True)

    def handle(self, line):
        for text in self.texts_for(line):
            self.offer(text)

    def texts_for(self, line):
        """The messages one line calls for: its fixed text, and what the line changes in the counts the watcher keeps."""
        texts = []
        text = message_for(line)
        if text is not None:
            texts.append(text)
        line = line.strip()
        now = self.clock()
        c = COLLECTOR_EVENT.fullmatch(line)
        if c:
            name = c.group(1)
            if name == "run-stopped":
                self.stopped_early = True
            elif name == "run-cut":
                self.cut = True
            elif name == "run":  # one per pass, always last
                self.passes_failing = self.passes_failing + 1 if self.stopped_early else 0
                self.stopped_early = False
                # a pass that ran out of time (or of its slow-down allowance) ends normally: it is failing only when it also built and
                # refreshed nothing, got no further in the player list and players are still waiting (a pass that was cut but got work done is a backlog being worked off)
                fields = dict(f.split("=", 1) for f in c.group(2).split())
                got_nothing = all(fields.get(k, "0") == "0" for k in ("built", "refreshed", "listed"))  # "listed": player list queries answered (a long list read over several passes is progress)
                waiting = fields.get("waiting", "0") != "0"
                self.cut_passes = self.cut_passes + 1 if self.cut and got_nothing and waiting else 0
                self.cut = False
                if "collector" in self.silence:
                    self.silence["collector"][1] = now
                if self.passes_failing >= PASSES_IN_A_ROW:
                    texts.append(COLLECTOR_TEXTS["passes-failing"])
                if self.cut_passes >= CUT_PASSES_IN_A_ROW:
                    texts.append(COLLECTOR_TEXTS["cut-passes"])
        elif BACKUP_KEPT.fullmatch(line) and "backup" in self.silence:
            self.silence["backup"][1] = now
        m = EVENT.fullmatch(line)
        if m and (m.group(1), m.group(2)) in REPEATED:
            text, needed, within = REPEATED[(m.group(1), m.group(2))]
            seen = self.repeats[(m.group(1), m.group(2))]
            seen.append(now)
            while seen and now - seen[0] > within:
                seen.popleft()
            if len(seen) >= needed:
                texts.append(text)
        elif m and m.group(2) == "500" and (m.group(1), m.group(3)) not in QUIET_500 and message_for(line) is None:
            text, needed, within = ANY_500
            self.any_500.append(now)
            while self.any_500 and now - self.any_500[0] > within:
                self.any_500.popleft()
            if len(self.any_500) >= needed:
                texts.append(text)
        elif RESTART_LINE.fullmatch(line):
            text, needed, within = RESTARTING
            self.restarts.append(now)
            while self.restarts and now - self.restarts[0] > within:
                self.restarts.popleft()
            if len(self.restarts) >= needed:
                texts.append(text)
        return texts

    def offer(self, text):
        if text in self.pending:
            self.retry()
            return
        now = self.clock()
        if text in self.last and now - self.last[text] < SAME_MESSAGE_EVERY:
            return
        if len(self.pending) < MAX_PENDING:
            self.pending.append(text)
        self.flush()

    def check_silence(self):
        now = self.clock()
        for limit, seen, text in self.silence.values():
            if now - seen >= limit:
                self.offer(text)  # said again at most once an hour, like every message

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
    ticked = time.monotonic()
    while True:
        try:
            item = q.get(timeout=tick)
        except queue.Empty:
            item = None
        if item is done:
            return
        if item is not None:
            watcher.handle(item)
        if item is None or time.monotonic() - ticked >= tick:  # also while lines keep coming: a busy log must not stop the timers
            ticked = time.monotonic()
            watcher.retry()
            watcher.check_silence()


def notify(name, send, sleep=time.sleep, tries=3, wait=10):
    """The failure hook: post the fixed text for NAME (a key of NOTIFY), trying again a few times. Returns the exit status."""
    for attempt in range(tries):
        error = send(NOTIFY[name])
        if error is None:
            return 0
        print("flag-watcher: could not post (%s)" % error, file=sys.stderr, flush=True)
        if attempt + 1 < tries:
            sleep(wait)
    return 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="Post the Imperium portal's alerts to a private Discord channel (see the module text).")
    ap.add_argument("--webhook-file", required=True, help="a file holding the webhook address only; readable by this tool's user alone")
    ap.add_argument("--self-test", action="store_true", help="send one test message and exit")
    ap.add_argument("--notify", choices=sorted(NOTIFY), help="post the fixed failure text for this unit and exit (the units' OnFailure= hook)")
    ap.add_argument("--collector-silence-minutes", type=int, default=0, metavar="N",
                    help="say so when the collector has logged no pass for N minutes (0: do not watch; leave out when there is no collector)")
    ap.add_argument("--backup-silence-hours", type=int, default=0, metavar="N",
                    help="say so when no backup copy has been kept for N hours (0: do not watch)")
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
    if a.notify:
        return notify(a.notify, send)
    if a.collector_silence_minutes < 0 or a.backup_silence_hours < 0:
        sys.exit("flag-watcher: the silence limits cannot be negative")
    watcher = Watcher(send, collector_silence=a.collector_silence_minutes * 60, backup_silence=a.backup_silence_hours * 3600)
    watcher.say("watching")
    run(lines_from(JOURNAL), watcher)
    sys.exit("flag-watcher: the log stream ended")


if __name__ == "__main__":
    sys.exit(main())
