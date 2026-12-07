"""The template files in deploy/: the portal's unit, the port filter, the log-retention setting, the one path convention, the required
unit names and the check of a deployed commit (issue 231). Nothing here loads a file into systemd or the firewall: the tests read the
templates and tie them to the code and to the deployment page."""
import glob, ipaddress, os, re, shutil, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import hosted_pilot  # noqa: E402

DEPLOY = os.path.join(ROOT, "deploy")
PORTAL_UNIT = os.path.join(DEPLOY, "imperium", "imperium.service")
FILTER_UNIT = os.path.join(DEPLOY, "imperium", "imperium-portfilter.service")
FILTER_RULES = os.path.join(DEPLOY, "imperium", "imperium-portfilter.nft")
RETENTION = os.path.join(DEPLOY, "imperium", "imperium-journald-retention.conf")
VERIFY = os.path.join(DEPLOY, "imperium", "imperium-verify-commit.sh")
COLLECTOR_UNIT = os.path.join(DEPLOY, "hosted-collector", "imperium-collector.service")
TEMPLATES = ("imperium.service", "imperium-portfilter.service", "imperium-portfilter.nft", "imperium-journald-retention.conf",
             "imperium-verify-commit.sh", "imperium-collector.service", "imperium-backup.service", "imperium-flags.service",
             "imperium-alert-collector.service", "imperium-alert-backup.service")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def settings(path):
    """name -> list of values, with continuation lines joined and comments dropped."""
    out = {}
    for raw in read(path).replace("\\\n", " ").splitlines():
        if "=" in raw and not raw.lstrip().startswith(("#", ";")):
            name, _, value = raw.partition("=")
            out.setdefault(name.strip(), []).append(value.strip())
    return out


def deploy_files():
    return [p for p in glob.glob(os.path.join(DEPLOY, "**", "*"), recursive=True) if os.path.isfile(p)]


class PortalUnit(unittest.TestCase):
    def test_it_is_called_imperium_and_the_watcher_looks_for_that_name(self):
        self.assertTrue(os.path.isfile(PORTAL_UNIT))
        watcher = read(os.path.join(ROOT, "tools", "flag_watcher.py"))
        self.assertIn('"imperium"', watcher)  # the journal it reads is the unit of that name
        self.assertIn("Before=imperium.service", read(os.path.join(DEPLOY, "imperium", "imperium-flags.service")))

    def test_it_is_locked_down(self):
        s = settings(PORTAL_UNIT)
        for name, value in (("NoNewPrivileges", "yes"), ("ProtectSystem", "strict"), ("ProtectHome", "yes"), ("PrivateTmp", "yes"),
                            ("PrivateDevices", "yes"), ("Restart", "on-failure"), ("CapabilityBoundingSet", ""), ("AmbientCapabilities", ""),
                            ("ProtectKernelTunables", "yes"), ("ProtectControlGroups", "yes"), ("SystemCallArchitectures", "native"),
                            ("RestrictAddressFamilies", "AF_UNIX AF_INET AF_INET6"), ("UMask", "0077")):
            self.assertEqual(s.get(name), [value], name)
        self.assertNotIn(s["User"], (["root"], []))
        self.assertNotEqual(s["User"], ["imperium-collector"])  # never the collector's user, never another service's
        self.assertNotIn("IPAddressDeny", s)  # its one outbound connection is Steam's, reached by name: no address list can be right

    def test_the_limits_are_explicit_and_cover_the_servers_threads(self):
        s = settings(PORTAL_UNIT)
        for name in ("MemoryMax", "TasksMax", "LimitNOFILE", "MemorySwapMax"):
            self.assertIn(name, s, name)
        # up to three threads per connection (the request, the deadline timer, the header timer) and a few of the server's own
        self.assertGreaterEqual(int(s["TasksMax"][0]), 3 * hosted_pilot.MAX_CONNECTIONS + 64)
        self.assertGreaterEqual(int(s["LimitNOFILE"][0]), hosted_pilot.MAX_CONNECTIONS + 256)
        self.assertGreater(int(s["TasksMax"][0]), int(settings(COLLECTOR_UNIT)["TasksMax"][0]))  # the collector's 32 would break a page boot

    def test_the_command_uses_flags_the_server_has_and_the_one_checkout_path(self):
        command = " ".join(settings(PORTAL_UNIT)["ExecStart"])
        self.assertIn("/opt/imperium/app/tools/hosted_pilot.py", command)
        source = read(os.path.join(ROOT, "tools", "hosted_pilot.py"))
        flags = re.findall(r"(--[a-z][a-z-]+)", command)
        self.assertTrue(flags)
        for flag in flags:
            self.assertIn('"%s"' % flag, source, flag)
        for banned in ("--init-state", "--purge-deleted-rows", "--dry-run"):
            self.assertNotIn(banned, command)  # a start-once flag or a tool, never the service
        self.assertIn("--allow-network", command)  # one LAN address behind the front ...
        self.assertIn("--trusted-proxy", command)
        self.assertIn("--public-url https://", command)  # ... and the server refuses a public address that is not https
        self.assertNotIn("0.0.0.0", command)  # never a wildcard

    def test_it_may_write_exactly_the_folders_the_server_writes(self):
        s = settings(PORTAL_UNIT)
        command = " ".join(s["ExecStart"])
        writable = set(" ".join(s["ReadWritePaths"]).split())
        arg = lambda name: re.search(name + r" (\S+)", command).group(1)
        self.assertEqual(writable, {arg("--datasets"), os.path.dirname(arg("--links")), os.path.dirname(arg("--state")), arg("--spool")})
        self.assertIn(os.path.dirname(arg("--links")), writable)  # unlink takes the player's rows out of the table (deployment page 3a)
        for path in writable:
            self.assertTrue(path.startswith("/var/lib/imperium/"), path)
        self.assertEqual(s["ReadOnlyPaths"], ["/opt/imperium/app"])

    def test_it_requires_the_port_filter_and_the_filter_starts_first(self):
        s = settings(PORTAL_UNIT)
        self.assertIn("imperium-portfilter.service", " ".join(s["Requires"]))
        self.assertIn("imperium-portfilter.service", " ".join(s["After"]))
        self.assertIn("imperium.service", " ".join(settings(FILTER_UNIT)["Before"]))

    def test_it_holds_no_secret(self):
        text = read(PORTAL_UNIT)
        for banned in ("dak_", "AGE-SECRET-KEY", "Environment=", "EnvironmentFile", "--key", "webhook"):
            self.assertNotIn(banned, text)


class PortFilter(unittest.TestCase):
    def rules(self):
        return read(FILTER_RULES)

    def test_it_filters_the_portals_one_port_and_nothing_else(self):
        text = self.rules()
        body = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
        ports = set(re.findall(r"dport (\d+)", body))
        self.assertEqual(len(ports), 1)
        command = " ".join(settings(PORTAL_UNIT)["ExecStart"])
        self.assertEqual(ports, {re.search(r"--port (\d+)", command).group(1)})
        self.assertIn("policy accept", body)  # no default deny: the host's other services and remote access are untouched
        self.assertNotIn("policy drop", body)
        self.assertRegex(body, r"tcp dport \d+ drop\s*\n\s*\}")  # the drop is the last rule for that port
        self.assertEqual(len(re.findall(r"\bdrop\b", body)), 1)

    def test_only_this_machine_and_the_trusted_front_may_reach_the_port(self):
        body = "\n".join(l for l in self.rules().splitlines() if not l.lstrip().startswith("#"))
        accepted = re.findall(r"ip saddr (\S+) tcp dport \d+ accept", body)
        command = " ".join(settings(PORTAL_UNIT)["ExecStart"])
        self.assertEqual(accepted, re.findall(r"--trusted-proxy (\S+)", command))  # the address the server believes is the one let through
        self.assertIn('iifname "lo" tcp dport', body)

    def test_a_reload_replaces_only_its_own_table(self):
        text = self.rules()
        add, delete, define = (text.index(s) for s in ("add table inet imperium_portfilter", "delete table inet imperium_portfilter",
                                                       "table inet imperium_portfilter {"))
        self.assertLess(add, delete)
        self.assertLess(delete, define)
        self.assertNotIn("flush ruleset", text)  # that would remove every other service's rules
        s = settings(FILTER_UNIT)
        self.assertEqual(s["Type"], ["oneshot"])
        self.assertEqual(s["RemainAfterExit"], ["yes"])
        self.assertEqual(s["ExecStart"], s["ExecReload"])
        self.assertEqual(s["ExecStop"], ["/usr/sbin/nft delete table inet imperium_portfilter"])
        self.assertEqual(s["CapabilityBoundingSet"], ["CAP_NET_ADMIN"])  # it changes the firewall and nothing else
        self.assertIn("/etc/imperium/portfilter.nft", s["ExecStart"][0])
        self.assertIn("[Install]", read(FILTER_UNIT))


class Retention(unittest.TestCase):
    def test_the_journal_keeps_14_days_and_says_it_applies_to_the_whole_host(self):
        text = read(RETENTION)
        s = settings(RETENTION)
        self.assertEqual(s["MaxRetentionSec"], ["14day"])  # the operator's answer (deployment page, section 5, item 8)
        self.assertEqual(s["MaxFileSec"], ["1day"])  # an archived file is what is removed: the active one is archived daily
        self.assertNotIn("SystemMaxUse", s)  # the size caps stay as the host has them
        self.assertIn("[Journal]", text)
        self.assertRegex(text, r"(?i)every service on the host")


class PathsAndNames(unittest.TestCase):
    def test_one_checkout_path_in_every_file(self):
        for path in deploy_files():
            for m in re.finditer(r"/opt/imperium(?!/app\b)\S*", read(path)):
                self.fail("%s names the checkout as %s: the one path is /opt/imperium/app" % (os.path.relpath(path, ROOT), m.group(0)))
        for path in (COLLECTOR_UNIT, os.path.join(DEPLOY, "imperium", "imperium-flags.service"), PORTAL_UNIT):
            self.assertIn("/opt/imperium/app/tools/", read(path), path)
        self.assertIn('"${IMPERIUM_APP_DIR:-/opt/imperium/app}"', read(os.path.join(DEPLOY, "imperium", "imperium-backup.sh")))

    def test_only_documentation_addresses_in_the_templates(self):
        net = ipaddress.ip_network("192.0.2.0/24")
        found = 0
        for path in deploy_files():
            for text in re.findall(r"(?<![0-9.])(\d{1,3}(?:\.\d{1,3}){3})(?![0-9.])", read(path)):
                found += 1
                self.assertIn(ipaddress.ip_address(text), net, "%s: %s" % (os.path.relpath(path, ROOT), text))
        self.assertGreaterEqual(found, 5)

    def test_the_unit_names_are_the_ones_the_page_says_are_required(self):
        page = read(os.path.join(ROOT, "docs", "HOSTED-PORTAL-DEPLOYMENT.md"))
        section = page[page.index("## 7a."):page.index("## 8. Self-service")]
        for name in ("imperium", "imperium-collector", "imperium-backup", "imperium-portfilter"):
            self.assertIn("`%s`" % name, section, name)
        self.assertIn("**must be called `imperium`**", section)
        self.assertTrue(os.path.isfile(os.path.join(DEPLOY, "imperium", "imperium.service")))
        self.assertTrue(os.path.isfile(COLLECTOR_UNIT))
        self.assertTrue(os.path.isfile(os.path.join(DEPLOY, "imperium", "imperium-backup.service")))

    def test_the_page_names_every_template_and_the_deploy_by_commit_steps(self):
        page = read(os.path.join(ROOT, "docs", "HOSTED-PORTAL-DEPLOYMENT.md"))
        section = page[page.index("## 7a."):page.index("## 8. Self-service")]
        for name in TEMPLATES:
            self.assertIn(name, section, name)
        self.assertIn("40-digit id", section)
        self.assertIn("checkout --detach", section)
        self.assertIn("imperium-verify-commit.sh <id>", section)

    def test_no_template_is_a_secret_or_a_live_value(self):
        for path in deploy_files():
            text = read(path)
            for banned in ("dak_", "AGE-SECRET-KEY", "darkdante", "discord.com/api/webhooks"):
                self.assertNotIn(banned, text, path)


@unittest.skipUnless(shutil.which("git") and shutil.which("sh"), "needs git and sh")
class VerifyCommit(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, True)
        self.env = dict(os.environ, HOME=self.home, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t")
        self.git("init", "-q", "-b", "main")
        with open(os.path.join(self.dir, "a.txt"), "w") as f:
            f.write("one\n")
        self.git("add", "a.txt")
        self.git("-c", "commit.gpgsign=false", "commit", "-q", "-m", "first")
        self.first = self.git("rev-parse", "HEAD").strip()

    def git(self, *args):
        done = subprocess.run(["git", "-C", self.dir] + list(args), capture_output=True, text=True, env=self.env)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def run_check(self, *args):
        done = subprocess.run(["sh", VERIFY] + list(args), capture_output=True, text=True, env=self.env)
        return done.returncode, done.stdout + done.stderr

    def test_the_exact_commit_of_a_clean_checkout_is_ok(self):
        code, out = self.run_check(self.first, self.dir)
        self.assertEqual(code, 0, out)
        self.assertIn("ok " + self.first, out)

    def test_another_commit_is_refused_and_both_ids_are_named(self):
        with open(os.path.join(self.dir, "a.txt"), "w") as f:
            f.write("two\n")
        self.git("-c", "commit.gpgsign=false", "commit", "-q", "-a", "-m", "second")
        code, out = self.run_check(self.first, self.dir)
        self.assertEqual(code, 1)
        self.assertIn(self.first, out)
        self.assertIn(self.git("rev-parse", "HEAD").strip(), out)

    def test_a_changed_or_an_untracked_file_is_refused(self):
        with open(os.path.join(self.dir, "a.txt"), "w") as f:
            f.write("changed\n")
        self.assertEqual(self.run_check(self.first, self.dir)[0], 1)
        self.git("checkout", "--", "a.txt")
        self.assertEqual(self.run_check(self.first, self.dir)[0], 0)
        with open(os.path.join(self.dir, "stray.txt"), "w") as f:
            f.write("x\n")
        self.assertEqual(self.run_check(self.first, self.dir)[0], 1)

    def test_a_short_or_odd_id_or_a_missing_folder_is_a_usage_error(self):
        for bad in ("", self.first[:12], self.first.upper(), "main", self.first + "0", "../" + self.first[:37]):
            self.assertEqual(self.run_check(bad, self.dir)[0], 2, bad)
        self.assertEqual(self.run_check(self.first, os.path.join(self.dir, "nowhere"))[0], 2)

    def test_a_folder_that_is_not_a_checkout_is_refused(self):
        other = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, other, True)
        self.assertEqual(self.run_check(self.first, other)[0], 1)


if __name__ == "__main__":
    unittest.main()
