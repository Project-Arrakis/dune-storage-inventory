"""Tests that need a tool the standard library does not give (Pillow, the age program): a skip that CI can turn into a failure.

`needs(have, reason)` is `unittest.skipUnless(have, reason)` while REQUIRE_TOOL_TESTS is not set. With REQUIRE_TOOL_TESTS set (CI sets it) a missing
tool is a failing test with the reason as its message, so a test that must run cannot go quiet because a package was dropped from the install.
It works on a test method and on a test class. A tool that is there changes nothing.
"""
import os, unittest

FLAG = "REQUIRE_TOOL_TESTS"


def required():
    return bool(os.environ.get(FLAG))


def _fails(reason):
    def test(self):
        self.fail("%s is set, so a missing prerequisite fails instead of skipping: %s" % (FLAG, reason))
    return test


def needs(have, reason):
    if have or not required():
        return unittest.skipUnless(have, reason)

    def decorate(target):
        if isinstance(target, type):
            for name in [n for n in dir(target) if n.startswith("test") and callable(getattr(target, n))]:
                setattr(target, name, _fails(reason))
            return target
        return _fails(reason)
    return decorate
