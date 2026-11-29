import importlib.util, os, unittest

spec = importlib.util.spec_from_file_location(
    "fetch_feed", os.path.join(os.path.dirname(__file__), "..", "tools", "fetch_feed.py"))
ff = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ff)


class Validate(unittest.TestCase):
    def test_ok(self):
        self.assertIsNone(ff.validate({"player": {"storage": {"items": [], "containers": []}}}))

    def test_rejects_wrong_shapes(self):
        self.assertIsNotNone(ff.validate({}))
        self.assertIsNotNone(ff.validate({"player": {"storage": {"items": {}, "containers": []}}}))
        self.assertIsNotNone(ff.validate(None))


if __name__ == "__main__":
    unittest.main()
