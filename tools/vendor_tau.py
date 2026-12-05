#!/usr/bin/env python3
"""Vendor the editor's page code into portal/vendor/, and check that it has not drifted.

  python tools/vendor_tau.py vendor --tau <editor checkout or worktree> --pin <40-hex commit> [--placeholder]
  python tools/vendor_tau.py check [--base <git ref>]

The hosted portal runs the editor's own page code, read-only, instead of a hand-built copy of it. That code is copied here at ONE
commit (the pin) and is never edited here: a change goes to the editor first, then the pin moves.

`vendor` reads the files from the editor's git objects at the pin (never from a working tree, so no line-ending conversion and no
local edit can get in), sorts every file under the three source folders by the rules in portal/vendor/vendor.json (a file no rule
names stops the run, so a new upstream file is always a decision), checks that the design folder equals the design tag it names,
and writes, with nothing else changed:
  portal/vendor/tau/      <- internal/web/static/   (page scripts, styles, the pictures the hosted-use notice offers)
  portal/vendor/design/   <- design/                (the design module's styles, icons, typeface, licence and provenance)
  portal/vendor/notices/  <- the editor's licence and notices (they travel with the copy)
  portal/vendor/PIN       <- the pin, one line
  portal/vendor/MANIFEST.json <- every file with its size, SHA-256, git blob id and source path, the pin, the design tag, and what was
                                 left out and why
Re-pinning is the same command with a new --pin; the whole of portal/vendor/{tau,design,notices} is rebuilt.

`check` is the drift check (CI runs it, the tests run it). It fails when a vendored file differs from the manifest in size or hash,
when a file is missing or extra, when PIN and the manifest name different commits, when the pin is not marked as a placeholder yet
the editor's hosted-use notice is missing from the copy, or when a vendored picture is not one the copied notice offers. With --base
it also fails when a vendored file changed against that git ref while the pin did not move (an edit made here instead of upstream).
"""
import argparse, fnmatch, hashlib, json, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
VENDOR = os.path.join(ROOT, "portal", "vendor")
TREES = ("tau", "design", "notices")  # the folders under portal/vendor/ that hold vendored files; nothing else there is vendored
SCHEMA = 1
HEX40 = re.compile(r"^[0-9a-f]{40}$")
PICTURE_EXT = (".png", ".webp", ".jpg", ".jpeg", ".gif", ".ico", ".avif")  # a picture needs a line in the copied hosted-use notice
NOTICE_ART = "notices/tau-art-notice.md"  # where the editor's art notice sits in the copy (see vendor.json)
NOTICE_SECTION = "## Read-only hosted use"
ENTRY = re.compile(r"^- `internal/web/static/([^`]+)`[^:\n]*:\s*\*\*(Offered|Not offered)[^*]*\*\*(.*)$")


class Fail(Exception):
    pass


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def git(repo, *args, data=False):
    r = subprocess.run(["git", "-C", repo, "-c", "core.autocrlf=false"] + list(args), capture_output=True)
    if r.returncode != 0:
        raise Fail("git %s failed: %s" % (" ".join(args), r.stderr.decode("utf-8", "replace").strip()))
    return r.stdout if data else r.stdout.decode("utf-8", "replace").strip()


# --- rules -------------------------------------------------------------------------------------------------------------

def load_config(vendor=VENDOR):
    with open(os.path.join(vendor, "vendor.json"), encoding="utf-8") as f:
        return json.load(f)


def rule_matches(rule, rel):
    """A rule names a file by `path` (exact), `prefix` (everything below a folder) or `dir` (the files directly in a folder)."""
    if "path" in rule:
        return rel == rule["path"]
    if "prefix" in rule:
        return rel.startswith(rule["prefix"])
    if "dir" in rule:
        return rel.startswith(rule["dir"]) and "/" not in rel[len(rule["dir"]):]
    if "glob" in rule:
        return fnmatch.fnmatchcase(rel, rule["glob"]) and "/" not in rel
    raise Fail("rule without path, prefix, dir or glob: %r" % (rule,))


def classify(config, tree, files):
    """files: {relative path: (git blob id, size)} below the tree's source folder. Returns (included, excluded, unclassified).
    The first rule that matches a file decides it; a rule may be optional (no file matching it is fine)."""
    rules = config["trees"][tree]["rules"]
    included, excluded, unclassified = {}, {}, []
    for rel in sorted(files):
        for rule in rules:
            if rule_matches(rule, rel):
                if rule["action"] == "include":
                    included[rel] = files[rel]
                else:
                    excluded.setdefault(rule["why"], []).append((rel, files[rel][1]))
                break
        else:
            unclassified.append(rel)
    return included, excluded, unclassified


# --- reading the editor's git objects -----------------------------------------------------------------------------------

def list_tree(repo, pin, spec):
    """{path relative to `spec`: (blob id, size)} for the regular files at the pin: `spec` is a folder (every file below it) or one file.
    A link or a submodule stops the run. Returns {} when `spec` is not in the commit."""
    out = git(repo, "ls-tree", "-r", "-z", "--long", pin, "--", spec, data=True)
    files = {}
    for rec in out.split(b"\x00"):
        if not rec:
            continue
        meta, path = rec.split(bytes([9]), 1)
        mode, kind, blob, size = meta.decode().split()
        path = path.decode("utf-8")
        if kind != "blob" or mode not in ("100644", "100755"):
            raise Fail("%s is not a regular file (mode %s, %s): links and submodules are never vendored" % (path, mode, kind))
        files[path[len(spec) + 1:] if path != spec else path] = (blob, int(size))
    return files


def read_blobs(repo, blobs):
    """Read blobs through one `git cat-file --batch` and return {blob id: bytes}. Bytes are the stored ones, never converted."""
    p = subprocess.Popen(["git", "-C", repo, "-c", "core.autocrlf=false", "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    out = {}
    try:
        for b in blobs:
            p.stdin.write(b.encode() + b"\n")
            p.stdin.flush()
            head = p.stdout.readline().split()
            if len(head) != 3 or head[1] != b"blob":
                raise Fail("cannot read object %s" % b)
            size = int(head[2])
            data = p.stdout.read(size)
            p.stdout.read(1)
            if len(data) != size:
                raise Fail("short read of %s" % b)
            out[b] = data
    finally:
        p.stdin.close()
        p.stdout.close()
        p.wait()
    return out


def design_tag_check(repo, pin, design_files):
    """The design folder at the pin must equal the tree of the design tag its VERSION file names. Mandatory. Returns the manifest record."""
    version_blob = design_files.get("VERSION")
    if not version_blob:
        raise Fail("design/VERSION is not in the pinned commit")
    version = read_blobs(repo, [version_blob[0]])[version_blob[0]].decode().strip()
    tag = "design/" + version
    try:
        tag_commit = git(repo, "rev-parse", "--verify", "refs/tags/%s^{commit}" % tag)
    except Fail:
        raise Fail("the design tag %s (named by design/VERSION) does not exist in the editor repository: fetch its tags, or the pin is not releasable" % tag)
    tag_tree, pin_tree = git(repo, "rev-parse", "%s:design" % tag_commit), git(repo, "rev-parse", "%s:design" % pin)
    if tag_tree != pin_tree:
        raise Fail("the design folder at the pin differs from the design tag %s (tree %s against %s)" % (tag, tag_tree, pin_tree))
    return {"designTag": tag, "designTagCommit": tag_commit, "designTree": pin_tree}


# --- vendor -------------------------------------------------------------------------------------------------------------

def dumps_manifest(m):
    """Stable text: header keys sorted, one file per line, LF, a final newline. The same input always gives the same bytes."""
    head = {k: v for k, v in m.items() if k != "files"}
    lines = ["{"]
    for k in sorted(head):
        lines.append("  %s: %s," % (json.dumps(k), json.dumps(head[k], sort_keys=True)))
    lines.append('  "files": [')
    rows = ["    " + json.dumps(f, sort_keys=True) for f in m["files"]]
    lines.append(",\n".join(rows))
    lines.append("  ]")
    lines.append("}")
    return "\n".join(lines) + "\n"


def vendor(tau, pin, placeholder, vendor_dir=VENDOR):
    if not HEX40.match(pin):
        raise Fail("--pin must be the full 40-character commit id (lower case hex): a branch or a short id can move or be ambiguous")
    if git(tau, "rev-parse", "--verify", pin + "^{commit}") != pin:
        raise Fail("%s is not a commit of the editor repository at %s" % (pin, tau))
    config = load_config(vendor_dir)
    left_out, records, design_files = [], [], {}
    for tree in TREES:
        spec = config["trees"][tree]
        if "folder" in spec:  # a whole source folder, sorted by the rules
            files = list_tree(tau, pin, spec["folder"])
            if not files:
                raise Fail("%s is not in the pinned commit" % spec["folder"])
            included, excluded, unclassified = classify(config, tree, {r: v for r, v in files.items()})
            if unclassified:
                more = " ... and %d more" % (len(unclassified) - 40) if len(unclassified) > 40 else ""
                raise Fail("these files at the pin are in no rule of portal/vendor/vendor.json (%s): decide for each whether it is vendored: %s%s"
                           % (tree, ", ".join(unclassified[:40]), more))
            for why, items in excluded.items():
                left_out.append({"tree": tree, "why": why, "files": len(items), "bytes": sum(s for _, s in items), "examples": [r for r, _ in items[:3]]})
            for rel, (blob, size) in included.items():
                records.append((tree, rel, blob, size, spec["folder"] + "/" + rel))
            if tree == "design":
                design_files = {r: v for r, v in files.items()}
        else:  # single files named one by one (licence, notices); an optional one may be missing at a pin
            for f in spec["files"]:
                got = list_tree(tau, pin, f["from"])
                if not got:
                    if f.get("optional"):
                        continue
                    raise Fail("%s is not in the pinned commit" % f["from"])
                blob, size = got[f["from"]]
                records.append((tree, f["as"], blob, size, f["from"]))
    tag = design_tag_check(tau, pin, design_files)
    data = read_blobs(tau, sorted({r[2] for r in records}))
    # rebuild the three folders from nothing: a file that left upstream must leave here
    for tree in TREES:
        d = os.path.join(vendor_dir, tree)
        if os.path.isdir(d):
            for base, dirs, names in os.walk(d, topdown=False):
                for n in names:
                    os.remove(os.path.join(base, n))
                for n in dirs:
                    os.rmdir(os.path.join(base, n))
            os.rmdir(d)
    manifest_files = []
    for tree, rel, blob, size, src in sorted(records, key=lambda r: (r[0], r[1])):
        body = data[blob]
        if len(body) != size:
            raise Fail("size of %s differs from the git listing" % src)
        path = tree + "/" + rel
        dest = os.path.join(vendor_dir, *path.split("/"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as f:
            f.write(body)
        manifest_files.append({"path": path, "size": size, "sha256": sha256(body), "blob": blob, "source": src})
    manifest = {
        "schema": SCHEMA,
        "source": dict(tag, repo="Project-Arrakis/tabr-tau", commit=pin),
        "placeholder": bool(placeholder),
        "placeholderNote": ("PLACEHOLDER PIN: this commit does not yet contain the read-only mode (issue 1503) or the hosted-use art notice. "
                            "Re-pin to the commit that does, with the same command, before anything is served.") if placeholder else "",
        "totals": {"files": len(manifest_files), "bytes": sum(f["size"] for f in manifest_files)},
        "leftOut": sorted(left_out, key=lambda e: (e["tree"], e["why"])),
        "files": manifest_files,
    }
    with open(os.path.join(vendor_dir, "MANIFEST.json"), "wb") as f:
        f.write(dumps_manifest(manifest).encode("utf-8"))
    with open(os.path.join(vendor_dir, "PIN"), "wb") as f:
        f.write((pin + "\n").encode())
    return manifest


# --- check --------------------------------------------------------------------------------------------------------------

def load_manifest(vendor_dir):
    with open(os.path.join(vendor_dir, "MANIFEST.json"), encoding="utf-8") as f:
        return json.load(f)


def walk_vendored(vendor_dir):
    found = {}
    for tree in TREES:
        top = os.path.join(vendor_dir, tree)
        for base, dirs, names in os.walk(top):
            for n in names:
                full = os.path.join(base, n)
                found[os.path.relpath(full, vendor_dir).replace(os.sep, "/")] = full
    return found


def hosted_use_entries(notice_text):
    """The entries of the copied notice's hosted-use section: [(folder or file prefix, offered?, text after the label)]."""
    if NOTICE_SECTION not in notice_text:
        return None
    section = notice_text.split(NOTICE_SECTION, 1)[1]
    section = re.split(r"\n## ", section, maxsplit=1)[0]
    entries = []
    for line in section.splitlines():
        m = ENTRY.match(line)
        if m:
            entries.append((m.group(1), m.group(2) == "Offered", line))
    return entries


def offered(entries, rel):
    """Is the vendored tau/ file `rel` offered by the notice? The entry with the longest folder prefix decides. An entry that offers only
    some pictures (it says so, or it holds others back after its own 'Not offered') must name the file in its offered part."""
    best = None
    for folder, ok, line in entries:
        if rel.startswith(folder) and (best is None or len(folder) > len(best[0])):
            best = (folder, ok, line)
    if best is None or not best[1]:
        return False
    line = best[2]
    held = line.find("**Not offered", 10)
    part = line[:held] if held > 0 else line
    if held > 0 or "pictures only" in part or "picture only" in part:
        return os.path.basename(rel) in part
    return True


def check(vendor_dir=VENDOR, base=None, repo_root=ROOT):
    """Returns a list of problems; an empty list means no drift."""
    problems = []
    try:
        manifest = load_manifest(vendor_dir)
    except (OSError, ValueError) as e:
        return ["MANIFEST.json cannot be read: %s" % e]
    if manifest.get("schema") != SCHEMA:
        problems.append("MANIFEST.json schema is %r, expected %d" % (manifest.get("schema"), SCHEMA))
    commit = (manifest.get("source") or {}).get("commit", "")
    try:
        pin = read_bytes(os.path.join(vendor_dir, "PIN")).decode().strip()
    except OSError:
        pin = ""
        problems.append("PIN is missing")
    if not HEX40.match(commit):
        problems.append("the manifest names no full commit id")
    if pin and pin != commit:
        problems.append("PIN says %s but the manifest says %s: the pin moved without a manifest update (or the reverse)" % (pin, commit))
    for k in ("designTag", "designTagCommit", "designTree"):
        if not (manifest.get("source") or {}).get(k):
            problems.append("the manifest does not record %s" % k)
    entries = manifest.get("files", [])
    paths = [e.get("path") for e in entries]
    if paths != sorted(paths) or len(set(paths)) != len(paths):
        problems.append("manifest paths are not sorted and unique")
    for p in paths:
        if not p or p.split("/", 1)[0] not in TREES or ".." in p.split("/") or p.startswith("/"):
            problems.append("manifest path outside the vendored folders: %r" % p)
    totals = manifest.get("totals", {})
    if totals != {"files": len(entries), "bytes": sum(e.get("size", 0) for e in entries)}:
        problems.append("manifest totals do not match its file list")
    on_disk = walk_vendored(vendor_dir)
    for e in entries:
        p = e.get("path")
        full = on_disk.get(p)
        if full is None:
            problems.append("missing: %s" % p)
            continue
        if os.path.islink(full):
            problems.append("a link, not a file: %s" % p)
            continue
        body = read_bytes(full)
        if len(body) != e.get("size"):
            problems.append("size differs: %s (%d bytes, manifest %s)" % (p, len(body), e.get("size")))
        elif sha256(body) != e.get("sha256"):
            problems.append("content differs: %s (SHA-256 does not match the manifest)" % p)
    for p in sorted(set(on_disk) - set(paths)):
        problems.append("not in the manifest: %s" % p)
    # the art notice: pictures are vendored only where the copied notice offers them
    notice = on_disk.get(NOTICE_ART)
    section = hosted_use_entries(read_bytes(notice).decode("utf-8", "replace")) if notice else None
    if section is None:
        if not manifest.get("placeholder"):
            problems.append("the copied art notice has no 'Read-only hosted use' section and the pin is not marked as a placeholder: no picture may be served")
    else:
        for p in paths:
            if p.startswith("tau/") and p.lower().endswith(PICTURE_EXT) and not offered(section, p[len("tau/"):]):
                problems.append("a picture the copied hosted-use notice does not offer: %s" % p)
    if base:
        problems += check_against_base(vendor_dir, base, repo_root, pin)
    return problems


def check_against_base(vendor_dir, base, repo_root, pin):
    """No edit of a vendored file without moving the pin, and no pin move without a manifest change."""
    rel_vendor = os.path.relpath(vendor_dir, repo_root).replace(os.sep, "/")
    try:
        git(repo_root, "rev-parse", "--verify", base + "^{commit}")
    except Fail as e:
        return ["--base %s: %s" % (base, e)]
    changed = git(repo_root, "diff", "--name-only", "-z", base + "...HEAD", "--", rel_vendor, data=True).decode().split("\0")
    changed = [c[len(rel_vendor) + 1:] for c in changed if c]
    vendored = [c for c in changed if c.split("/", 1)[0] in TREES]
    try:
        old_pin = git(repo_root, "show", "%s:%s/PIN" % (base, rel_vendor)).strip()
    except Fail:
        return []  # the base has no vendor folder: this is the change that brings it in
    out = []
    if vendored and old_pin == pin:
        out.append("vendored files changed against %s but the pin did not move (an edit made here, not upstream): %s" % (base, ", ".join(vendored[:8]) + (" ..." if len(vendored) > 8 else "")))
    if old_pin != pin and "MANIFEST.json" not in changed:
        out.append("the pin moved from %s to %s without a manifest update" % (old_pin, pin))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("vendor", help="copy the files at a pin and write the manifest")
    v.add_argument("--tau", required=True, help="a checkout or worktree of the editor repository (only its git objects are read)")
    v.add_argument("--pin", required=True, help="the full 40-hex commit id")
    v.add_argument("--placeholder", action="store_true", help="mark the pin as a placeholder (no read-only mode or hosted-use notice yet)")
    c = sub.add_parser("check", help="the drift check")
    c.add_argument("--base", help="a git ref (for example origin/main): fail if vendored files changed against it without the pin moving")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "vendor":
            m = vendor(a.tau, a.pin.lower(), a.placeholder)
            print("vendored %d files (%d bytes) at %s%s" % (m["totals"]["files"], m["totals"]["bytes"], m["source"]["commit"], " [PLACEHOLDER]" if m["placeholder"] else ""))
            for e in m["leftOut"]:
                print("  left out (%s): %d files, %d bytes: %s" % (e["tree"], e["files"], e["bytes"], e["why"]))
            return 0
        problems = check(base=a.base)
        for p in problems:
            print("DRIFT: " + p)
        if problems:
            print("vendor check FAILED: %d problem(s). Vendored files are never edited here: change the editor repository, then re-pin with tools/vendor_tau.py vendor." % len(problems))
            return 1
        m = load_manifest(VENDOR)
        print("vendor check OK: %d files at %s%s" % (m["totals"]["files"], m["source"]["commit"], " (PLACEHOLDER pin)" if m.get("placeholder") else ""))
        return 0
    except Fail as e:
        print("error: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
