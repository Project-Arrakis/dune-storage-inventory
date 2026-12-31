"""tools/run_test_shard.py (issue 343): the parts CI runs side by side hold every test exactly once."""
import os, re, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools")]
import run_test_shard as shard  # noqa: E402


def made(name, count):
    body = {"test_%03d" % n: lambda self: None for n in range(count)}
    cls = type(name, (unittest.TestCase,), dict(body, __module__="test_made"))
    return [cls(m) for m in sorted(body)]


class Divide(unittest.TestCase):
    def setUp(self):
        self.tests = [t for n in range(12) for t in made("C%d" % n, n + 1)]

    def test_every_test_is_in_exactly_one_part(self):
        for count in (1, 2, 5, 12, 20):
            parts, _ = shard.divide(self.tests, count)
            self.assertEqual(len(parts), count)
            self.assertEqual(sorted(t.id() for p in parts for t in p), sorted(t.id() for t in self.tests))

    def test_a_class_is_never_split_and_keeps_its_order(self):
        parts, _ = shard.divide(self.tests, 5)
        for name in {shard.class_name(t) for t in self.tests}:
            holding = [[t.id() for t in p if shard.class_name(t) == name] for p in parts]
            holding = [h for h in holding if h]
            self.assertEqual(holding, [[t.id() for t in self.tests if shard.class_name(t) == name]])

    def test_the_parts_do_not_depend_on_the_machine_that_asks(self):
        first, second = shard.divide(self.tests, 4)[0], shard.divide(list(self.tests), 4)[0]
        self.assertEqual([[t.id() for t in p] for p in first], [[t.id() for t in p] for p in second])

    def test_a_slow_class_gets_company_only_when_the_others_have_as_much(self):
        slow = made("Slow", 1)
        shard.SECONDS["test_made.Slow"] = 1000
        self.addCleanup(shard.SECONDS.pop, "test_made.Slow")
        parts, _ = shard.divide(self.tests + slow, 3)
        self.assertIn([slow[0].id()], [[t.id() for t in p] for p in parts])

    def test_a_wrong_part_is_refused(self):
        for bad in ("0/5", "6/5", "1", "1/0", "a/b", "1/5/2", ""):
            self.assertEqual(shard.main(["run_test_shard.py", bad]), 2, bad)


class Workflow(unittest.TestCase):
    def test_ci_runs_every_part_and_the_required_check_waits_for_them(self):
        with open(os.path.join(ROOT, ".github", "workflows", "ci.yml"), encoding="utf-8") as f:
            ci = f.read()
        listed = [int(n) for n in re.search(r"^ +part: \[([\d, ]+)\]$", ci, re.M).group(1).split(",")]
        of = set(re.findall(r"run_test_shard\.py \"\$\{\{ matrix\.part \}\}/(\d+)\"", ci))
        self.assertEqual(of, {str(len(listed))})
        self.assertEqual(listed, list(range(1, len(listed) + 1)))
        gate = ci[ci.index("\n  test:\n"):ci.index("\n  vendor-drift:")]
        self.assertIn("needs: [python-tests, portal-tests]", gate)
        self.assertIn("if: always()", gate)


if __name__ == "__main__":
    unittest.main()
