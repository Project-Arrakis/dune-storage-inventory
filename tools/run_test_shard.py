#!/usr/bin/env python3
"""Runs one part of the Python test suite, so CI can run the parts side by side (issue 343).

  python3 -I tools/run_test_shard.py 2/5          the second of five parts, with the output of `python3 -I -m unittest discover -s tests -v`
  python3 -I tools/run_test_shard.py --plan 5     only print how the classes are divided

Every part finds all tests and divides them the same way, so each test is in exactly one part and a new test needs no entry here. That holds only when
every part found the same tests, so a test file that cannot be loaded fails every part that sees it, and each part writes a fingerprint of all the tests it
found to GITHUB_OUTPUT; the job `test` compares them.
A test class is never split: its tests share what setUpClass made. The seconds below only balance the parts; a wrong or missing one costs time, never a test.
"""
import hashlib
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# class -> seconds on the CI machine (run of 2026-12-27), for the classes far from the average
SECONDS = {
    "test_portal_shell.PortalShell": 190,
    "test_hosted_collector.ConsoleBlips": 178,
    "test_collector_shaped_names.ShapedNames": 116,
    "test_hosted_collector.RefreshWhenOpened": 98,
    "test_hosted_collector_refresh_not_poorer.RefreshNeverPoorer": 53,
    "test_fetch_servers.CharacterTabs": 42,
    "test_hosted_collector.Listing": 41,
    "test_hosted_collector.Pinned": 40,
    "test_portal_shell_hosted.Hosted": 38,
    "test_hosted_collector.AdoptHandMadeDatasets": 34,
    "test_collector_pass_budget.PassBudget": 34,
    "test_console_api.Fetch": 28,
}
PER_TEST = 0.5  # seconds, for a test of any other class


def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def class_name(test):
    return "%s.%s" % (type(test).__module__, type(test).__qualname__)


def divide(tests, count):
    """`count` lists that hold every test exactly once, whole classes only, each list in the order the tests were found."""
    groups = {}
    for t in tests:
        groups.setdefault(class_name(t), []).append(t)
    cost = {name: SECONDS.get(name, PER_TEST * len(members)) for name, members in groups.items()}
    load, part_of = [0.0] * count, {}
    for name in sorted(groups, key=lambda n: (-cost[n], n)):  # the longest first, each to the part with the least work so far
        lightest = load.index(min(load))
        part_of[name] = lightest
        load[lightest] += cost[name]
    parts = [[] for _ in range(count)]
    for t in tests:
        parts[part_of[class_name(t)]].append(t)
    return parts, load


def fingerprint(tests):
    """The number of tests found and a hash of their names: the same on two machines only when both found the same tests."""
    return "%d-%s" % (len(tests), hashlib.sha256("\n".join(sorted(t.id() for t in tests)).encode()).hexdigest()[:16])


def main(argv, folder="tests"):
    plan = re.fullmatch(r"[1-9]\d?", argv[2]) if len(argv) == 3 and argv[1] == "--plan" else None
    shard = re.fullmatch(r"([1-9]\d?)/([1-9]\d?)", argv[1]) if len(argv) == 2 else None
    if not plan and not (shard and int(shard.group(1)) <= int(shard.group(2))):
        print("usage: run_test_shard.py PART/PARTS | --plan PARTS", file=sys.stderr)
        return 2
    os.chdir(ROOT)
    loader = unittest.TestLoader()
    tests = list(flatten(loader.discover(folder)))
    if loader.errors:  # the other parts may have loaded it, and then count on this part for tests it does not have
        print("\n".join(loader.errors), file=sys.stderr)
        return 1
    parts, load = divide(tests, int(plan.group() if plan else shard.group(2)))
    if plan:
        for n, part in enumerate(parts):
            print("part %d: %d tests in %d classes, about %d s" % (n + 1, len(part), len({class_name(t) for t in part}), load[n]))
        return 0
    mine = parts[int(shard.group(1)) - 1]
    print("part %s: %d of %d tests, all tests %s" % (argv[1], len(mine), len(tests), fingerprint(tests)), flush=True)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write("tests_%s=%s\n" % (shard.group(1), fingerprint(tests)))
    if not mine:
        print("this part has no tests: use fewer parts", file=sys.stderr)
        return 1
    return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(mine)).wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
