"""tools/check_test_skips.py (issue 251): the CI guard that fails on a skipped test nobody listed."""
import os, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools")]
import check_test_skips  # noqa: E402

WHOLE = "test_a (tests.test_x.X.test_a) ... ok\n%s\n----------------------------------------------------------------------\nRan 3 tests in 0.1s\n\nOK (skipped=%d)\n"


class CheckTestSkips(unittest.TestCase):
    def test_a_run_with_no_skip_or_only_the_listed_platform_skips_is_clean(self):
        self.assertEqual(check_test_skips.check(WHOLE % ("test_b (tests.test_x.X.test_b) ... ok", 0)), [])
        listed = "\n".join("test_%d (tests.test_x.X.test_%d) ... skipped '%s'" % (n, n, why) for n, why in enumerate(check_test_skips.ALLOWED))
        self.assertEqual(check_test_skips.check(WHOLE % (listed, len(listed))), [])

    def test_a_skip_for_a_missing_tool_is_found(self):
        for why in ("Pillow is not installed", "the real age program is not installed", "needs a POSIX shell with coreutils", ""):
            problems = check_test_skips.check(WHOLE % ("test_b (tests.test_x.X.test_b) ... skipped '%s'" % why, 1))
            self.assertEqual(len(problems), 1, why)
            self.assertIn("test_b", problems[0])

    def test_a_skip_on_the_line_of_a_docstring_is_found_too(self):
        text = WHOLE % ("test_b (tests.test_x.X.test_b)\nThe first line of the docstring ... skipped 'Pillow is not installed'", 1)
        self.assertEqual(len(check_test_skips.check(text)), 1)

    def test_a_log_that_holds_no_run_is_a_problem(self):
        self.assertEqual(len(check_test_skips.check("")), 1)
        self.assertEqual(len(check_test_skips.check("Ran 0 tests in 0.0s\n")), 1)

    def test_every_listed_reason_is_a_reason_a_test_gives(self):
        text = ""
        for name in sorted(os.listdir(os.path.join(ROOT, "tests"))):
            if name.endswith(".py"):
                with open(os.path.join(ROOT, "tests", name), encoding="utf-8") as f:
                    text += f.read()
        for why in check_test_skips.ALLOWED:
            self.assertIn('"%s"' % why, text, why)


if __name__ == "__main__":
    unittest.main()
