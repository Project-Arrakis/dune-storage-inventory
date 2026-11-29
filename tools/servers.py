#!/usr/bin/env python3
"""One folder per server under data/servers/, each described by its own server.json."""
import json, os, re

SOURCES = ("api", "portal", "file")
KEYS = {"api": {"url", "character", "keyEnv", "pin", "allowHttp", "grades", "sietches"},
        "portal": {"serverId"},
        "file": set()}
COMMON = {"source", "enabled", "label"}


def load(root=os.path.join("data", "servers"), only=None):
    """Return (servers, problems). A server is {name, folder, config}; a bad folder is reported."""
    servers, problems = [], []
    if not os.path.isdir(root):
        return servers, ["%s does not exist; create one folder per server there" % root]
    for name in sorted(os.listdir(root), key=str.lower):
        folder = os.path.join(root, name)
        if not os.path.isdir(folder) or (only and name not in only):
            continue
        path = os.path.join(folder, "server.json")
        if not os.path.isfile(path):
            problems.append("%s: no server.json, skipped" % name)
            continue
        try:
            with open(path, encoding="utf-8-sig") as f:
                config = json.load(f)
            check(config)
        except (OSError, ValueError) as e:
            problems.append("%s: %s" % (name, e))
            continue
        if config.get("enabled", True):
            servers.append({"name": name, "folder": folder, "config": config})
    for name in sorted(only or []):
        if not os.path.isdir(os.path.join(root, name)):
            problems.append("%s: no such server folder" % name)
    return servers, problems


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
    if "label" in config and not isinstance(config["label"], str):
        raise ValueError('"label" must be text')
    if "sietches" in config and not isinstance(config["sietches"], dict):
        raise ValueError('"sietches" must map a partition number to a name')
