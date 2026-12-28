# Free Play Arcade

Three small arcade games in one web page. Free, no account, no ads, no tracking.

- **KC Invaders:** shoot the ads, paywalls and subscriptions before they land. Three clean waves earns a life.
- **KC Drift:** thrust, coast and break up the rocks. You can't stop on a dime. On a phone you can steer by tilting it.
- **ROOTKIT:** dig down through four layers, burst the malware or drop a block on its head. Deeper pays more.

## Play

[Download the ZIP](https://github.com/jebjarrell1974-debug/free-play-arcade/archive/refs/heads/main.zip), unzip it and double-click `index.html`. That's the whole install. High scores stay in your browser.

Keyboard: arrows and space. On a phone, use the buttons under the screen. Sound starts off.

## Share one high score board

With [Python](https://www.python.org) 3.9 or newer, nothing else to install:

```bash
python3 server.py                  # http://localhost:8099, this computer only
python3 server.py --host 0.0.0.0   # everyone on your home network
```

Clean up the board from the same folder:

```bash
python3 server.py scores list
python3 server.py scores remove 12
python3 server.py scores wipe drift
```

`blocked-initials.txt` holds the three-letter combinations that turn into AAA. It's a list of rude words by nature, so expect that when you open it.

## Putting it on the internet

Keep the server on `127.0.0.1` and put your own web server or tunnel with HTTPS in front of it. Have that proxy set `X-Forwarded-For`, and start with `--behind-proxy` so the submit limit works per player. Tilt steering only works over HTTPS.

**It isn't cheat proof.** The games run on the player's side, so a determined person can fake a score. One-time tokens, limits per wave and six submits a minute stop the lazy ones.

## Tests

```bash
python3 -m unittest discover test
```

## Credits

Inspired by the fixed shooters, rock shooters and digging games of the arcade era. All code and art here is original, and it isn't connected to any arcade company.

Built by Jeb with Claude. MIT license, see [LICENSE](LICENSE).
