"""The skip that CI turns into a failure (issue 251): a test that needs Pillow or the age program fails, not skips, when REQUIRE_TOOL_TESTS is set and the tool is missing."""
import os, sys, unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import tool_prerequisites  # noqa: E402
from tool_prerequisites import needs  # noqa: E402


def run(suite_class):
    result = unittest.TestResult()
    unittest.defaultTestLoader.loadTestsFromTestCase(suite_class).run(result)
    return result


def sample(have):
    @needs(have, "a made-up tool is not installed")
    class OneClass(unittest.TestCase):
        def test_a(self):
            pass

        def test_b(self):
            pass

    class OneMethod(unittest.TestCase):
        @needs(have, "a made-up tool is not installed")
        def test_c(self):
            pass
    return OneClass, OneMethod


class Needs(unittest.TestCase):
    def test_a_missing_tool_skips_with_its_reason_when_nothing_is_required(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(tool_prerequisites.FLAG, None)
            for cls in sample(False):
                result = run(cls)
                self.assertTrue(result.skipped and not result.failures, cls)
                self.assertTrue(all(reason == "a made-up tool is not installed" for _, reason in result.skipped))

    def test_a_missing_tool_fails_with_its_reason_when_it_is_required(self):
        with mock.patch.dict(os.environ, {tool_prerequisites.FLAG: "1"}):
            for cls, count in zip(sample(False), (2, 1)):
                result = run(cls)
                self.assertEqual((len(result.failures), len(result.skipped), result.testsRun), (count, 0, count), cls)
                self.assertIn("a made-up tool is not installed", result.failures[0][1])

    def test_a_tool_that_is_there_runs_the_tests_either_way(self):
        for flag in ({}, {tool_prerequisites.FLAG: "1"}):
            with mock.patch.dict(os.environ, flag):
                for cls, count in zip(sample(True), (2, 1)):
                    result = run(cls)
                    self.assertEqual((result.testsRun, len(result.failures), len(result.skipped), len(result.errors)), (count, 0, 0, 0), cls)


if __name__ == "__main__":
    unittest.main()
