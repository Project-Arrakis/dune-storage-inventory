#!/usr/bin/env python3
"""Fetch every configured server, then build the web page and the private portal data.

  python tools/fetch_servers.py                    all servers in data/servers/
  python tools/fetch_servers.py --only NAME        one server (repeatable); the page still holds all
  python tools/fetch_servers.py --no-build         fetch only
  python tools/fetch_servers.py --hide-names       page without Sietch, base and box names

A server that fails keeps its previous feed; the others carry on. Exit code 1 if any failed, also
for a server.json that cannot be used.
An "api" folder is named after the host in its url. fetch_status.json in each fetched folder says
whether the last fetch worked.
"""
import argparse, datetime, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import build_inventory, console_api, fetch_feed, servers  # noqa: E402


def fetch_one(server, profile, everyone=None):
    """Fetch one server and save its feed. everyone: all configured servers, for the key check."""
    config, folder = server["config"], server["folder"]
    if config["source"] == "api":
        problem = servers.key_problem(server, everyone or [server])
        if problem:
            raise console_api.ConsoleError(problem)
        key = console_api.load_key(os.path.join(folder, "api.key"), config.get("keyEnv"))
        console = console_api.Console(config["url"], key, config.get("pin"), config.get("allowHttp", False))
        feed = console_api.fetch(console, config["character"], config.get("grades", True),
                                 config.get("sietches"), progress=lambda text: print(text, flush=True),
                                 player_id=config.get("playerId"))
    else:
        feed = fetch_feed.fetch_portal(config["serverId"], profile)
    fetch_feed.save_feed(feed, os.path.join(folder, "feed.json"))
    storage = feed["player"]["storage"]
    return "%d boxes, %d item rows%s" % (len(storage["containers"]), len(storage["items"]),
                                         ", CUT OFF by the portal" if storage.get("truncated") else "")


def fetch_portal_part(server, profile):
    """The second feed of an api server that has a "portal" block: the whole player, from the portal."""
    feed = fetch_feed.fetch_portal(server["config"]["portal"]["serverId"], profile)
    try:  # not save_feed: its "no items, so keep the old one" rule is for the storage count, and this feed's storage is not used
        build_inventory.check_feed(feed)
        data = json.dumps(feed).encode("utf-8")
    except (ValueError, RecursionError) as e:
        raise fetch_feed.NotSaved("the answer is not a usable feed, so it was not saved: %s" % e)
    fetch_feed.write_atomic(servers.portal_feed_path(server), data)
    return "player feed saved (the console count is still the one used for storage)"


def fetch_console_player_part(server):
    """An api server's own numbers (level, XP, vitals, wallet) from the console, for the portal summary.
    Never raises: a console that cannot say leaves the summary without those tiles."""
    config, folder = server["config"], server["folder"]
    notes = []
    try:
        key = console_api.load_key(os.path.join(folder, "api.key"), config.get("keyEnv"))
        console = console_api.Console(config["url"], key, config.get("pin"), config.get("allowHttp", False))
        try:
            actor = config.get("playerId")  # the id names the player; the name is only a search term (a namesake is never read, issue 299)
            data = console_api.player_status(console, config["character"], progress=notes.append, actor_id=actor)
            tabs = (console_api.portal_player(console, config["character"], progress=notes.append, actor_id=actor)
                    if servers.console_portal_path(server) else None)
        finally:
            console.close()
        if tabs:
            fetch_feed.write_atomic(servers.console_portal_path(server), json.dumps(tabs).encode("utf-8"))
        if data:
            fetch_feed.write_atomic(servers.console_player_path(server), json.dumps(data).encode("utf-8"))
    except Exception as e:  # an optional extra: whatever goes wrong must not fail the fetch
        notes.append("  Character numbers and tabs: %s, left out" % why(e))
        data = tabs = None
    finally:
        if not tabs:
            drop_old_tabs(server, notes)
    line = "character numbers saved (level, XP, vitals, wallet)" if data else "character numbers not read"
    if tabs:
        line += "; character tabs saved (%s)" % ", ".join(sorted(tabs["player"]))
    return line, notes


def drop_old_tabs(server, notes):
    """An older console-portal.json would show old bases and positions as if they were current, so it goes."""
    path = servers.console_portal_path(server)
    try:
        if path and os.path.isfile(path):
            os.remove(path)
    except OSError as e:
        notes.append("  Character tabs: the older copy could not be removed (%s); delete %s by hand" % (e, path))


def record(server, ok, portal_ok=None):
    """Note how the last fetch went, so that a later page build knows."""
    status = {"ok": ok, "at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
    if portal_ok is not None:
        status["portalOk"] = portal_ok
    try:
        fetch_feed.write_atomic(os.path.join(server["folder"], "fetch_status.json"),
                                json.dumps(status).encode("utf-8"))
    except OSError as e:
        print("WARNING: %s: could not write fetch_status.json (%s)" % (server["name"], e), file=sys.stderr)


def why(error):
    """A failure in words."""
    if isinstance(error, (console_api.ConsoleError, fetch_feed.PortalError, fetch_feed.NotSaved)):
        return str(error)
    if isinstance(error, OSError):
        return "could not read or write a file; close any program that has it open and run again (%s)" % error
    return "the answer could not be used (%s: %s)" % (type(error).__name__, error)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.join("data", "servers"))
    ap.add_argument("--only", action="append", help="server folder name; repeatable")
    ap.add_argument("--profile", default=fetch_feed.default_profile())
    ap.add_argument("--items", default=os.path.join("data", "items.json"))
    ap.add_argument("--out", default=os.path.join("data", "smugglers-ledger.html"))
    ap.add_argument("--portal-out", default=os.path.join("data", "portal"), help="where the private portal datasets go")
    ap.add_argument("--hide-names", action="store_true")
    ap.add_argument("--no-build", action="store_true")
    a = ap.parse_args(argv)

    broken = []  # a server.json that cannot be used, or an --only name with no folder: a failure too
    found, problems = servers.load(a.root, a.only, broken)
    for problem in problems:
        print("WARNING:", problem, file=sys.stderr)
    here = set(os.listdir(a.root)) if os.path.isdir(a.root) else set()
    for name in broken:
        folder = os.path.join(a.root, name)
        if name in here and os.path.isdir(folder):  # never a path typed after --only
            record({"name": name, "folder": folder}, False)
    if not found:
        sys.exit("No usable server in %s" % a.root)
    # a shared keyEnv is checked against every server, also those that --only leaves out
    everyone = servers.load(a.root)[0] if a.only else found
    if not a.no_build:
        import build_page
        try:
            build_page.load_catalog(a.items)  # find out now, not after fetching
        except build_page.CatalogError as e:
            sys.exit("%s\nNothing was fetched. Fix the item catalog, or add --no-build to fetch only." % e)
    failures, portal_failures = {}, {}
    for server in found:
        name = server["name"]
        if server["config"]["source"] == "file":
            print("%s: uses the feed.json you save yourself" % name)
            continue
        print("%s: fetching (%s)" % (name, server["config"]["source"]), flush=True)
        try:
            print("%s: %s" % (name, fetch_one(server, a.profile, everyone)))
        except Exception as e:  # whatever goes wrong with one server must not stop the others
            failures[name] = why(e)
            kept = os.path.isfile(os.path.join(server["folder"], "feed.json"))
            print("%s: FAILED, %s: %s" % (name, "previous feed kept" if kept else "no feed saved yet",
                                          failures[name]), file=sys.stderr)
            record(server, False)
        else:
            record(server, True)
        if server["config"]["source"] == "api" and name not in failures:
            line, notes = fetch_console_player_part(server)
            for note in notes:
                print("%s:%s" % (name, note), flush=True)
            print("%s: %s" % (name, line))
        if "portal" in server["config"]:  # kept apart: a failure here must not mark the storage count out of date
            try:
                print("%s: %s" % (name, fetch_portal_part(server, a.profile)))
            except Exception as e:
                portal_failures[name] = why(e)
                kept = os.path.isfile(servers.portal_feed_path(server))
                print("%s: player feed FAILED, %s: %s" % (name, "previous one kept" if kept else "none saved yet",
                                                         portal_failures[name]), file=sys.stderr)
                record(server, name not in failures, False)
            else:
                record(server, name not in failures, True)
    if not a.no_build:
        build_page.build_all(a.root, a.items, a.out, failures, a.hide_names)
        import build_portal
        problems = []
        try:
            build_portal.build_all(a.root, a.portal_out, problems=problems)
        except OSError as e:
            problems.append("could not write the portal data to %s (%s)" % (a.portal_out, e))
        for problem in problems:
            print("WARNING (portal):", problem, file=sys.stderr)
    sys.exit(1 if failures or portal_failures or broken else 0)


if __name__ == "__main__":
    main()
