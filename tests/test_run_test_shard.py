"""tools/run_test_shard.py (issue 343): the parts CI runs side by side hold every test exactly once."""
import contextlib, io, os, re, sys, tempfile, unittest
from unittest import mock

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


    def test_the_fingerprint_changes_with_any_test(self):
        self.assertEqual(shard.fingerprint(self.tests), shard.fingerprint(self.tests[::-1]))
        self.assertNotEqual(shard.fingerprint(self.tests), shard.fingerprint(self.tests[1:]))
        self.assertNotEqual(shard.fingerprint(self.tests), shard.fingerprint(self.tests[1:] + made("Other", 1)))


class Run(unittest.TestCase):
    """main() on a folder of its own."""
    def run_parts(self, files):
        with tempfile.TemporaryDirectory() as folder:
            for name, text in files.items():
                with open(os.path.join(folder, name + ".py"), "w", encoding="utf-8") as f:
                    f.write(text)
            out, codes = os.path.join(folder, "output"), []
            here, path = os.getcwd(), list(sys.path)
            try:
                with mock.patch.dict(os.environ, {"GITHUB_OUTPUT": out}), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    for part in ("1/2", "2/2"):
                        codes.append(shard.main(["run_test_shard.py", part], folder))
            finally:
                os.chdir(here)
                sys.path[:] = path
                for name in files:
                    sys.modules.pop(name, None)
            written = []
            if os.path.exists(out):
                with open(out, encoding="utf-8") as f:
                    written = f.read().splitlines()
        return codes, written

    GOOD = "import unittest\nclass A(unittest.TestCase):\n    def test_a(self): pass\nclass B(unittest.TestCase):\n    def test_b(self): pass\n"

    def test_every_part_writes_the_same_fingerprint(self):
        codes, written = self.run_parts({"test_shard_made_good": self.GOOD})
        self.assertEqual(codes, [0, 0])
        self.assertEqual([w.split("=")[0] for w in written], ["tests_1", "tests_2"])
        self.assertEqual(len({w.split("=")[1] for w in written}), 1)

    def test_a_file_that_cannot_be_loaded_fails_every_part(self):
        codes, _ = self.run_parts({"test_shard_made_good2": self.GOOD, "test_shard_made_broken": "import no_such_module_here\n"})
        self.assertEqual(codes, [1, 1])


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
        self.assertIn("PYTHON_TESTS: ${{ needs.python-tests.result }}", gate)
        self.assertIn("PORTAL_TESTS: ${{ needs.portal-tests.result }}", gate)
        # each on a line of its own: the shell stops at a failed line, but not at a failed first half of `a && b`
        self.assertRegex(gate, r'(?m)^ +\[ "\$PYTHON_TESTS" = success \]$')
        self.assertRegex(gate, r'(?m)^ +\[ "\$PORTAL_TESTS" = success \]$')
        for n in listed:
            self.assertIn("tests_%d: ${{ steps.unit.outputs.tests_%d }}" % (n, n), ci)
        self.assertIn("FOUND: " + " ".join("${{ needs.python-tests.outputs.tests_%d }}" % n for n in listed), gate)
        self.assertIn('[ "$#" = %d ]' % len(listed), gate)


if __name__ == "__main__":
    unittest.main()
