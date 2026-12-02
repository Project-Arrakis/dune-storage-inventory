"""Check a copy of the Imperium portal's state files with the server's own strict readers (restore drill, backup script).

    python3 -I -B tools/check_state_backup.py FOLDER

FOLDER holds hosted-revoked.json and hosted-links.json. Exit 0 and one line when both are exactly what the server would
accept; exit 1 and one line naming the problem class (never a value, an id or a path) otherwise. It reads, never writes.
A copy that fails here must not be restored: the server would refuse to start on it, or worse, a file that merely looks
empty would serve a deleted player again.
"""
import json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hosted_pilot  # noqa: E402


def check(folder):
    """The problem class as a short string, or None when the copy is good."""
    state = os.path.join(folder, "hosted-revoked.json")
    links = os.path.join(folder, "hosted-links.json")
    try:
        hosted_pilot.Pilot.read_state(state)
    except FileNotFoundError:
        return "state file missing"
    except Exception:
        return "state file not accepted by the server's reader"
    try:
        with open(links, encoding="utf-8-sig") as f:
            value = json.load(f)
    except FileNotFoundError:
        return "link table missing"
    except Exception:
        return "link table is not JSON"
    rows = value.get("links") if isinstance(value, dict) else None
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        return "link table has no list of rows"
    return None


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: check_state_backup.py FOLDER", file=sys.stderr)
        return 2
    problem = check(argv[0])
    if problem:
        print("NOT GOOD: " + problem)
        return 1
    print("good: both state files are accepted by the server's reader")
    return 0


if __name__ == "__main__":
    sys.exit(main())
