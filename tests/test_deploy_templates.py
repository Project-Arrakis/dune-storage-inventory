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
BACKUP_UNIT = os.path.join(DEPLOY, "imperium", "imperium-backup.service")
BACKUP_SCRIPT = os.path.join(DEPLOY, "imperium", "imperium-backup.sh")
FLAGS_UNIT = os.path.join(DEPLOY, "imperium", "imperium-flags.service")
ALERT_UNITS = (os.path.join(DEPLOY, "imperium", "imperium-alert-collector.service"), os.path.join(DEPLOY, "imperium", "imperium-alert-backup.service"),
               os.path.join(DEPLOY, "imperium", "imperium-alert-portal.service"))
STUB_RESOLVER = "127.0.0.53"
TEMPLATES = ("imperium.service", "imperium-portfilter.service", "imperium-portfilter.nft", "imperium-journald-retention.conf",
             "imperium-verify-commit.sh", "imperium-collector.service", "imperium-backup.service", "imperium-flags.service",
             "imperium-alert-collector.service", "imperium-alert-backup.service", "imperium-alert-portal.service")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def settings(path, section=None):
    """name -> list of values, with continuation lines joined and comments dropped. With SECTION ("Unit", "Service", "Install") only the
    lines of that section count: an option in the wrong section does nothing in systemd, so it must not satisfy a test."""
    out, current = {}, None
    for raw in read(path).replace("\\\n", " ").splitlines():
        line = raw.strip()
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1]
        elif "=" in raw and not raw.lstrip().startswith(("#", ";")) and (section is None or current == section):
            name, _, value = raw.partition("=")
            out.setdefault(name.strip(), []).append(value.strip())
    return out


def comment_above(path, needle):
    """The comment block above the first line that starts with NEEDLE, past at most three directive lines of the same group."""
    lines = read(path).split("\n")
    at = [k for k, l in enumerate(lines) if l.startswith(needle)][0]
    k, skipped = at - 1, 0
    while k >= 0 and not lines[k].startswith("#") and skipped < 3:
        k, skipped = k - 1, skipped + 1
    block = []
    while k >= 0 and lines[k].startswith("#"):
        block.append(lines[k])
        k -= 1
    return "\n".join(reversed(block))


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

    def test_a_portal_that_keeps_failing_reaches_the_failed_state_and_the_operator_is_told(self):
        """Issue 318: Restart=on-failure with no start limit restarted a portal that cannot start every 5 seconds for ever, and nothing
        told the operator. The limit must be reachable (its burst of starts fits inside its interval at the restart wait) and the hook set."""
        s = settings(PORTAL_UNIT, "Unit")  # in [Unit]: an option in the wrong section does nothing in systemd
        service = settings(PORTAL_UNIT, "Service")
        self.assertEqual(s.get("OnFailure"), ["imperium-alert-portal.service"])
        interval, burst = int(s["StartLimitIntervalSec"][0]), int(s["StartLimitBurst"][0])
        self.assertGreater(interval, 0)  # 0 would switch the limit off
        self.assertGreaterEqual(burst, 2)
        wait = int(service["RestartSec"][0])
        # the burst-th start comes (burst - 1) waits after the first: it must still be inside the interval, or the limit is never reached
        self.assertLess(burst * wait, interval)  # `burst` starts pass and the next one is refused: it comes `burst` waits after the first
        # ... and a short failure that one more restart would cure is not made permanent within seconds: it takes at least two minutes
        self.assertGreaterEqual(burst * wait, 120)
        self.assertEqual(service.get("Restart"), ["on-failure"])
        self.assertNotIn("OnFailure", service)  # not in [Service]

    def test_the_failure_hook_exists_and_posts_the_text_the_tool_has_for_the_portal(self):
        import flag_watcher
        hook = os.path.join(DEPLOY, "imperium", settings(PORTAL_UNIT, "Unit")["OnFailure"][0])
        self.assertTrue(os.path.isfile(hook), hook)
        self.assertIn(hook, ALERT_UNITS)  # held to the same limits as the other two hooks (TightenedUnits)
        exec_start = " ".join(settings(hook, "Service")["ExecStart"])
        self.assertTrue(exec_start.endswith("--notify portal"), exec_start)
        self.assertIn("portal", flag_watcher.NOTIFY)
        self.assertEqual(settings(hook, "Service")["Type"], ["oneshot"])
        self.assertNotIn("[Install]", read(hook))  # started by the portal's unit only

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
        self.assertIn("[Journal]", text)
        self.assertRegex(text, r"(?i)every service on the host")
        self.assertRegex(text, r"(?m)^#MaxRetentionSec=14day$")  # the operator's answer (deployment page, section 5, item 8), kept as phase 2
        self.assertNotIn("SystemMaxUse", s)  # the size caps stay as the host has them

    def test_the_age_limit_is_not_active_until_the_second_phase(self):
        """Issue 305: journald removes a whole file whose OLDEST entry is past the age. On a host with one long active journal an active
        MaxRetentionSec deletes every older log at once. The template ships the file rotation only; the age is a commented second phase."""
        s = settings(RETENTION)
        self.assertEqual(s["MaxFileSec"], ["1day"])  # phase 1: the active file is closed daily, nothing is deleted by age
        self.assertNotIn("MaxRetentionSec", s)  # phase 2 is a comment the operator enables by hand, later
        text = read(RETENTION)
        self.assertRegex(text, r"(?i)WHOLE journal file")
        self.assertRegex(text, r"(?i)oldest entry")
        self.assertRegex(text, r"(?i)head realtime")  # how to read a file's head time before changing anything
        self.assertIn("journalctl --header --file=", text)
        self.assertRegex(text, r"(?i)two phases")
        self.assertIn("SystemMaxFiles", text)  # daily files multiply the file count; the oldest go first past the host's limit
        self.assertIn('"systemctl restart systemd-journald"', text)  # a drop-in takes effect only after the restart

    def test_the_two_phase_paragraph_is_below_the_template_table_not_inside_it(self):
        lines = read(os.path.join(ROOT, "docs", "HOSTED-PORTAL-DEPLOYMENT.md")).splitlines()
        at = [i for i, l in enumerate(lines) if l.startswith("**Log retention in two phases")]
        self.assertEqual(len(at), 1)
        self.assertEqual(lines[at[0] - 1], "")
        self.assertTrue(lines[at[0] - 2].startswith("| `imperium/imperium-verify-commit.sh`"), "the paragraph must follow the table's last row")
        self.assertIn("SystemMaxFiles", lines[at[0]])
        self.assertIn("systemctl restart systemd-journald", lines[at[0]])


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
                if text == STUB_RESOLVER:  # systemd-resolved's stub, a loopback address on every host (issue 233): not a host fact
                    continue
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
        self.assertIn("final tag", section)
        self.assertIn("checkout --detach", section)
        self.assertIn("imperium-verify-commit.sh <tag>", section)

    def test_the_state_folder_has_the_group_bit_like_the_other_shared_folders(self):
        # issue 319: the portal rewrites the state file by writing a new one and renaming it; without the group bit the new file takes
        # the portal's own group and the collector cannot read it after the first deletion
        page = read(os.path.join(ROOT, "docs", "HOSTED-PORTAL-DEPLOYMENT.md"))
        section = page[page.index("### 8.4 Folders"):page.index("### 8.4a")]
        row = [r for r in section.splitlines() if r.startswith("| `/var/lib/imperium/state/")]
        self.assertEqual(len(row), 1)
        self.assertIn("`2750`", row[0])
        self.assertNotIn("`0750`", row[0])
        shared = [r for r in section.splitlines() if r.startswith(("| `/var/lib/imperium/datasets", "| `/var/lib/imperium/links", "| `/var/lib/imperium/spool"))]
        self.assertEqual(len(shared), 3)  # the three shared folders and the state folder all carry the group bit
        for r in shared:
            self.assertIn("`2770`", r)
        steps = page[page.index("### 8.5 The checklist"):page.index("### 8.6")]
        install = re.findall(r"install -d [^`]*?/var/lib/imperium/state", steps)
        self.assertEqual(len(install), 1)
        self.assertIn("-m 2750 ", install[0])
        self.assertNotIn("-m 0750", install[0])
        self.assertNotIn("0750 /var/lib/imperium/state", page)
        self.assertIn("`hosted-revoked.json` into `state` (`chmod 0640`, group `imperium-data`", steps)  # a moved file keeps its old group

    def test_both_deletion_drills_read_the_state_file_as_the_collectors_user(self):
        page = read(os.path.join(ROOT, "docs", "HOSTED-PORTAL-DEPLOYMENT.md"))
        read_as_collector = "sudo -u imperium-collector cat /var/lib/imperium/state/hosted-revoked.json >/dev/null"
        drill = page[page.index("**The deletion drill**"):page.index("**The deletion drill**") + 2500]
        self.assertIn(read_as_collector, drill)
        self.assertIn("on a host with the collector (section 8): the collector's user can still read the state file", drill)  # 3a also covers a host without one
        step13 = re.search(r"^13\. \*\*Before this goes beyond you:.*$", page, re.M).group(0)
        self.assertIn(read_as_collector, step13)

    def test_no_template_is_a_secret_or_a_live_value(self):
        for path in deploy_files():
            text = read(path)
            for banned in ("dak_", "AGE-SECRET-KEY", "darkdante", "discord.com/api/webhooks"):
                self.assertNotIn(banned, text, path)


class TightenedUnits(unittest.TestCase):
    """Issue 233: the backup job, the alert watcher and the collector, each held to the limits its job needs (templates only)."""

    def test_the_backup_job_keeps_one_capability_and_has_a_time_limit_and_a_call_filter(self):
        s = settings(BACKUP_UNIT, "Service")
        self.assertEqual(s.get("CapabilityBoundingSet"), ["CAP_DAC_READ_SEARCH"])  # read the service users' files; nothing else
        self.assertEqual(s.get("AmbientCapabilities"), [""])
        self.assertEqual(s.get("SystemCallFilter"), ["@system-service"])
        self.assertEqual(s.get("SystemCallErrorNumber"), ["EPERM"])  # a missing call is an error in the log, not a kill
        self.assertEqual(s.get("SystemCallArchitectures"), ["native"])
        self.assertEqual(s.get("RestrictSUIDSGID"), ["yes"])
        self.assertEqual(s.get("LimitFSIZE"), ["64M"])  # a pipe or a device swapped in cannot fill the disk
        limit = s.get("TimeoutStartSec")  # a oneshot unit has none by default: a pipe put in a table's place would hold it for ever
        self.assertTrue(limit and limit[0].isdigit() and 0 < int(limit[0]) <= 900, limit)
        self.assertEqual(s.get("Type"), ["oneshot"])
        for name, value in (("NoNewPrivileges", "yes"), ("ProtectSystem", "strict"), ("PrivateNetwork", "yes"), ("PrivateTmp", "yes")):
            self.assertEqual(s.get(name), [value], name)  # what it had before stays
        self.assertEqual(s["ReadWritePaths"], ["/var/backups/imperium"])
        self.assertNotIn("User", s)  # it still reads folders only the service users may enter, so it stays root (with the one capability)

    def test_the_backup_script_copies_plain_files_with_the_times_only(self):
        code = "\n".join(l for l in read(BACKUP_SCRIPT).splitlines() if not l.lstrip().startswith("#"))
        for needs_a_capability in ("chown", "chgrp", "mknod", "mount", "setcap", "chattr"):
            self.assertNotRegex(code, r"\b%s\b" % needs_a_capability)
        copies = re.findall(r"\bcp\b[^\n]*", code)
        self.assertEqual(len(copies), 1, copies)  # one copy command, and it is exactly this one: no owner (CAP_CHOWN), no mode
        self.assertTrue(copies[0].startswith('cp -P --preserve=timestamps -- "$1" '), copies[0])
        self.assertIn("CAP_DAC_READ_SEARCH", read(BACKUP_SCRIPT))  # the script's own header says why root keeps it

    def test_the_alert_watcher_and_its_hooks_reach_the_resolver_and_the_webhook_host_only(self):
        values = []
        for path in (FLAGS_UNIT,) + ALERT_UNITS:
            s = settings(path, "Service")
            name = os.path.basename(path)
            self.assertEqual(s.get("IPAddressDeny"), ["any"], name)
            allowed = s.get("IPAddressAllow", [])
            self.assertEqual(len(allowed), 2, name)  # the resolver and the webhook host's range: the second is the operator's to fill in
            self.assertIn(STUB_RESOLVER, allowed, name)  # the order of the lines is not pinned
            for value in allowed:
                self.assertNotIn(value, ("any", "localhost", "link-local", "multicast"), name)
                self.assertNotRegex(value, r"/[0-7]$", name)  # never a wide range
            self.assertEqual(s.get("RestrictAddressFamilies"), ["AF_INET AF_INET6 AF_UNIX"], name)
            self.assertEqual(s.get("CapabilityBoundingSet"), [""], name)  # what it had before stays
            values.append(sorted(allowed))
        self.assertEqual(len(values), 4)  # the watcher and the three hooks
        for other in values[1:]:
            self.assertEqual(values[0], other)  # the four units hold the same list (the page has the check on the host)

    def test_the_page_has_a_paragraph_on_the_portal_alerts_and_the_start_tests_of_the_new_hook(self):
        page = read(os.path.join(ROOT, "docs", "HOSTED-PORTAL-DEPLOYMENT.md"))
        self.assertIn("**Portal alerts (issue 318).**", page)
        paragraph = page[page.index("**Portal alerts (issue 318).**"):]
        paragraph = paragraph[:paragraph.index("\n")]
        unit = settings(PORTAL_UNIT)
        for needle in ("RestartSec=%s" % unit["RestartSec"][0], "StartLimitIntervalSec=%s" % unit["StartLimitIntervalSec"][0],
                       "StartLimitBurst=%s" % unit["StartLimitBurst"][0]):
            self.assertIn(needle, paragraph, needle)  # the page's numbers are the template's
        for needle in ("OnFailure=imperium-alert-portal.service", "stays down", "reset-failed imperium", "ninth", "imperium-portfilter", "inactive, not failed",
                       "err=PageChanged", "five of them come within five minutes", "start-limit-hit", "Scheduled restart job", "need a start test on a scratch host",
                       "systemctl start imperium-alert-portal.service"):
            self.assertIn(needle, paragraph, needle)
        seven_a = page[page.index("## 7a."):page.index("## 8. Self-service")]
        self.assertIn("systemctl start imperium-alert-portal.service", seven_a)  # the start test of the new hook
        step4 = page[page.index("4. **The portal's unit matches the template"):]
        self.assertIn("StartLimitBurst=%s" % settings(PORTAL_UNIT)["StartLimitBurst"][0], step4)
        self.assertIn("StartLimitIntervalSec=%s" % settings(PORTAL_UNIT)["StartLimitIntervalSec"][0], step4)

    def test_the_three_failure_hooks_are_the_same_unit_apart_from_their_name_and_text(self):
        """Issue 318: the portal's hook was copied from the collector's. A later change to one must not leave the others behind."""
        def shape(path):
            name = os.path.basename(path)[len("imperium-alert-"):-len(".service")]
            s = settings(path)
            command = re.sub(r"--notify \S+$", "--notify NAME", " ".join(s.pop("ExecStart")))
            s.pop("Description")
            block = comment_above(path, "IPAddressDeny")
            block = block.replace("imperium-flags imperium-alert-collector imperium-alert-backup imperium-alert-portal", "LIST")
            block = re.sub(r"imperium-alert-%s\b" % name, "imperium-alert-NAME", block)
            block = re.sub(r"the %s unit" % name, "the NAME unit", block)
            return command, s, block
        shapes = [shape(p) for p in ALERT_UNITS]
        self.assertEqual(len(shapes), 3)
        for other in shapes[1:]:
            self.assertEqual(shapes[0][0], other[0])
            self.assertEqual(shapes[0][1], other[1])
            self.assertEqual(shapes[0][2], other[2])

    def test_each_watcher_unit_names_its_own_start_test_and_the_hooks_no_longer_say_never_started_by_hand(self):
        self.assertIn("self-test", comment_above(FLAGS_UNIT, "IPAddressDeny"))
        for path in ALERT_UNITS:
            unit = os.path.basename(path)[:-len(".service")]
            self.assertIn('"systemctl start %s"' % unit, comment_above(path, "IPAddressDeny"), unit)
            text = read(path)
            self.assertNotIn("never started by hand", text)
            self.assertIn("started by hand only as the start test of the address list", text)
            self.assertIn("the watcher's own", text)
        self.assertRegex(read(FLAGS_UNIT), r"(?s)webhook is this watcher's OWN")
        self.assertEqual(settings(FLAGS_UNIT, "Service")["SupplementaryGroups"], ["systemd-journal"])  # a unit file alone does not filter the log

    def test_the_resolver_comments_say_where_127_0_0_53_is_the_default_and_to_read_resolv_conf_first(self):
        for path in (FLAGS_UNIT, COLLECTOR_UNIT) + ALERT_UNITS:
            text = read(path)
            self.assertIn("/etc/resolv.conf", text, path)
            self.assertIn("on Debian only when", text, path)
            self.assertNotIn("default on Debian and Ubuntu", text, path)

    def test_the_collector_reaches_the_console_and_one_resolver_address_not_the_whole_machine(self):
        s = settings(COLLECTOR_UNIT, "Service")
        self.assertEqual(s.get("IPAddressDeny"), ["any"])
        self.assertEqual(sorted(s.get("IPAddressAllow", [])), sorted([STUB_RESOLVER, "192.0.2.10"]))  # the order is not pinned
        self.assertNotIn("localhost", " ".join(s["IPAddressAllow"]))  # that was 127.0.0.0/8 and ::1: the portal's own port and every local service

    def test_the_collector_has_a_private_user_namespace_and_a_tighter_call_filter(self):
        s = settings(COLLECTOR_UNIT, "Service")
        self.assertEqual(s.get("PrivateUsers"), ["yes"])
        self.assertEqual(s.get("SystemCallFilter"), ["@system-service", "~@privileged @resources"])  # the order matters: the second removes from the first
        self.assertEqual(s.get("SystemCallErrorNumber"), ["EPERM"])
        for name, value in (("NoNewPrivileges", "yes"), ("CapabilityBoundingSet", ""), ("ProtectSystem", "strict"), ("RestrictNamespaces", "yes"),
                            ("SystemCallArchitectures", "native")):
            self.assertEqual(s.get(name), [value], name)  # what it had before stays
        self.assertEqual(s.get("SupplementaryGroups"), ["imperium-data"])  # the access of 8.4 still comes from this group

    def test_every_option_that_could_stop_a_service_starting_is_marked_as_needing_a_start_test(self):
        for path, needle in ((BACKUP_UNIT, "CapabilityBoundingSet=CAP_DAC_READ_SEARCH"), (BACKUP_UNIT, "SystemCallFilter=@system-service"),
                             (COLLECTOR_UNIT, "PrivateUsers=yes"), (COLLECTOR_UNIT, "SystemCallFilter=@system-service"),
                             (COLLECTOR_UNIT, "IPAddressDeny=any"), (FLAGS_UNIT, "IPAddressDeny=any")) + tuple((p, "IPAddressDeny=any") for p in ALERT_UNITS):
            self.assertIn("NEEDS A START TEST", comment_above(path, needle), "%s: %s" % (os.path.basename(path), needle))  # the comment block just above it

    def test_the_page_says_the_checkout_the_code_runs_from_is_root_owned_and_not_writable_by_a_service_user(self):
        page = read(os.path.join(ROOT, "docs", "HOSTED-PORTAL-DEPLOYMENT.md"))
        section = page[page.index("## 7a."):page.index("## 8. Self-service")]
        self.assertRegex(section, r"(?s)checkout.{0,400}owned by root.{0,200}not writable by any service user")
        self.assertIn("the backup job runs `tools/check_state_backup.py` from it **as root**", section)  # and says why

    def test_the_page_has_the_restore_owner_step_the_resolver_pre_check_and_the_identical_list_check(self):
        page = read(os.path.join(ROOT, "docs", "HOSTED-PORTAL-DEPLOYMENT.md"))
        seven = page[page.index("## 7. As built"):page.index("## 7a.")]
        self.assertIn("The copies are owned by root", seven)  # the backup keeps no owner: a restore gives the modes of 8.4 back
        self.assertIn("`chmod 0640`", seven)
        self.assertIn("`chmod 0660`", seven)
        self.assertIn("/etc/resolv.conf", page[page.index("## 7a."):page.index("## 8. Self-service")])
        self.assertIn("/etc/resolv.conf", page[page.index("## 9."):])
        self.assertIn("systemctl show -p IPAddressAllow imperium-flags imperium-alert-collector imperium-alert-backup imperium-alert-portal", page)
        self.assertIn("--self-test", page[page.index("## 7a."):page.index("## 8. Self-service")])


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
        self.git("update-ref", "refs/remotes/origin/main", self.first)  # as after a fetch: the commit is on main

    def git(self, *args):
        done = subprocess.run(["git", "-C", self.dir] + list(args), capture_output=True, text=True, env=self.env)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def run_test(self, *args):
        return self.run_check("--target", "test", *args)

    def run_check(self, *args):
        done = subprocess.run(["sh", VERIFY] + list(args), capture_output=True, text=True, env=self.env)
        return done.returncode, done.stdout + done.stderr

    def test_the_exact_commit_of_a_clean_checkout_is_ok(self):
        code, out = self.run_test(self.first, self.dir)
        self.assertEqual(code, 0, out)
        self.assertIn("ok " + self.first, out)

    def test_another_commit_is_refused_and_both_ids_are_named(self):
        with open(os.path.join(self.dir, "a.txt"), "w") as f:
            f.write("two\n")
        self.git("-c", "commit.gpgsign=false", "commit", "-q", "-a", "-m", "second")
        code, out = self.run_test(self.first, self.dir)
        self.assertEqual(code, 1)
        self.assertIn(self.first, out)
        self.assertIn(self.git("rev-parse", "HEAD").strip(), out)

    def test_a_changed_or_an_untracked_file_is_refused(self):
        with open(os.path.join(self.dir, "a.txt"), "w") as f:
            f.write("changed\n")
        self.assertEqual(self.run_test(self.first, self.dir)[0], 1)
        self.git("checkout", "--", "a.txt")
        self.assertEqual(self.run_test(self.first, self.dir)[0], 0)
        with open(os.path.join(self.dir, "stray.txt"), "w") as f:
            f.write("x\n")
        self.assertEqual(self.run_test(self.first, self.dir)[0], 1)

    def test_a_short_or_odd_id_or_a_missing_folder_is_a_usage_error(self):
        for bad in ("", self.first[:12], self.first.upper(), "main", self.first + "0", "../" + self.first[:37]):
            self.assertEqual(self.run_test(bad, self.dir)[0], 2, bad)
        self.assertEqual(self.run_test(self.first, os.path.join(self.dir, "nowhere"))[0], 2)

    def test_a_folder_that_is_not_a_checkout_is_refused(self):
        other = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, other, True)
        self.assertEqual(self.run_test(self.first, other)[0], 1)

    # Requirement 34: production takes a final annotated tag that is on origin/main; a test target also a candidate tag or a commit id.
    def tag(self, name, annotated=True):
        if annotated:
            self.git("-c", "commit.gpgsign=false", "tag", "-a", name, "-m", name)
        else:
            self.git("tag", name)

    def test_production_accepts_a_final_annotated_tag_and_prints_what_it_resolved(self):
        self.tag("v0.1.0")
        code, out = self.run_check("v0.1.0", self.dir)
        self.assertEqual(code, 0, out)
        for line in ("tag      v0.1.0 (annotated)", "commit   " + self.first, "on main  yes", "stage    final", "ok v0.1.0 " + self.first):
            self.assertIn(line, out)

    def test_production_refuses_a_commit_id_and_a_candidate_tag(self):
        self.tag("v0.1.0")
        self.tag("v0.1.0-rc.1")
        self.assertEqual(self.run_check(self.first, self.dir)[0], 2)
        code, out = self.run_check("v0.1.0-rc.1", self.dir)
        self.assertEqual(code, 2)
        self.assertIn("final tag", out)
        self.assertEqual(self.run_check("--target", "prod", self.first, self.dir)[0], 2)

    def test_a_test_target_accepts_a_candidate_tag_and_names_its_stage(self):
        self.tag("v0.1.0-rc.2")
        code, out = self.run_test("v0.1.0-rc.2", self.dir)
        self.assertEqual(code, 0, out)
        self.assertIn("stage    rc.2", out)

    def test_a_lightweight_or_a_missing_tag_is_refused(self):
        self.tag("v0.1.0", annotated=False)
        code, out = self.run_check("v0.1.0", self.dir)
        self.assertEqual(code, 1)
        self.assertIn("not an annotated tag", out)
        code, out = self.run_check("v0.2.0", self.dir)
        self.assertEqual(code, 1)
        self.assertIn("not in this checkout", out)

    def test_a_tag_whose_commit_is_not_on_origin_main_is_refused(self):
        with open(os.path.join(self.dir, "a.txt"), "w") as f:
            f.write("two\n")
        self.git("-c", "commit.gpgsign=false", "commit", "-q", "-a", "-m", "second")
        self.tag("v0.1.0")
        code, out = self.run_check("v0.1.0", self.dir)
        self.assertEqual(code, 1)
        self.assertIn("not on origin/main", out)

    def test_a_checkout_without_origin_main_is_refused_with_the_fetch_hint(self):
        self.tag("v0.1.0")
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        code, out = self.run_check("v0.1.0", self.dir)
        self.assertEqual(code, 1)
        self.assertIn("git fetch origin", out)

    def test_odd_tag_names_and_options_are_usage_errors(self):
        for bad in ("v1.0", "v01.0.0", "v1.0.0-rc1", "v1.0.0-rc.0", "v1.0.0-gamma.1", "v1.0.0-alpha.1", "1.0.0", "v1.0.0+x", "v1.0.0\nv1.0.1"):
            self.assertEqual(self.run_test(bad, self.dir)[0], 2, bad)
        self.assertEqual(self.run_check("--target", "staging", "v1.0.0", self.dir)[0], 2)
        self.assertEqual(self.run_check("--bogus", "v1.0.0", self.dir)[0], 2)


if __name__ == "__main__":
    unittest.main()
