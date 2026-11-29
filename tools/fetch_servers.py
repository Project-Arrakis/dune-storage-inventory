#!/usr/bin/env python3
"""Fetch every configured server, then build the web page.

  python tools/fetch_servers.py                    all servers in data/servers/
  python tools/fetch_servers.py --only NAME        one server (repeatable); the page still holds all
  python tools/fetch_servers.py --no-build         fetch only
  python tools/fetch_servers.py --hide-names       page without Sietch, base and box names

A server that fails keeps its previous feed; the others carry on. Exit code 1 if any failed.
"""
import argparse, json, os, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import console_api, fetch_feed, servers  # noqa: E402


def save(feed, path):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(feed, f)
    os.replace(tmp, path)  # never leave a half-written feed behind


def fetch_one(server, profile):
    config, folder = server["config"], server["folder"]
    if config["source"] == "api":
        key = console_api.load_key(os.path.join(folder, "api.key"), config.get("keyEnv"))
        console = console_api.Console(config["url"], key, config.get("pin"), config.get("allowHttp", False))
        feed = console_api.fetch(console, config["character"], config.get("grades", True),
                                 config.get("sietches"), progress=lambda text: print(text, flush=True))
    else:
        feed = fetch_feed.fetch_portal(config["serverId"], profile)
    save(feed, os.path.join(folder, "feed.json"))
    storage = feed["player"]["storage"]
    return "%d boxes, %d item rows%s" % (len(storage["containers"]), len(storage["items"]),
                                         ", CUT OFF by the portal" if storage.get("truncated") else "")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.join("data", "servers"))
    ap.add_argument("--only", action="append", help="server folder name; repeatable")
    ap.add_argument("--profile", default=fetch_feed.default_profile())
    ap.add_argument("--items", default=os.path.join("data", "items.json"))
    ap.add_argument("--out", default=os.path.join("data", "smugglers-ledger.html"))
    ap.add_argument("--hide-names", action="store_true")
    ap.add_argument("--no-build", action="store_true")
    a = ap.parse_args(argv)

    found, problems = servers.load(a.root, a.only)
    for problem in problems:
        print("WARNING:", problem, file=sys.stderr)
    failures = {}
    for server in found:
        name = server["name"]
        if server["config"]["source"] == "file":
            print("%s: uses the feed.json you save yourself" % name)
            continue
        print("%s: fetching (%s)" % (name, server["config"]["source"]), flush=True)
        try:
            print("%s: %s" % (name, fetch_one(server, a.profile)))
        # the last four: an answer that is not shaped as expected must not stop the other servers
        except (console_api.ConsoleError, fetch_feed.PortalError, OSError,
                AttributeError, KeyError, TypeError, ValueError) as e:
            failures[name] = str(e)
            print("%s: FAILED, previous feed kept: %s" % (name, e), file=sys.stderr)
    if not found:
        sys.exit("No usable server in %s" % a.root)
    if not a.no_build:
        import build_page
        build_page.build_all(a.root, a.items, a.out, failures, a.hide_names)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
