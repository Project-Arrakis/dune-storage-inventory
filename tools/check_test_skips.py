#!/usr/bin/env python3
"""CI's guard on skipped tests (issue 251): reads the output of `python3 -I -m unittest discover -s tests -v` and fails on any skip that is not listed here.

  python3 tools/check_test_skips.py <log file>

Only tests that can run on another platform alone may be skipped on the CI machine (Linux). Every other skip is a test that went quiet
because a tool was missing: Pillow, the age program, a browser. Those fail on their own when REQUIRE_TOOL_TESTS and REQUIRE_PAGE_TESTS are set
(CI sets both); this check is the second lock, so a new skipUnless that nobody listed here is a red build, not a quiet one.
Adding a reason to ALLOWED is a change that a reader of the pull request sees.
"""
import re
import sys

ALLOWED = (
    "folder names are case-sensitive here",  # a test of a case-insensitive file system (Windows, macOS)
    "Windows encryption",  # a test of the Windows-only way the key is saved
)
SKIPPED = re.compile(r" \.\.\. skipped '(.*)'$")
RAN = re.compile(r"^Ran (\d+) tests? in ", re.M)


def check(text):
    """A list of problems; empty when every skip is an allowed one and the log is a whole run."""
    problems = []
    ran = RAN.search(text)
    if not ran or int(ran.group(1)) == 0:
        problems.append("no test run in the log (no 'Ran N tests' line)")
    for line in text.splitlines():
        found = SKIPPED.search(line)
        if found and found.group(1) not in ALLOWED:
            problems.append("skipped test not allowed: %s" % line.strip())
    return problems


def main(argv):
    if len(argv) != 2:
        print("usage: check_test_skips.py <log file>", file=sys.stderr)
        return 2
    with open(argv[1], encoding="utf-8", errors="replace") as f:
        problems = check(f.read())
    for p in problems:
        print(p, file=sys.stderr)
    print("check_test_skips: %s" % ("clean" if not problems else "%d problems" % len(problems)))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
