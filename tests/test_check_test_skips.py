"""tools/check_test_skips.py (issue 251): the CI guard that fails on a skipped test nobody listed."""
import os, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools")]
import check_test_skips  # noqa: E402

TAIL = "----------------------------------------------------------------------\nRan 3 tests in 0.1s\n\n%s\n"
FIRST, SECOND = sorted(check_test_skips.ALLOWED)


def listed(*ids):
    return "\n".join("%s (%s) ... skipped '%s'" % (i.rsplit(".", 1)[1], i, check_test_skips.ALLOWED[i]) for i in ids)


def whole(lines, summary):
    return "test_a (tests.test_x.X.test_a) ... ok\n%s\n%s" % (lines, TAIL % summary)


class CheckTestSkips(unittest.TestCase):
    def test_a_run_with_no_skip_or_only_the_listed_platform_skips_is_clean(self):
        self.assertEqual(check_test_skips.check(whole("test_b (tests.test_x.X.test_b) ... ok", "OK")), [])
        self.assertEqual(check_test_skips.check(whole(listed(FIRST, SECOND), "OK (skipped=%d)" % len(check_test_skips.ALLOWED))), [])

    def test_a_skip_for_a_missing_tool_is_found(self):
        for why in ("Pillow is not installed", "the real age program is not installed", "needs a POSIX shell with coreutils", ""):
            problems = check_test_skips.check(whole("test_b (tests.test_x.X.test_b) ... skipped '%s'" % why, "OK (skipped=1)"))
            self.assertEqual(len(problems), 2, (why, problems))  # the skip, and the summary that counts one the log does not account for
            self.assertIn("test_b", problems[0])

    def test_a_listed_reason_given_by_another_test_is_found(self):
        problems = check_test_skips.check(whole("test_b (tests.test_x.X.test_b) ... skipped '%s'" % check_test_skips.ALLOWED[FIRST], "OK (skipped=1)"))
        self.assertTrue(any("not allowed" in p for p in problems), problems)

    def test_a_skip_on_the_line_of_a_docstring_is_found_too(self):
        text = whole("test_b (tests.test_x.X.test_b)\nThe first line of the docstring ... skipped 'Pillow is not installed'", "OK (skipped=1)")
        self.assertTrue(any("not allowed" in p for p in check_test_skips.check(text)))

    def test_a_reason_printed_in_double_quotes_is_found(self):
        """repr uses double quotes when the reason holds an apostrophe, as the browser tests' reason does."""
        text = whole('test_b (tests.test_x.X.test_b) ... skipped "no headless browser: Executable doesn\'t exist"', "OK (skipped=1)")
        problems = check_test_skips.check(text)
        self.assertTrue(any("not allowed" in p and "doesn't exist" in p for p in problems), problems)

    def test_a_skip_on_a_line_of_its_own_is_found(self):
        """Something wrote a line between the test's name and its result."""
        text = whole("test_b (tests.test_x.X.test_b) ... some output of the test\nskipped 'Pillow is not installed'", "OK (skipped=1)")
        self.assertTrue(any("not allowed" in p and "Pillow" in p for p in check_test_skips.check(text)))
        own_line = whole("%s (%s) ... some output\nskipped '%s'" % (FIRST.rsplit(".", 1)[1], FIRST, check_test_skips.ALLOWED[FIRST]), "OK (skipped=1)")
        self.assertEqual(check_test_skips.check(own_line), [])

    def test_a_summary_that_counts_more_skips_than_the_log_shows_is_a_problem(self):
        problems = check_test_skips.check(whole(listed(FIRST, SECOND), "OK (skipped=3)"))
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("3 skipped in the summary, 2 accounted for", problems[0])
        self.assertEqual(len(check_test_skips.check(whole("test_b (tests.test_x.X.test_b) ... ok", "OK (skipped=1)"))), 1)
        self.assertEqual(check_test_skips.check(whole(listed(FIRST), "FAILED (failures=1, skipped=1)")), [])

    def test_a_log_that_holds_no_run_is_a_problem(self):
        self.assertEqual(len(check_test_skips.check("")), 1)
        self.assertEqual(len(check_test_skips.check("Ran 0 tests in 0.0s\n")), 1)

    def test_the_last_ran_line_counts_not_one_a_test_printed(self):
        self.assertEqual(check_test_skips.check("Ran 5 tests in 0.1s\nOK\nRan 0 tests in 0.0s\n")[0], "no test run in the log (no 'Ran N tests' line)")
        self.assertEqual(check_test_skips.check("Ran 0 tests in 0.0s\nRan 5 tests in 0.1s\n\nOK\n"), [])

    def test_every_listed_test_gives_its_reason(self):
        for test_id, why in check_test_skips.ALLOWED.items():
            module, _, rest = test_id.partition(".")
            with open(os.path.join(ROOT, "tests", module + ".py"), encoding="utf-8") as f:
                text = f.read()
            self.assertIn('"%s"' % why, text, why)
            self.assertIn("def %s(" % rest.rsplit(".", 1)[1], text, test_id)
            self.assertIn("class %s(" % rest.split(".")[0], text, test_id)


if __name__ == "__main__":
    unittest.main()
