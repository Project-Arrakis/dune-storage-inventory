# Hosted Player Portal: pilot deployment checklist (Phase C)

**Status: code and tests only. Nothing is deployed, no public port is opened, and this repository does not know where the operator's host is.** The server is `tools/hosted_pilot.py` (tests: `tests/test_hosted_pilot.py`). This page lists what the operator does to run it, and, in a separate part, the choices only the operator can make. It does not guess hosting details: where a detail is the operator's, it says so and stops.

Read first: [`HOSTED-PORTAL-THREAT-MODEL.md`](HOSTED-PORTAL-THREAT-MODEL.md) (sections 5 to 12 and 16) and [`HOSTED-PORTAL-DECISIONS.md`](HOSTED-PORTAL-DECISIONS.md).

## 1. What the pilot is, in one paragraph

A small web server, standard library only. Players sign in with Steam; the server checks the sign-in with Steam itself, then serves the one finished dataset linked to that Steam id by the operator's hand-made link table, through the existing portal page. It holds **no console key**, makes **no console call** and imports no console code; datasets arrive as files that `tools/build_hosted.py` wrote on the operator's own machine (Q2: the key stays where it is). Its **only** outbound connection is Steam's own "is this sign-in valid" check. It listens on `127.0.0.1` unless told otherwise, and it does not do TLS itself.

## 2. Steps the operator can do now, on their own machine (no decision needed)

1. **Build the datasets.** `python tools/build_hosted.py --players data/hosted-players.json` (at most 10 players). Read the WARNING lines: vehicles are dropped when a row does not say the viewer owns it, so a player whose vehicles are all dropped has none shown ("not reported").
2. **Make the link table by hand**, `data/hosted-links.json` (git ignores `data/`):

   ```json
   {"links": [
     {"steam_id": "<the player's 17-digit Steam id>", "dataset": "<the 32-hex file name from index.json>.json", "note": "free text for you"}
   ]}
   ```

   `index.json` (written by the builder, kept on your machine) says which file is which character; that is the only place the mapping lives. One Steam id to one dataset. Mark a row `"status": "disputed"` to freeze it. The server never reads `note`.
3. **Run it on this computer first:** `python tools/hosted_pilot.py --datasets data/hosted --init-state` the very first time (it creates the empty revoked list), and `python tools/hosted_pilot.py --datasets data/hosted` after that; open `http://127.0.0.1:8090/`. Nothing else can reach it. The link table and the revoked list default to `hosted-links.json` and `hosted-revoked.json` **next to the datasets folder** (absolute, not relative to where you start it), so a start from another folder finds the same files. The server **refuses to start** when the revoked list does not exist (without it every dataset a player deleted would be served again); if it disappears while running, nobody is served until it is back. Steam's OpenID sign-in should accept a local return address, but that is not verified here: the real Steam round trip has **not** been exercised by this repository (the tests use a stub), so this is the first real test of it.
4. **Freeze check.** Put the same dataset file under two Steam ids: the server must print a `FLAG:` line at start and show neither player anything. Remove the second row: the first player gets the data back without a restart (the table is re-read when its file changes).
5. **Delete check.** Sign in, choose "Unlink and delete my data": the dataset file is gone from the datasets folder, the token is in the revoked file (`data/hosted-revoked.json`), and signing in again shows nothing. A later copy of the same file is never served, and the server **deletes** any file whose token is on the revoked list the next time it handles a request. On your machine, `tools/build_hosted.py` reads the same revoked list (`--revoked FILE`, default `data/hosted-revoked.json` when it exists; copy the file from the host first) and **refuses to write that player again**, with a warning that names the server folder (not a person): take that player off the players list. Without this, the builder would reuse the player's file name and your next push (every 30 minutes) would write the deleted data back. A revoked name is never reused for anyone else. To let a player back in, remove their token from the revoked list by hand and add a link row.
6. **Read the server's log** while you do these: one fixed-shape line per request (event, status, request id, opaque player reference, error class, duration). If you ever see a name, an id, a path or a position in it, stop and report it.

## 3. Rules that hold when it runs anywhere

- **Copy only `<token>.json` files** to the host. Never `index.json` (it names whose each file is) and never `data/servers/` or any console file.
- **Never put a console key on the host.** The pilot has no setting for one.
- The link table holds Steam ids in plain text (Steam ids are public identifiers, but with the link they show who plays which character): keep it readable by the service account only, on an encrypted disk, and out of every backup that outlives the stated retention.
- **A frozen link is shown to nobody and is released only by the operator.** A player on a frozen link cannot delete it themselves: a second claimant must not be able to delete the first one's data. This **narrows the wording recorded for Q7** ("unlink and delete stay available to the player at any time"); see `HOSTED-PORTAL-DECISIONS.md`. Removing a row is how the operator ends a dispute, and the operator can delete a frozen dataset by hand.
- **The revoked list is part of the data.** Back it up with the datasets and restore it with them. A restore that brings back a dataset file without its revoked entry would serve a deleted player again, so restore the revoked list from the same time or later.
- Sessions and one-time sign-in states are held in memory only. A restart signs everyone out; that is by design.
- **Local plain-http cookies have no `__Host-` prefix.** The prefix needs the `Secure` attribute, which a plain-http address cannot use. That is accepted for `127.0.0.1` only; the server refuses a public address that is not `https`, and with `https` the cookies are `__Host-`, `Secure`, `HttpOnly` and `SameSite=Lax`.
- One process, one host. The pilot is sized for 10 players refreshed by file push; it is not built to scale out.

## 4. Before any real player is linked (entry conditions, threat model section 16)

Tick each; none is done by this repository.

- [ ] A review of this code by someone other than its author.
- [ ] A penetration test of the sign-in, the callback, the session cookie and the four POST actions on the real host (the tests here use a stub for Steam and a loopback port).
- [ ] The first real Steam sign-in confirmed: Steam's current OpenID documentation checked against `tools/hosted_pilot.py` (claimed id address form, the signed field list, the nonce format, the verification answer). The threat model, section 17 item 2, says this part was written from the protocol's general shape.
- [ ] A **deletion drill**: unlink and delete as a player, then check the file, the revoked record, the backups (they must expire within the stated window) and the logs.
- [ ] A **restore drill**: restore the host from backup and confirm that a deleted player's data does not come back (the revoked file must be restored too, or the deleted file must not be in the backup).
- [ ] The operator has accepted R1 to R4 of the threat model in writing and has the privacy notice (Q8).
- [ ] The dataset files on the host are byte-identical to what `build_hosted.py` wrote.
- [ ] The two-player leak test (`tests/test_build_hosted.py`) and the HTTP isolation tests (`tests/test_hosted_pilot.py`) pass on the exact commit that is deployed.

## 5. Decisions only the operator can make (nothing here is guessed)

Each needs an answer before the checklist above can be finished. Record the answers next to the decision record.

1. **Where it runs.** The machine or service, its operating system, who has an account on it. (Q3 says the operator alone has access; where "the host" is, is not decided.)
2. **The public address and name.** The `--public-url` players will use, who owns the domain, and the DNS record. It must be `https`; the server refuses a public `http` address.
3. **TLS.** Which front terminates TLS (a reverse proxy or a platform feature), where the certificate comes from, and who renews it. The pilot never terminates TLS itself and sets `Secure` cookies and HSTS only when the public address is `https`.
4. **How the front reaches the pilot** and what it passes on: which header (if any) carries the client address so the rate limit can tell clients apart (`--forwarded-header NAME`; it is believed only from `127.0.0.1`, and the **last** line of that header, last value on it, is the one used: the one your proxy itself appended, never one a client sent), and that the front passes the original `Host` header unchanged (the pilot refuses any other host name).
5. **How datasets travel** from the operator's machine to the host, with what credential, and how often (Q6 says every 30 minutes). The host must never be able to log in back to the operator's machine.
6. **The port and the firewall.** Which port the pilot listens on behind the front, and the rule that nothing else is reachable.
7. **Supervision.** What restarts the process, where its standard error goes, and who looks at it.
8. **Log retention.** The threat model suggests 14 days; choose and state it. Logs never hold personal data by design, but the host's own access logs (the front's) may hold addresses: decide their retention too.
9. **Backups.** Where, encrypted how, and how long they live (the threat model suggests 30 days) so a deleted player is gone from backups within a stated time.
10. **Disk encryption at rest** for the datasets, the link table and the revoked file, which the pilot does not do itself.
11. **The rate limits.** The defaults are in `DEFAULT_LIMITS` in `tools/hosted_pilot.py`; change them only if players behind one shared address (a household, a school) are being refused.
12. **The privacy notice** wording and which law applies where the operator and the players are (Q8; this repository gives no legal advice). The pilot's page carries a short plain notice; the operator confirms it is enough.
13. **Who is told, and how fast,** when the server prints a `FLAG:` line (a second claim, a Steam id with two datasets, a disputed row), and who decides.
14. **Incident contact** for players and what is done if the host or a session store is suspected compromised (at least: stop the process, which signs everyone out, and rotate nothing because no key is held).
15. **Whether a player with several characters or several servers** is worth a rule. The pilot allows one dataset per Steam id and freezes anything else.

## 6. What this pilot does not do (so nobody assumes it does)

- It does not terminate TLS, store anything in a database, encrypt at rest, or run more than one copy.
- It does not read or write the console, and it cannot refresh a dataset: the operator's machine does that by pushing a new file under the same name.
- It does not link anyone by itself. There is no self-service linking (Phase E) and no in-game challenge.
- The link table is not hashed at rest. The server hashes Steam ids in memory only.
- Anyone with a Steam account can sign in and hold a session, linked or not (every sign-in looks the same on purpose). Sessions, one-time sign-in states and seen sign-in nonces are capped in memory (5000, 2000 and 5000), and one Steam account holds at most 5 sessions (its oldest is dropped for a new one). The sign-in routes are rate limited per client, but a determined flood from many addresses could fill the tables and refuse new sign-ins until the entries expire (states after 10 minutes, nonces after 20, sessions after 12 hours idle). Nonces are recorded only for genuine Steam sign-ins, so 10 players cannot fill their table by themselves. Restarting the process clears all three. Front-door limits of the operator's host are the real answer.
- The Steam round trip is covered by a stub in the tests. The real one is the first item to prove (section 4).
