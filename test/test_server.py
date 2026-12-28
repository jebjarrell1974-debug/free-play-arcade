"""python3 -m unittest discover test"""
import json, os, sys, tempfile, threading, time, unittest, urllib.error, urllib.request
from pathlib import Path
from unittest import mock

os.environ["ARCADE_DATA"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server as s


class Board(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = s.ThreadingHTTPServer(("127.0.0.1", 0), s.Handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_port

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        s.rate.clear()

    def ask(self, path, data=None, raw=None, headers={}):
        body = raw if raw is not None else json.dumps(data).encode() if data is not None else None
        try:
            with urllib.request.urlopen(urllib.request.Request(self.base + path, body, headers), timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def score(self, **over):
        return {"game": "drift", "score": 900, "wave": 2, "initials": "abc", "token": s.new_token(time.time() - 30), **over}

    def test_a_score_lands_once(self):
        row = self.score()
        code, body = self.ask("/api/submit", row)
        self.assertEqual((code, json.loads(body)["scores"][0]), (200, {"initials": "ABC", "score": 900, "wave": 2}))
        self.assertEqual(self.ask("/api/submit", row)[0], 403)

    def test_bad_tokens(self):
        good = s.new_token(time.time() - 30)
        for t in (None, "", "x.y.z", good[:-1] + ("0" if good[-1] != "0" else "1"), s.new_token(), s.new_token(time.time() - s.MAX_AGE - 5), "\u00e9.\u00e9.\u00e9"):
            s.rate.clear()
            self.assertEqual(self.ask("/api/submit", self.score(token=t))[0], 403, t)

    def test_impossible_scores(self):
        for over in ({"score": -1}, {"score": 99999}, {"wave": 0}, {"score": "900"}, {"score": True}, {"game": "nope"}, {"game": ["drift"]}, {"score": 10 ** 40}):
            s.rate.clear()
            code = self.ask("/api/submit", self.score(**over))[0]
            self.assertEqual(code, 400, over)
        for raw in (b"", b"[]", b"{", b"x" * 5000, b"\xff"):
            self.assertEqual(self.ask("/api/submit", raw=raw)[0], 400)

    def test_rate_limit_ignores_a_made_up_address(self):
        codes = [self.ask("/api/submit", self.score(), headers={"X-Forwarded-For": f"10.0.0.{i}"})[0] for i in range(8)]
        self.assertEqual(codes, [200] * 6 + [429] * 2)

    def test_initials(self):
        self.assertEqual([s.clean_initials(x) for x in ("jeb", "a", "<b>x1", "sex", None)], ["JEB", "AAA", "BX1", "AAA", "NON"])

    def test_same_token_from_many_players_at_once(self):
        t, got = s.new_token(time.time() - 30), []
        ts = [threading.Thread(target=lambda: got.append(s.spend(t))) for _ in range(30)]
        [x.start() for x in ts]; [x.join() for x in ts]
        self.assertEqual(got.count(True), 1)

    def test_only_the_page_is_served(self):
        self.assertIn(b"Free Play Arcade", self.ask("/")[1])
        for p in ("/server.py", "/data/key", "/../data/key", "/data/scores.db", "/blocked-initials.txt"):
            self.assertEqual(self.ask(p)[0], 404, p)
        if os.name == "posix":
            self.assertEqual((s.DATA / "key").stat().st_mode & 0o77, 0)


if __name__ == "__main__":
    unittest.main()
