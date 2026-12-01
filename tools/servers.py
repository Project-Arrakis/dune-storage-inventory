#!/usr/bin/env python3
"""One folder per server under data/servers/, each described by its own server.json."""
import json, os, re
from urllib.parse import urlsplit

SOURCES = ("api", "portal", "file")
KEYS = {"api": {"url", "character", "playerId", "keyEnv", "pin", "allowHttp", "grades", "sietches", "portal"},
        "portal": {"serverId"},
        "file": set()}
COMMON = {"source", "enabled", "label", "person"}


def load(root=os.path.join("data", "servers"), only=None, broken=None):
    """Return (servers, problems). A server is {name, folder, config}; a bad folder is reported.

    broken, if given, collects the names of folders whose server.json cannot be used, and names in
    `only` that match no folder."""
    servers, problems = [], []
    broken = [] if broken is None else broken
    if not os.path.isdir(root):
        return servers, ["%s does not exist; create one folder per server there" % root]
    # folder names match as the file system matches them: without case on Windows
    wanted = {os.path.normcase(name): name for name in only or []}
    missing = dict(wanted)
    for name in sorted(os.listdir(root), key=str.lower):
        folder = os.path.join(root, name)
        if not os.path.isdir(folder) or (wanted and os.path.normcase(name) not in wanted):
            continue
        missing.pop(os.path.normcase(name), None)
        path = os.path.join(folder, "server.json")
        if not os.path.isfile(path):
            problems.append("%s: no server.json, skipped" % name)
            continue
        try:
            with open(path, encoding="utf-8-sig") as f:
                config = json.load(f)
            check(config)
        except (OSError, ValueError) as e:
            problems.append("%s: server.json not usable, server skipped: %s" % (name, e))
            broken.append(name)
            continue
        if config.get("enabled", True):
            servers.append({"name": name, "folder": folder, "config": config})
    for name in sorted(missing.values()):
        problems.append("%s: no such server folder" % name)
        broken.append(name)
    return servers, problems


def url_host(url):
    """The url's host name in lower case, without port or brackets; "" if there is none."""
    try:
        return (urlsplit(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""


def key_problem(server, everyone):
    """Why this api server's key must not be used, or None. A key belongs to one console host."""
    config = server["config"]
    host = url_host(config["url"])
    if not host:
        return "the url must look like https://host or https://host:port"
    folder = host.replace(":", "-")  # an IPv6 address: ':' cannot be in a Windows folder name
    names = {host, folder}
    try:
        port = urlsplit(config["url"]).port
    except ValueError:
        port = None
    if port:  # "_" is in no host name, so this form cannot be read as another host
        names.add("%s_%d" % (folder, port))
    if server["name"].lower() not in names:
        return ('the key was not used: the folder name must be the host name in "url", so a key only goes '
                'to its own console. Rename the folder to "%s" (add _port for a second console on the same '
                'host), or correct "url" in server.json' % folder)
    variable = config.get("keyEnv")
    if variable:
        same = os.path.normcase  # environment variable names ignore case on Windows
        hosts = {url_host(other["config"]["url"]) for other in everyone
                 if other["config"]["source"] == "api"
                 and same(other["config"].get("keyEnv") or "") == same(variable)}
        if hosts - {host, ""}:
            return ('the key was not used: keyEnv "%s" is also set for another host (%s). Give each console '
                    "its own key in its own variable" % (variable, ", ".join(sorted(hosts - {host, ""}))))
    return None


def check(config):
    """Raise ValueError for a config that cannot be used. Keys starting with _ are comments."""
    if not isinstance(config, dict) or config.get("source") not in SOURCES:
        raise ValueError('server.json needs "source": one of %s' % ", ".join(SOURCES))
    source = config["source"]
    unknown = {k for k in config if not k.startswith("_")} - COMMON - KEYS[source]
    if unknown:  # a misspelt setting, or a key pasted where it does not belong
        raise ValueError("unknown setting(s) for source %s: %s" % (source, ", ".join(sorted(unknown))))
    required = {"api": ("url", "character"), "portal": ("serverId",), "file": ()}[source]
    for key in required:
        if not isinstance(config.get(key), str) or not config[key].strip():
            raise ValueError('source %s needs "%s"' % (source, key))
    if source == "portal" and not re.fullmatch(r"[A-Za-z0-9-]{1,64}", config["serverId"]):
        raise ValueError("serverId may only hold letters, digits and dashes")
    for key in ("enabled", "allowHttp", "grades"):
        if key in config and not isinstance(config[key], bool):
            raise ValueError('"%s" must be true or false' % key)
    for key in ("label", "keyEnv", "pin"):
        if key in config and not isinstance(config[key], str):
            raise ValueError('"%s" must be text' % key)
    if "person" in config and (not isinstance(config["person"], str) or not 0 < len(config["person"].strip()) <= 40):
        raise ValueError('"person" must be short text (1 to 40 characters) that names the same character on every server')
    if "portal" in config:
        portal = config["portal"]
        if source != "api":
            raise ValueError('"portal" only goes with source api; a portal or file server already has the whole feed')
        if (not isinstance(portal, dict) or set(portal) - {"serverId"} or not isinstance(portal.get("serverId"), str)
                or not re.fullmatch(r"[A-Za-z0-9-]{1,64}", portal["serverId"])):
            raise ValueError('"portal" must be {"serverId": "..."}, the id may only hold letters, digits and dashes')
    if "playerId" in config and (type(config["playerId"]) not in (str, int)
                                 or not re.fullmatch(r"[0-9]+", str(config["playerId"]))):
        raise ValueError('"playerId" must be your player ID in digits, such as 12 or "12"')
    if "keyEnv" in config and not config["keyEnv"].strip():
        raise ValueError('"keyEnv" must name an environment variable; leave it out to use api.key')
    if "sietches" in config and not (isinstance(config["sietches"], dict) and
                                     all(isinstance(name, str) for name in config["sietches"].values())):
        raise ValueError('"sietches" must map a partition number to a name in quotes')
    if source == "api":
        try:
            urlsplit(config["url"]).port
        except ValueError:
            raise ValueError('"url" is not a usable address; write it like https://host or '
                             "https://host:port, with the port a number up to 65535")


def console_player_path(server):
    """Where an api server's own numbers from the console (XP, vitals, wallet) are saved, or None for other sources."""
    config, folder = server["config"], server["folder"]
    return os.path.join(folder, "console-player.json") if config["source"] == "api" else None


def console_portal_path(server):
    """Where an api server WITHOUT a portal block keeps the player sections read from the console (bases, vehicles,
    skills, guild...), or None: a server with a portal feed uses that feed, and a portal or file server has no console."""
    config, folder = server["config"], server["folder"]
    return os.path.join(folder, "console-portal.json") if config["source"] == "api" and "portal" not in config else None


def portal_feed_path(server):
    """Where this server's whole-player feed is saved, or None if it has only storage (api without portal)."""
    config, folder = server["config"], server["folder"]
    if config["source"] == "api":
        return os.path.join(folder, "portal-feed.json") if "portal" in config else None
    return os.path.join(folder, "feed.json")
