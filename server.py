#!/usr/bin/env python3
"""Free Play Arcade: the games plus one shared high score board. Python 3.9+, nothing to install.

  python3 server.py                     play at http://localhost:8099
  python3 server.py --host 0.0.0.0      let the rest of your home network play too
  python3 server.py --behind-proxy      only behind your own reverse proxy (see README)

  python3 server.py scores list [N]           newest scores, with their ids
  python3 server.py scores remove <id>        delete one
  python3 server.py scores wipe [game]        clear one board, or all of them (asks first)

Scores and the signing key live in ./data, or wherever ARCADE_DATA points.

A browser game can't be made cheat proof, because the game runs on the player's side. What is
here stops the lazy cheats: every score needs a one-time token handed out at game start, has to
make sense for the wave reached, and each address may only submit a few times a minute.
"""
import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
from collections import deque
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("ARCADE_DATA", ROOT / "data"))

TOP_N = 20
MAX_SCORE, MAX_WAVE = 1_000_000, 500
# The most points one wave can plausibly give, per game.
GAMES = {"invaders": 6_000, "drift": 14_000, "rootkit": 8_000}
MIN_PLAY, MAX_AGE = 6, 3 * 3600      # seconds between asking for a token and using it
RATE_MAX, RATE_WINDOW = 6, 60        # submits per address per window
BODY_LIMIT = 2048

# Initials nobody wants on a public board. They turn into AAA. Add your own.
BLOCKED = set((ROOT / "blocked-initials.txt").read_text().split())

lock = threading.Lock()
rate = {}                            # address -> times of recent submits
used = {}                            # spent token -> when it expires


def key():
    """The signing key, made on first use and readable only by you."""
    path = DATA / "key"
    try:
        return path.read_bytes()
    except FileNotFoundError:
        DATA.mkdir(parents=True, exist_ok=True)
        try:
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
                f.write(secrets.token_bytes(32))
        except FileExistsError:
            pass
        return path.read_bytes()


def db():
    DATA.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DATA / "scores.db", timeout=5)
    con.execute("CREATE TABLE IF NOT EXISTS scores (id INTEGER PRIMARY KEY AUTOINCREMENT, game TEXT NOT NULL,"
                " initials TEXT NOT NULL, score INTEGER NOT NULL, wave INTEGER NOT NULL, ts INTEGER NOT NULL)")
    return con


def sign(text):
    return hmac.new(SIGNING_KEY, text.encode(), hashlib.sha256).hexdigest()[:32]


def new_token(now=None):
    text = f"{int(now or time.time())}.{secrets.token_hex(8)}"
    return f"{text}.{sign(text)}"


def spend(token):
    """True once for a real token of the right age, False ever after."""
    text, _, sig = str(token).rpartition(".")
    if not re.fullmatch(r"\d{1,12}\.[0-9a-f]{16}", text) or not hmac.compare_digest(sig.encode(), sign(text).encode()):
        return False
    now = time.time()
    if not MIN_PLAY <= now - int(text.split(".")[0]) <= MAX_AGE:
        return False
    with lock:
        for old in [t for t, end in used.items() if end < now]:
            del used[old]
        if text in used:
            return False
        used[text] = now + MAX_AGE
        return True


def rate_ok(who):
    now = time.time()
    with lock:
        for old in [w for w, q in rate.items() if now - q[-1] > RATE_WINDOW]:
            del rate[old]
        q = rate.setdefault(who, deque(maxlen=RATE_MAX))
        if len(q) == RATE_MAX and now - q[0] <= RATE_WINDOW:
            return False
        q.append(now)
        return True


def clean_initials(raw):
    s = "".join(re.findall(r"[A-Z0-9]", str(raw).upper()))[:3]
    return "AAA" if len(s) != 3 or s in BLOCKED else s


def top(con, game):
    rows = con.execute("SELECT initials, score, wave FROM scores WHERE game=? ORDER BY score DESC, id LIMIT ?", (game, TOP_N))
    return [dict(zip(("initials", "score", "wave"), r)) for r in rows]


def submit(data, who):
    if not rate_ok(who):
        return 429, {"error": "slow down"}
    game, score, wave = data.get("game"), data.get("score"), data.get("wave")
    if not isinstance(game, str) or game not in GAMES or type(score) is not int or type(wave) is not int:
        return 400, {"error": "bad score"}
    if not (0 <= score <= MAX_SCORE and 1 <= wave <= MAX_WAVE and score <= wave * GAMES[game]):
        return 400, {"error": "impossible score"}
    if not spend(data.get("token")):
        return 403, {"error": "bad or used token"}
    initials = clean_initials(data.get("initials", ""))
    with closing(db()) as con, con:
        con.execute("INSERT INTO scores (game, initials, score, wave, ts) VALUES (?,?,?,?,?)",
                    (game, initials, score, wave, int(time.time())))
        return 200, {"ok": True, "initials": initials, "scores": top(con, game)}


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "arcade", ""
    protocol_version = "HTTP/1.1"
    timeout = 20
    behind_proxy = False

    def log_message(self, *args):
        pass

    def who(self):
        # Anyone can type this header, so it only counts when your own proxy sets it.
        if self.behind_proxy:
            return self.headers.get("X-Forwarded-For", "").split(",")[-1].strip() or self.client_address[0]
        return self.client_address[0]

    def send(self, code, body, kind="application/json"):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        for k, v in {"Content-Type": kind, "Content-Length": len(body), "Cache-Control": "no-store",
                     "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}.items():
            self.send_header(k, str(v))
        if code >= 400:
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path in ("/", "/index.html"):
            return self.send(200, (ROOT / "index.html").read_bytes(), "text/html; charset=utf-8")
        if url.path == "/api/token":
            return self.send(200, {"token": new_token()})
        if url.path == "/api/scores":
            game = parse_qs(url.query).get("game", [""])[0]
            if game not in GAMES:
                return self.send(400, {"error": "no such game"})
            with closing(db()) as con:
                return self.send(200, {"scores": top(con, game)})
        self.send(404, {"error": "not found"})

    def do_POST(self):
        if urlsplit(self.path).path != "/api/submit":
            return self.send(404, {"error": "not found"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if not 0 < n <= BODY_LIMIT:
                raise ValueError
            data = json.loads(self.rfile.read(n))
            if not isinstance(data, dict):
                raise ValueError
        except ValueError:
            return self.send(400, {"error": "bad request"})
        self.send(*submit(data, self.who()))


def manage(words):
    with closing(db()) as con, con:
        if words[:1] == ["list"]:
            for r in con.execute("SELECT id, game, initials, score, wave FROM scores ORDER BY id DESC LIMIT ?", (int(words[1]) if words[1:] else 30,)):
                print("id=%-5s %-9s %s  score=%-7s wave=%s" % r)
        elif words[:1] == ["remove"] and len(words) == 2:
            print("removed", con.execute("DELETE FROM scores WHERE id=?", (int(words[1]),)).rowcount)
        elif words[:1] == ["wipe"] and (len(words) == 1 or words[1] in GAMES):
            what = words[1] if words[1:] else "every"
            if input(f"Clear the {what} board? Type YES: ") != "YES":
                return print("Nothing changed.")
            con.execute("DELETE FROM scores" + (" WHERE game=?" if words[1:] else ""), words[1:])
            print("Cleared.")
        else:
            sys.exit("usage: server.py scores list [N] | remove <id> | wipe [%s]" % " | ".join(GAMES))


SIGNING_KEY = key()

if __name__ == "__main__":
    if sys.argv[1:2] == ["scores"]:
        manage(sys.argv[2:])
        sys.exit()
    ap = argparse.ArgumentParser(description="Free Play Arcade")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8099)
    ap.add_argument("--behind-proxy", action="store_true", help="trust the X-Forwarded-For your own proxy sets")
    args = ap.parse_args()
    Handler.behind_proxy = args.behind_proxy
    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Free Play Arcade is at http://localhost:{args.port}  (Ctrl+C to stop)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
