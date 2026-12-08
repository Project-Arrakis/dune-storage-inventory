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

# test id (module.Class.method, as unittest prints it) -> the reason it gives. Both must match: another test with the same words is not let through.
ALLOWED = {
    "test_build_hosted.Hosted.test_names_match_as_the_file_system_matches_them": "folder names are case-sensitive here",  # a case-insensitive file system (Windows, macOS)
    "test_console_api.Keys.test_key_saved_by_windows_is_read": "Windows encryption",  # the Windows-only way the key is saved
}
# unittest prints `skipped {reason!r}`: single quotes, or double quotes when the reason holds an apostrophe. The result word is on the line of the test
# (`... skipped 'x'`) or, when something else wrote a line in between, on a line of its own.
SKIPPED = re.compile(r"""(?:^| \.\.\. )skipped (?:'(.*)'|"(.*)")$""")
TEST = re.compile(r"^(test\w*) \(([\w.]+)\)")
RAN = re.compile(r"^Ran (\d+) tests? in ", re.M)
TOTAL = re.compile(r"^(?:OK|FAILED) \((?:[^)]*, )?skipped=(\d+)", re.M)


def check(text):
    """A list of problems; empty when every skip is an allowed one, the number of skips equals the one unittest counts itself, and the log is a whole run."""
    problems = []
    ran = RAN.findall(text)
    if not ran or int(ran[-1]) == 0:
        problems.append("no test run in the log (no 'Ran N tests' line)")
    current, accounted = None, 0
    for line in text.splitlines():
        named = TEST.match(line)
        if named:
            current = named.group(2)
        found = SKIPPED.search(line)
        if not found:
            continue
        reason = found.group(1) if found.group(1) is not None else found.group(2)
        if ALLOWED.get(current) == reason:
            accounted += 1
        else:
            problems.append("skipped test not allowed: %s" % line.strip())
    total = TOTAL.search(text)
    counted = int(total.group(1)) if total else 0
    if counted != accounted:
        problems.append("%d skipped in the summary, %d accounted for in the log" % (counted, accounted))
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
