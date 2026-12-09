#!/usr/bin/env python3
"""The request spool between the hosted portal and the collector (issue 58). Standard library only: no console code, no key.

The portal APPENDS one small line when a signed-in player has no data. The collector (tools/hosted_collector.py) READS the
lines and builds that player's dataset. The portal never reads the spool and the collector never trusts a line.

  <spool folder>/requests.jsonl      what the portal appends to (a line is {"v":1,"t":<unix seconds>,"s":"<17 digits>"})
  <spool folder>/requests.work       what the collector renames it to before reading (so a new line goes to a new file; the collector keeps the asks in its saved queue before it moves this one on, and an ask read twice is one ask)
  <spool folder>/requests.held-<N>   the same file once its first N bytes are in the collector's saved queue. The collector keeps it for one more pass and reads
                                     what was written after byte N before it deletes it, so an append that was under way when the file was renamed is not lost
  <spool folder>/requests.unreadable a held file that could not be read for several passes in a row, set aside by the collector for the operator to look at (one file; a newer one replaces it; removed once it was last written more than MAX_AGE ago); nothing reads it again

A line holds only a Steam id of the 17-digit shape, a time and a version number: nothing in it is ever used as a path, a
command or a name. The file is bounded (MAX_BYTES): when it is full the portal drops the request and the player asks again by
signing in again. An append is one write in append mode, so lines from two threads never mix.
"""
import json, os, re, stat

FILE = "requests.jsonl"
WORK = "requests.work"
HELD = "requests.held-"      # + the number of bytes of the file that are already in the collector's saved queue
UNREADABLE = "requests.unreadable"  # a held file the collector could not read for several passes: kept here for the operator, never read again
HELD_NAME = re.compile(re.escape(HELD) + r"([0-9]{1,9})")
STEAM_ID = re.compile(r"7656119[0-9]{10}")  # the shape of a 17-digit Steam id: the same shape every other tool checks
MAX_BYTES = 64 * 1024        # the spool file never grows past this (about 1300 requests)
MAX_LINE = 200               # a line longer than this is not ours
MAX_READ = 256 * 1024        # the collector reads at most this much of a spool file
MAX_AGE = 24 * 3600          # a request older than this is stale
FUTURE = 300                 # a request this far ahead of the clock is not believed
KEYS = {"v", "t", "s"}


def line_for(steam_id, now):
    """The bytes of one request line, or raise ValueError when the Steam id is not exactly the 17-digit shape."""
    if not isinstance(steam_id, str) or STEAM_ID.fullmatch(steam_id) is None:
        raise ValueError("not a Steam id")
    return ('{"v":1,"t":%d,"s":"%s"}\n' % (int(now), steam_id)).encode("ascii")


def append(folder, steam_id, now):
    """Append one request. Returns "ok", "full" (the file is at its bound) or "error". Never raises. The path is the operator's
    folder plus a fixed file name; a link in its place is refused (O_NOFOLLOW) and only a plain file is written."""
    try:
        data = line_for(steam_id, now)
        flags = (os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
             | getattr(os, "O_NONBLOCK", 0))  # a pipe put in the file's place must fail the open, never block the portal
        fd = os.open(os.path.join(folder, FILE), flags, 0o660)
    except (OSError, ValueError):
        return "error"
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return "error"
        if hasattr(os, "fchmod"):
            try:
                os.fchmod(fd, 0o660)  # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions  (owner and group only, no access for others: the collector's user reads it through the group, whatever the portal's umask is)
            except OSError:
                pass
        if info.st_size + len(data) > MAX_BYTES:
            return "full"
        return "ok" if os.write(fd, data) == len(data) else "error"
    except OSError:
        return "error"
    finally:
        os.close(fd)


def held_name(taken):
    """The name the work file gets once its first `taken` bytes are in the collector's saved queue."""
    return HELD + str(int(taken))


def held_offset(name):
    """How many bytes of a file of that name are already in the collector's queue, or None when the name is not a held file's."""
    found = HELD_NAME.fullmatch(name)
    return int(found.group(1)) if found else None


def parse_line(raw, now):
    """The Steam id a request line asks for, or None when the line is anything but exactly what the portal writes."""
    ask = parse_ask(raw, now)
    return ask[0] if ask else None


def parse_ask(raw, now):
    """(Steam id, the time the portal wrote the line) of a request line, or None when the line is anything but exactly what the
    portal writes."""
    if not isinstance(raw, bytes) or len(raw) > MAX_LINE:
        return None
    try:
        value = json.loads(raw.decode("ascii"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(value, dict) or set(value) != KEYS:
        return None
    version, at, sid = value["v"], value["t"], value["s"]
    if type(version) is not int or version != 1 or type(at) is not int or not now - MAX_AGE <= at <= now + FUTURE:
        return None
    if not isinstance(sid, str) or STEAM_ID.fullmatch(sid) is None:
        return None
    return sid, at


def read_requests(path, now):
    """(Steam ids in file order, how many lines were refused) from a spool file the collector owns."""
    asks, refused = read_asks(path, now)
    return [sid for sid, _ in asks], refused


def read_asks(path, now, start=0):
    """([(Steam id, time written)] in file order, how many lines were refused) from a spool file the collector owns, from byte `start` on (a
    held file's first bytes are already queued). A link or anything that is not a plain file is refused whole. Reads at most MAX_READ bytes;
    the rest counts as refused."""
    flags = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
             | getattr(os, "O_NONBLOCK", 0))  # a pipe put in the file's place opens at once and is then refused, never waited on
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return [], 1
        if start > 0:
            os.lseek(fd, start, os.SEEK_SET)
        chunks, size = [], 0
        while size <= MAX_READ:
            part = os.read(fd, 65536)
            if not part:
                break
            chunks.append(part)
            size += len(part)
    finally:
        os.close(fd)
    data = b"".join(chunks)
    cut = len(data) > MAX_READ
    lines = data[:MAX_READ].split(b"\n")
    asks, refused = [], (1 if cut else 0)
    for n, raw in enumerate(lines):
        if not raw and n == len(lines) - 1:
            continue  # the end of the last line
        ask = parse_ask(raw, now)
        if ask is None:
            refused += 1
        else:
            asks.append(ask)
    return asks, refused
