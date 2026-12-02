import contextlib, importlib.util, io, json, os, shutil, sys, tempfile, unittest
from unittest import mock

spec = importlib.util.spec_from_file_location(
    "fetch_feed", os.path.join(os.path.dirname(__file__), "..", "tools", "fetch_feed.py"))
ff = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ff)


def feed(*quantities):
    return {"observedAt": "2026-11-27T09:00:00Z", "player": {"bases": [], "storage": {
        "truncated": False, "containers": [{"id": "1", "name": "Chest", "map": "M"}],
        "items": [{"containerId": "1", "templateId": "Oil", "qualityLevel": 0, "quantity": q} for q in quantities]}}}


class Folder(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        self.path = os.path.join(self.folder, "feed.json")
        self.previous = os.path.join(self.folder, "feed.previous.json")

    def read(self, path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)


class SavedLine(unittest.TestCase):
    def test_what_a_newer_portal_left_out_is_named_and_a_missing_count_reads_zero(self):
        storage = {"items": [{}] * 3, "containers": [{}], "truncated": True}
        self.assertEqual(ff.saved_line("f.json", storage), "Saved f.json (3 item rows, 1 containers, truncated=True)")
        storage["omittedItemRows"] = 7
        self.assertEqual(ff.saved_line("f.json", storage),
                         "Saved f.json (3 item rows, 1 containers, truncated=True, left out: 7 item rows, 0 containers)")


class Validate(unittest.TestCase):
    def test_ok(self):
        self.assertIsNone(ff.validate({"player": {"storage": {"items": [], "containers": []}}}))

    def test_rejects_wrong_shapes(self):
        self.assertIsNotNone(ff.validate({}))
        self.assertIsNotNone(ff.validate({"player": {"storage": {"items": {}, "containers": []}}}))
        self.assertIsNotNone(ff.validate(None))


class Save(Folder):
    def test_replaced_feed_is_kept_once(self):
        ff.save_feed(feed(1), self.path)
        self.assertEqual(os.listdir(self.folder), ["feed.json"])
        ff.save_feed(feed(2), self.path)
        ff.save_feed(feed(3), self.path)
        self.assertEqual(sorted(os.listdir(self.folder)), ["feed.json", "feed.previous.json"])
        self.assertEqual(self.read(self.path), feed(3))
        self.assertEqual(self.read(self.previous), feed(2))

    def test_the_same_rows_again_keep_the_earlier_count(self):
        ff.save_feed(feed(1, 2), self.path)
        ff.save_feed(feed(1), self.path)
        again = dict(feed(1), observedAt="2026-11-28T09:00:00Z")
        ff.save_feed(again, self.path)
        self.assertEqual(self.read(self.path), again)
        self.assertEqual(self.read(self.previous), feed(1, 2))

    def test_cut_short_answers_keep_the_last_complete_count(self):
        def short(quantity):
            answer = feed(quantity)
            answer["player"]["storage"]["truncated"] = True
            return answer

        ff.save_feed(feed(1, 2), self.path)
        ff.save_feed(short(3), self.path)
        ff.save_feed(short(4), self.path)
        self.assertEqual(self.read(self.previous), feed(1, 2))

    def test_no_items_never_replaces_some_items(self):
        ff.save_feed(feed(7), self.path)
        with self.assertRaisesRegex(ff.NotSaved, "delete .*feed.json"):
            ff.save_feed(feed(), self.path)
        self.assertEqual(self.read(self.path), feed(7))
        self.assertEqual(os.listdir(self.folder), ["feed.json"])

    def test_empty_storage_is_saved_once_the_old_feed_is_deleted(self):
        ff.save_feed(feed(), self.path)
        ff.save_feed(feed(), self.path)  # empty over empty is fine
        self.assertEqual(self.read(self.path), feed())

    def test_unreadable_old_file_does_not_block_a_new_feed(self):
        with open(self.path, "w") as f:
            f.write("not json")
        ff.save_feed(feed(), self.path)
        self.assertEqual(self.read(self.path), feed())
        with open(self.previous) as f:
            self.assertEqual(f.read(), "not json")

    def test_wrong_types_are_not_saved(self):
        ff.save_feed(feed(7), self.path)
        bad = feed(1)
        bad["player"]["bases"] = [{"id": "1", "name": {"x": 1}}]
        with self.assertRaisesRegex(ff.NotSaved, "not a usable feed"):
            ff.save_feed(bad, self.path)
        self.assertEqual(self.read(self.path), feed(7))
        self.assertEqual(os.listdir(self.folder), ["feed.json"])

    def test_briefly_locked_file_is_tried_again(self):
        ff.save_feed(feed(1), self.path)
        real, locked = os.replace, [PermissionError()] * 3

        def replace(source, target):
            if locked:
                raise locked.pop()
            real(source, target)

        with mock.patch.object(ff.os, "replace", replace), mock.patch.object(ff.time, "sleep"):
            ff.save_feed(feed(2), self.path)
        self.assertEqual(self.read(self.path), feed(2))
        self.assertEqual(sorted(os.listdir(self.folder)), ["feed.json", "feed.previous.json"])

    def test_locked_file_leaves_no_temporary_copy(self):
        ff.save_feed(feed(1), self.path)
        with mock.patch.object(ff.os, "replace", side_effect=PermissionError()), \
                mock.patch.object(ff.time, "sleep"):
            with self.assertRaises(PermissionError):
                ff.save_feed(feed(2), self.path)
        self.assertEqual(os.listdir(self.folder), ["feed.json"])
        self.assertEqual(self.read(self.path), feed(1))


class Page:
    """Stands in for the browser: no window, no network."""

    def __init__(self, answer, lands_on=None, moves_to=None):
        self.answer, self.visited, self.closed = answer, [], False
        self.lands_on, self.moves_to = lands_on, moves_to  # redirects after loading, and during the request
        self.url, self.path = "about:blank", None
        self.pages = [self]
        self.chromium = self

    def __call__(self):  # sync_playwright()
        return contextlib.nullcontext(self)

    def launch_persistent_context(self, profile, headless):
        self.headless = headless
        return self

    def goto(self, url):
        self.visited.append(url)
        self.url = self.lands_on or url

    def evaluate(self, script, path):
        self.path = path
        self.url = self.moves_to or self.url
        if isinstance(self.answer, Exception):
            raise self.answer
        return {"status": self.answer[0], "text": self.answer[1]}

    def close(self):
        self.closed = True


class Portal(Folder):
    def fetch(self, status, text="", **redirects):
        self.page = Page(status if isinstance(status, Exception) else (status, text), **redirects)
        with mock.patch.object(ff, "_browser", return_value=self.page):
            return ff.fetch_portal("abc-123", os.path.join(self.folder, "profile"))

    def signed_out(self, *answer, **redirects):
        with self.assertRaisesRegex(ff.PortalError, "--login") as raised:
            self.fetch(*answer, **redirects)
        self.assertEqual(raised.exception.code, 2)
        self.assertTrue(self.page.closed or isinstance(answer[0], Exception))

    def test_redirect_to_a_sign_in_page_elsewhere_asks_nothing_there(self):
        self.signed_out(404, lands_on="https://signin.example.com/login")
        self.assertIsNone(self.page.path)

    def test_redirect_within_the_portal(self):
        self.signed_out(200, "<html>", lands_on=ff.ORIGIN + "/")
        self.signed_out(403, lands_on=ff.ORIGIN + "/")

    def test_an_error_after_a_redirect_is_not_called_signed_out(self):
        for status in (404, 503):
            with self.assertRaisesRegex(ff.PortalError, "HTTP %d" % status) as raised:
                self.fetch(status, lands_on=ff.ORIGIN + "/maintenance")
            self.assertEqual(raised.exception.code, 3)

    def test_redirect_while_the_request_is_running(self):
        self.signed_out(RuntimeError("Execution context was destroyed"), moves_to=ff.ORIGIN + "/login")
        self.signed_out(404, moves_to="https://signin.example.com/login")

    def test_a_renamed_player_page_still_delivers_the_feed(self):
        for url in (ff.ORIGIN + "/player?id=abc-123", ff.ORIGIN + "/"):
            self.assertEqual(self.fetch(200, json.dumps(feed(4)), lands_on=url), feed(4))

    def test_browser_failure_without_a_message(self):
        with self.assertRaisesRegex(ff.PortalError, "browser step failed: RuntimeError$"):
            self.fetch(RuntimeError())

    def test_one_headless_request_for_the_players_own_feed(self):
        self.assertEqual(self.fetch(200, json.dumps(feed(4))), feed(4))
        self.assertEqual(self.page.path, "/api/v1/servers/abc-123/player-portal")
        self.assertEqual(self.page.visited, [ff.ORIGIN + "/player.html?id=abc-123"])
        self.assertTrue(self.page.headless and self.page.closed)

    def test_signed_out(self):
        for status in (401, 403):
            with self.assertRaisesRegex(ff.PortalError, "--login") as raised:
                self.fetch(status)
            self.assertEqual(raised.exception.code, 2)

    def test_unexpected_answers(self):
        for status, text, expected in ((500, "{}", "HTTP 500"), (200, "<html>", "not JSON"),
                                       (200, "[" * 200000, "not JSON"), (200, '{"player": {}}', "player.storage")):
            with self.assertRaisesRegex(ff.PortalError, expected) as raised:
                self.fetch(status, text)
            self.assertEqual(raised.exception.code, 3)

    def test_oversized_answer(self):
        with mock.patch.object(ff, "MAX_BODY", 10):
            with self.assertRaisesRegex(ff.PortalError, "over"):
                self.fetch(200, json.dumps(feed(4)))

    def test_browser_failure(self):
        with self.assertRaisesRegex(ff.PortalError, "browser step failed: made up$"):
            self.fetch(RuntimeError("made up\nsecond line"))


class Command(Folder):
    def run_main(self, answer):
        out, err, code = io.StringIO(), io.StringIO(), 0
        argv = ["fetch_feed.py", "--server-id", "abc-123", "--out", self.path]
        with mock.patch.object(ff, "fetch_portal", return_value=answer), mock.patch.object(sys, "argv", argv), \
                mock.patch.object(ff.time, "sleep"), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                ff.main()
            except SystemExit as done:
                code = done.code
        return code, out.getvalue() + err.getvalue()

    def test_saved_then_protected(self):
        code, text = self.run_main(feed(7))
        self.assertEqual(code, 0)
        self.assertIn("Saved", text)
        code, text = self.run_main(feed())
        self.assertEqual(code, 3)
        self.assertIn("Previous feed kept", text)
        self.assertEqual(self.read(self.path), feed(7))

    def test_first_run_does_not_claim_a_previous_feed(self):
        code, text = self.run_main({"player": {"storage": {"items": "x", "containers": []}}})
        self.assertEqual(code, 3)
        self.assertIn("No feed saved", text)
        self.assertNotIn("Previous", text)
        self.assertEqual(os.listdir(self.folder), [])

    def test_file_that_cannot_be_written(self):
        with mock.patch.object(ff.os, "replace", side_effect=PermissionError("locked")):
            code, text = self.run_main(feed(7))
        self.assertEqual(code, 1)
        self.assertIn("close any program", text)
        self.assertEqual(os.listdir(self.folder), [])


if __name__ == "__main__":
    unittest.main()
