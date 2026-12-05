# Hosted Player Portal: threat model and design

Status: **design only**. Nothing in this document is built, and nothing in it may be built before the operator has answered the open questions in section 15. No code, hosting, Steam call or console call accompanies it.

This is the step that [`PORTAL.md`](PORTAL.md) ("Later") names before any hosted build: letting other players of a server link their Steam account and see their own character's data on a hosted site, the way the private portal shows the operator theirs. It describes what would be protected, who could attack it, what this repository's code gives today and what it does not, and the smallest safe first step.

Every name, id and address here is invented or described, never real. A Steam id is written as "a 17-digit Steam id", a console player id as "an actor id".

## 1. Goals and non-goals

**Goals**

- G1. A player who proves they own a Steam account can see their own character's portal (summary, bases, vehicles, skills, specializations, Landsraad, market, server, activity, live map) on a hosted page, with the same look and the same "not reported, never zero" rule as the private portal.
- G2. A player can never read another player's data, by any route: a URL, an id, a guess, a shared cache, a log, an aggregate, an error message.
- G3. The hosted service holds the least data that makes G1 work: only linked players, only the fields the page shows, only the latest snapshot.
- G4. A compromise of the web front end must not hand over the console key, and a compromise of one player's session must not reveal anyone else.
- G5. A player can unlink and have their data deleted, and can see what is held about them.

**Non-goals**

- N1. Nothing is ever written to the game, the console or a character. The service sends GET requests to the console and nothing else (the rule of the existing tool).
- N2. No sign-in for the operator's own private portal changes: that stays local, unauthenticated and loopback-only (`tools/serve_page.py`). The hosted version is a different program that reuses the page and the allow-list, not a switch on the private one.
- N3. No public leaderboards, no search of other players, no "find a character by name", no sharing links, no guild officers' views, no cross-server "who is this person" (the private portal's `person` key stays an operator-side convenience and is not exposed).
- N4. No payments, no chat, no uploads, no user-generated content stored by the service.
- N5. Hide names (the page's screenshot switch) is a convenience, not an access control, and the design does not rely on it.
- N6. Defending against the operator of the console itself, who can already read everything in the game. The host operator is trusted with the data (section 3), and the design only limits how much they could be tricked or compromised into exposing.

## 2. What exists today (and what it does and does not give)

Facts from this repository at the time of writing, so the design starts from what is true.

| Today | What it gives a hosted version | What it does not give |
|---|---|---|
| `tools/build_portal.py` cuts every feed with `ALLOW`: a field reaches a dataset only if named; text is cut at 200 characters, lists at 2,000 rows. Ids, permission lists and unnamed sections never get in. | The right default for a hosted build: a new field in a console answer cannot leak by itself. A leak test (`tests/test_build_portal.py`) builds the Ledger and the portal from one feed full of marker values and fails if a marker escapes. | `ALLOW` is written for one operator's view. It keeps other players' names, roles, levels, status and "online members" in the guild section, and the world-wide Landsraad board and exchange listings. Those are fine for the operator and are **not** all fine for another player (section 9). |
| One dataset per character per server (`d1.json`, `d2.json`, ...), listed by `profile.json`. A dataset never holds another character's data. | The unit of isolation a hosted store needs: one object per (player, server). | The page loads every dataset the profile lists and builds "All characters" views (Currency, Guilds) across them. A hosted page must be given **only the viewer's own** datasets, chosen by the server from the session, never by a URL or a profile file the browser can edit. |
| `tools/console_api.py` finds a character by exact name (`/api/players/search`, `/api/bases/permission-candidates`), refuses a shared name, and optionally takes a console actor id from `server.json`. The id only goes into request paths and is never saved. | A working way to read one player's numbers once the actor id is known. | A name is not an identity: names can be shared (the tool already refuses that case), changed, or chosen to look like someone else's. The repository's own fixtures show no Steam id on any route, and the README says the console's own player id is **not** a Steam id. A test on a real console (2026-12-01, one character, section 7) shows that the plain GET route for one player does carry a platform id, so the Steam-id-to-character link has a source: one read per named player, on the operator's machine, never on the host. |
| The console key is read from an environment variable or a Windows-encrypted file, sent in the `Authorization` header, never printed or saved, redirects are not followed, the server certificate can be pinned, and `429` answers are waited out. | Good client habits for a server-side collector. | The key is an operator's key with read scopes across all players (players, bases, vehicles, specs, exchange, Landsraad, server status). Scopes limit **what kind** of data, not **whose**. A hosted collector needs a key that, if leaked, exposes every player on the server. That cost cannot be scoped away by this code. |
| The page (`portal/`) runs under `script-src 'self'; style-src 'self'`, builds elements from text only (`dom.js` allow-list, `svg.js` allow-list), stores only the theme id (one of the closed list in `js/themetable.js`, under the one key `imperium-theme` in `localStorage`, `js/theme.js`; a stored value outside the list is ignored, and applying a theme sets one attribute, never a style) and has one `fetch` (`load.js`), and `hygiene.test.mjs` enforces that. | The strongest XSS control available: content from other players (names, guild names, message of the day) can only ever become text. | No authentication, no cookies, no sessions, no CSRF protection (the page has no state-changing request, so none was needed), no rate limiting, no logging policy, no multi-tenant isolation, no retention or deletion, no abuse handling. All of that is new work. |
| `tools/serve_page.py` answers only a fixed list of file names, only GET and HEAD, only to loopback hosts, with `no-store` and `nosniff`. | A pattern: exact-name routing, no directory listing, no path joins from input. | It is a local file server, not a web application. It has no notion of a user. |

## 3. Actors

| Actor | Who | Trusted with | Assumed capability |
|---|---|---|---|
| A1. Linked player | A player who proved a Steam account and was mapped to a character | Their own datasets | Normal browser; can try to read others' data by changing ids, URLs, cookies, request bodies. May be malicious. |
| A2. Another player | A linked player acting against a different linked player | Their own datasets only | Same as A1, plus can put text into the game that the page will later show (a character, guild or base name, a message). |
| A3. Anonymous visitor | Anyone on the internet | Nothing | Can send any request, scan, scrape, enumerate. Knows public Steam ids (profile URLs are public). |
| A4. Host operator | Whoever runs the hosted service (may be the same person as the console operator) | All stored data and the collector's key | Can read everything stored. Can be phished, can make mistakes, can have a compromised machine. Assumed honest, not infallible. |
| A5. Console key holder | Anyone with the console key (the operator, or an attacker who stole it) | Every player's data the key's scopes cover | Can read all players' bases, wallets, positions and guilds on that server straight from the console, bypassing the hosted service entirely. |
| A6. Steam, or a party between the browser and Steam | Steam's sign-in service; a proxy, a hostile network, a malicious extension | An identity assertion | Can forge, replay or redirect a sign-in if the service does not verify it correctly (section 4). |
| A7. Hosting provider / network | The machine host, CDN, DNS | Ciphertext in transit; whatever is on disk | Can read disks and memory unless data is encrypted by keys they do not hold. |

## 4. Assets

Ordered by what a leak costs.

| Asset | Why it matters | Where it would live |
|---|---|---|
| **A. The console key** | Reads every player's bases, positions, wallets, guilds on that server. One leak is the whole population. | The collector only (never the web front end, never a browser). |
| **B. The link table**: (keyed Steam id) -> (server, actor id) | Joins a public identity to a person's in-game position data. Without it a dataset is anonymous; with it, a dataset has an owner. | The store, protected as strongly as the datasets. |
| **C. Datasets**: bases (with x, y), vehicles, wallets, Landsraad contribution, market listings, last seen, guild member names | Base positions are exactly what a raider wants; wallets and listings show who is rich. | The store, one object per (player, server). |
| **D. Session tokens and the Steam login state** | A stolen token is that player's view until it expires. | Server-side store; an opaque id in a cookie. |
| **E. Operational logs** | Easy to make accidentally hold names, ids and addresses of everyone. | Log store, with a rule (section 12). |
| **F. The page's code and the allow-list** | A tampered page or a widened allow-list is a leak by design. | The repository and the deployed artefact. |

## 5. Trust boundaries and data flow

```
 [Console]  --GET, key-->  [Collector]  --writes-->  [Store]  <--reads--  [Web front end]  <--HTTPS-->  [Browser]
 (all players)             holds key A      per (player,server)            holds NO key                  one player
                           reads linked      objects, link table,           authenticates, picks the
                           players only      encrypted at rest              dataset from the session
                                                  ^
                                                  |  Steam sign-in assertion (verified server-side)
                                              [Steam]
```

Boundaries, left to right:

1. **Console -> Collector.** The only place the key is used. Collector reads only linked players (it asks the store for the list) and only the routes the allow-list needs. Output is cut by `ALLOW` (extended, section 9) before it is written. The collector has no inbound network exposure at all: it initiates every connection.
2. **Collector -> Store.** One-way write of finished, already-cut datasets and the refresh time. The collector never reads session data and never sees a browser.
3. **Store -> Web front end.** Read-only for datasets and the link table; read-write for sessions only. The front end cannot reach the console and does not know the key. A front-end compromise yields the datasets of players who are linked (a serious but bounded leak), not the ability to read anyone else, and not the key.
4. **Web front end -> Browser.** TLS only. The browser never receives a dataset id it chose; it asks for "my data" and the server decides which objects that means.
5. **Web front end <-> Steam.** Server-side verification of the sign-in assertion (section 6).

Rule that holds the whole design: **the dataset a request may read is a function of the session alone.** No request field, header, path segment or query parameter ever names a player, a Steam id, an actor id or a dataset file.

## 6. Proving ownership of a Steam id

The proof is Steam's OpenID sign-in. What it is and where it is weak:

- Steam offers sign-in as OpenID 2.0 (an older protocol than OpenID Connect). A successful sign-in names the account by its Steam id in a "claimed id" URL on Steam's community site. It proves that **someone who controls that Steam account's credentials just authenticated**. It says nothing about the game, any character, or whether the person is the account's usual owner. (Check Steam's current documentation before building; this section describes the protocol's well-known shape and is a design input, not a spec.)
- A Steam id is **public**. Profile URLs expose it. It is an identifier, never a secret. Knowing a Steam id must never be enough to get anything, and no endpoint may confirm or deny that an id has a linked character.

Weaknesses and the required handling:

| Weakness | What goes wrong | Mitigation |
|---|---|---|
| Assertion not verified with Steam | A forged redirect claims any Steam id. | The server **always** verifies the returned assertion by sending it back to Steam's own endpoint (direct, server-to-server, TLS, normal certificate validation) and accepts only an explicit positive answer. The browser's word is never taken. |
| Claimed id format | A crafted claimed id from another host, or an extra path, is accepted. | Accept only the exact Steam community prefix followed by 17 digits and nothing else, from the verified response only. Reject everything else. |
| Replay | A captured assertion is submitted again later (or by a second party). | Bind the login to a one-time `state` value created before the redirect and kept server-side with a short expiry (minutes); consume it on first use; check the assertion's nonce is unseen inside Steam's validity window (keep seen nonces for that window); verify `return_to` and realm exactly equal what the server sent. Do not rely on Steam alone to refuse a replay. |
| Login CSRF / session fixation | An attacker makes a victim's browser complete the attacker's login, so the victim browses the attacker's session. | The `state` value is tied to the browser that started the login (a short-lived cookie set before the redirect). A callback without the matching cookie is refused. Issue a fresh session id on success; never accept a session id from a URL. |
| Open redirect | `return_to` is made to point somewhere else after login. | The return address is built on the server from a fixed configured host. No user-supplied redirect target, ever. After login the server redirects to a fixed path. |
| Account sharing, theft, Family Sharing | The Steam account is not controlled by the person who plays the character. | Cannot be solved by the protocol. The design accepts it and limits damage: the linked view is read-only, sessions are short, the player can sign out everywhere, the operator can unlink. This is an accepted risk (R2). |
| Phishing of the Steam login | A fake page captures Steam credentials. | Out of the service's control; the sign-in happens on Steam's domain. The service shows the address to expect and never asks for Steam credentials. |
| A proxy that strips TLS to Steam | Verification is answered by an attacker. | Verification goes to a fixed Steam host over TLS with default certificate validation; the service refuses to run with validation off and refuses redirects on that call. |
| Steam unavailable | Players cannot sign in; pressure to add a fallback. | No fallback sign-in. Existing sessions keep working until they expire. |

## 7. Mapping a Steam id to exactly one character per server

This is the weakest joint of the design, and it needs an honest statement.

**What the console gives today (in this repository):** players are found by character **name**, and identified by the console's own **actor id**. The existing tool takes the actor id from the operator's configuration and refuses a name shared by two players. The repository's own fixtures show `account_id` and `fls_id` on the profile and search rows, and neither is a Steam id; the README states the actor id is not a Steam id. A test on a real console (below) shows that the profile route carries one more field, a platform id.

**What the console cannot prove (as far as this repository shows):**

- That the person at the keyboard of Steam account X is the one who plays actor Y.
- That a character name belongs to one player (names can be shared and can change).
- That a Steam account has only one character on a server.

**What a real console returns (answered by a test, for one character, 2026-12-01).** A read-only test with the operator's existing key, on the operator's own character, showed that the plain GET route for one player, `/api/players/<actor id>` (the same `players:read` route the private portal already uses), returns a `player` object with a `platform_id` (a 17-digit string of the Steam-id form) and a `platform_name` of "Steam". The search rows carry only `account_id` (a short internal row number), `fls_id` and `funcom_id`, and none of those is a Steam id. A `/profile` route does not exist (404). The test printed shapes only and saved nothing. **One character, match confirmed by the operator on 2026-12-01:** the console's own Identity dialog (platform identity: Steam ID, Funcom ID, FLS ID; database identity: Account) shows the same value as `GET /api/players/<id>` `player.platform_id`, checked by the operator on one character. The console's UI shows that Identity dialog to the key's owner, so the data is **by design visible to an operator**; the API returns the same data one player at a time. No id from that check is recorded in this repository. It is one character: it is not shown for every player that the field is the Steam id of the account that plays the character.

**The earlier summary of the console's API reference was wrong or incomplete.** An agent's reading of the reference at `https://docs.dunedocker.app/reference/http-api` had reported that no documented route returns a platform id except the addon bridge call `players.identity.list` (a POST to the installed-addon bridge endpoint that needs an installed, approved addon with the players read permission and returns every character). The test above shows that a plain GET route returns it too. The addon route is still not called by anything in this repository and is still never given to a hosted site. See `HOSTED-PORTAL-DECISIONS.md`.

Consequences:

- **Option 1 is viable through a plain GET.** The operator's machine can build the Steam id to dataset link table automatically and read-only, with one GET per named player (at most 10, Q6), and the key never goes to the host. Steam sign-in proves the account and the console's platform id names the character, which is a strong link; the table no longer has to be mapped by hand to be made (the operator still reads it before the pilot uses it).
- **Superseded on 2026-12-02 for the operator's own server (see the decision record): the old rule was that the hosted side never holds a `players:read` key** (R3 unchanged, Q2). The same key could read every player's Steam id, one at a time, so it is never given to a hosted site, a collector or any key the hosted side can reach. The addon identity list (a POST, which breaks the GET-only rule N1) is also never given to one. **The operator has since accepted a collector on the host that holds such a key (Phase D), for the operator's own server only; section 8 says how the key is kept.**
- **A player's Steam id is personal data** and stays out of every dataset, log, error text, pull request and document. The allow-lists already keep it out: `build_portal.ALLOW` names the fields that may pass (neither `platform_id` nor `platform_name` is one), and the hosted check refuses any key ending in `id` and any text shaped like a Steam id. A test now fails if either field, or a Steam-id-shaped text, reaches a dataset.

**Candidate ways to link, strongest first. The operator must choose (section 15, Q1).**

1. **The console exposes the platform id on the player profile route.** (**Viable: tested on one real character on 2026-12-01**, see above; match confirmed by the operator on that character.) `GET /api/players/<actor id>` returns the platform id and platform name. Link by that: Steam sign-in proves the account, the console says which actor belongs to it. The link table is built on the operator's machine, read-only, one GET per named player, and the key stays there. Only a platform name of Steam counts; a missing, malformed or other-platform value skips that player. The character is found by its exact name, and a name shared by two players is refused, as everywhere in this repository; the Steam id comes from the console, not from the name. It needs a key that may read players, which is the least scope the private portal already uses (section 8).
2. **A challenge the player does in game, observed read-only.** After Steam sign-in the page shows a one-time code and the player makes a visible, harmless in-game change that carries it (for example a name or note the console later reports). The collector reads (GET) and, if it sees the code on exactly one actor, records the link and the player removes the code. Proves control of both the Steam session and the character without any write by the service. Costs: needs a field the player can set that the console reports; the code is visible to others while it is set; players must be told to remove it; a namesake race is possible, so the code must be long and single-use and a match on more than one actor is refused.
3. **Operator-approved linking.** The operator maps Steam ids to actors by hand (a list the operator maintains). Smallest and safest first step; does not scale; the operator is the proof. This was the decided method for the pilot (Q1) before option 1 was shown to work; it stays the fallback for a player the console gives no Steam platform id for, and for a row the operator wants to check by eye.

**Rules for whichever is chosen:**

- A dataset (one character on one server) belongs to **one** Steam id. A Steam id may link to **several** datasets (several characters or servers of one person; decided 2026-12-02): the pilot serves them to that player only, by position in the session's own list, and deletes all of them together on unlink. A dataset claimed by two Steam ids is frozen for both, and a frozen claimant is held back entirely.
- An actor id can be linked to **one** Steam id. A second claim on the same actor is refused and flagged to the operator, never silently replaced (it may be an account takeover, a handover, or an attack).
- A match by name alone is **never** a link.
- The link records when and how it was made, so it can be reviewed and revoked.
- Unlinking is immediate and deletes that player's datasets for that server.

## 8. Key handling

- **One key, held only by the collector.** The web front end, the store's read path and the browser never have it. Separate machines or at least separate accounts and secrets stores for the collector and the front end.
- **Least scopes.** Only the read scopes the allow-list needs: players, bases, vehicles (and their owners), specializations, exchange, Landsraad, server status. No write scope of any kind; no admin or console-command scope. Check the key cannot write before first use (a GET-only client is not a control if the key can write). **As built:** the collector refuses every console route outside an explicit action list (`ROUTES`, one Read scope per route; deployment page 8.4a), and `hosted_collector.py --check-key` asks the console, with one harmless GET per route class, whether the key has those Read scopes. The write side is still checked by hand in the console's key dialog, because no GET can show it.
- **What a leak costs, said plainly.** Scopes limit categories, not people: a leaked key reads every player's data in those categories on that server (A5), including players who never linked. The hosted service therefore **raises** the chance of that leak (a second place holds the key) and the operator must decide that is acceptable (Q2). This cannot be mitigated to zero; it can only be made rarer and shorter.
- **Storage.** The key lives in a secrets manager or an environment variable of the collector process, never in the repository, an image, a log, a config file in a shared folder, an error message or a dataset. The existing tool's rule (never print, never save) carries over. No key on a developer laptop that also runs the front end.
- **Storage, as accepted on 2026-12-02 (Phase D).** The key is kept in a file encrypted with age, readable only by the collector's own unprivileged user. The collector decrypts it into memory at start; the decrypted key is never written to disk, a log or an error. **What age protects against:** the key file in a disk image, a snapshot, a backup or a stray copy, and a reader who has the file but not the age identity. **What it does not protect against:** anyone who runs as the collector user (or as root, or as another service with elevated rights on the same machine), because the age identity has to be readable by the collector to start unattended. So the real controls are the separate user, no inbound port, a key with an explicit action list that cannot write, rotation and the detection above; age is one layer on top. The age identity is kept apart from the encrypted file (a different path, mode 0400, never in a backup that holds the key file). The disk is also encrypted at rest (deployment answer 10), which age does not replace.
- **Rotation.** Rotate on a schedule (for example every 90 days), on any staff change, and immediately on suspicion. The collector must support a key swap without losing links (links do not depend on the key). Keep the old key valid only for the minutes the swap needs.
- **Network controls.** The collector reaches only the console host and the store. The console, if it can, allows the collector's address only. Certificate pinning (already supported) stays on.
- **Detection.** The console's own access log (if it has one) is watched for the key being used from any address other than the collector's.
- **Blast radius split.** A front-end compromise: datasets of linked players (C), link table (B), sessions (D), not the key (A). A collector compromise: key (A) and everything. The collector is therefore the highest-value, lowest-exposure component: no inbound ports, no web code, no third-party libraries beyond the console client.

## 8a. The collector and the spool (issue 58, decided 2026-12-02)

For the operator's own server only, a separate process (`tools/hosted_collector.py`, section 8 of the deployment page) builds a player's dataset after that player signs in and has none. It is the "collector" of section 8, now real, with these facts:

- **How it is asked.** The portal appends `{"v":1,"t":<time>,"s":"<17 digits>"}` to a spool file, once per Steam id per 30 minutes, 60 per 10 minutes in all, 64 KiB at most, only for a signed-in player with no row of any kind. The portal never reads the spool, imports no console code, holds no key and has no setting for one; a source test pins all three.
- **What a compromised portal can do through the spool.** Append request lines (bounded), put something that is not a plain file in its place (a link, a pipe or a folder: refused without waiting on it, and cleared), and, as before, read and delete what the portal user may. It cannot name a path, a method, a console route or a character: the collector accepts a line only if it is exactly the shape above, uses only the 17 digits, and makes every file name itself. It can make the collector spend its read budget on Steam ids that do not exist on the server (a Steam id that is not on the server is remembered for 15 minutes; 400 reads and 3 builds per pass) and it can get a dataset built for a Steam id that **is** on the server and has no tombstone, but only a person who really signed in could be shown that dataset (the portal checks the sign-in, not the spool); a built dataset of someone who never signs in is data at rest like any other (I3). It cannot make the collector rebuild a deleted player (tombstone, checked twice), reuse a revoked file name, or overwrite a link table it cannot read.
- **What the collector holds.** The operator's existing console key, in memory only, from an age-encrypted file and an identity that never leave the host; the key is passed to no process, written to no file and reaches no log or error text. Its scopes are **not** checked at start (the console offers no route that lists them; `--check-key` checks the Read side on request), so a leak of the collector's memory or its identity plus the encrypted file is the full A5 case (R3). The unit file narrows what else the process can do (own user, no capabilities, read-only system, a network allow-list of this machine and the console).
- **"GET only" is a control on the client, not on the console.** One console route the collector must read (`/api/sietches/dimensions`) makes the console run a command to produce a GET answer; its only argument is checked to be a plain map name. A key that can write is still unacceptable: the key is to be made with only the Read scopes of the action list (deployment page 8.4a, `--check-key`), and the client refuses every route outside that list, so a key with more rights than listed is never used for more.
- **The collector's own user and the portal's user share folders** (the datasets, the link table, the spool), so each can replace the other's files there. This is accepted: both are the operator's code on the operator's host (N6, A4); what a replaced dataset or row could expose is limited to the allow-listed datasets and the link table (B and C), never the key (A) nor the identity. The portal's state file is group-readable (it holds the pepper and the tombstone hashes, which a Steam id can be guessed against) and **never** written by the collector. The collector opens the files the portal's user can replace (state file, link table, spool) only after checking they are plain files of a sane size, so a pipe, a link or a huge file cannot stall or fill it; a temporary file left by a killed process is only group-readable once complete and is swept at start.
- **Finding a player.** The console offers no GET route from a Steam id to a character, so the collector lists players and reads profiles one by one, keeping only keyed hashes of platform ids in memory, and writes nothing about players who never asked. Every character the console shows for that Steam id is built (up to the dataset limit), each under the actor id its own profile named; one whose name now points at another actor is skipped, never guessed (section 7 holds). The player list is read again at most every 5 minutes and each profile at most once a day.
- **What it refuses:** see the deployment page, 8.3. In short: malformed or old or too many requests, tombstoned and revoked players, anyone already linked, anyone not on the server, an unreadable state file or link table, any non-GET method, a missing `age`, a loose identity, a key that does not decrypt.
- **Not yet true, and the operator must check:** that the console's player list returns every player (deployment page 8.2 and step 12). The old 10-player pilot cap does not apply to this path (the portal never had a count of its own; the collector's `--max-players` is 500).

## 9. Authorization and data minimization

**One rule:** a session may read only the datasets whose owner is the session's player. The check is in the store read path, not in the page.

- **Dataset selection** is by `(session.player, server)` looked up on the server. Object names in the store are random and unguessable, are never returned to the browser, and are never derived from a Steam id, actor id or character name.
- **No cross-player aggregate that identifies another player.** The private portal's All-characters views (Currency, Guilds) sum across everything the operator has. A hosted version shows a player only their own characters. The exchange view stays an **exchange-wide** view by item and party kind (it already lists by item, not seller) and must never show a seller, a buyer or a listing owner.
- **Guild lists limited to member names.** Today `ALLOW` keeps each member's name, role, level and status and an online-members list. The hosted allow-list keeps **names only** (or fewer: a count, and the viewer's own role). Other players' roles, levels, online status, last seen and positions are not kept in a hosted dataset at all. Even names are another player's data (A2); whether to show them is a decision (Q5), with "count only" the conservative default.
- **Positions.** The viewer's own bases and vehicles carry x and y (no height, already dropped). Positions of anyone else are never kept. Positions are the most dangerous field if a dataset leaks (a raid map); keep them but treat them as the top of asset C.
- **Landsraad and server data** are the same for every player (world board, state, message of the day) and carry no player identity. The viewer's own contribution is theirs only.
- **A separate hosted allow-list, tested like the private one.** The leak test is extended so a feed full of marker values for **two** players produces two datasets, and a marker from player two never appears in player one's dataset, in any field, in any list, in any error text. This test is the gate for every future change to the allow-list.
- **Collector reads only linked players, and refuses ambiguity.** No bulk read of the server. A name shared by two players is skipped and reported to the operator, never guessed.

**Portal pictures (issue 63).** The portal serves a few fixed PNG files from `portal/img/<set>/<name>.png`. The hosted portal serves them by the same exact-name rule as its scripts and styles (`STATIC`: lower-case letters in the set, letters and digits in the name, `.png` only), only to a signed-in session, with `nosniff` and the strict page policy (`img-src 'self'` already). The names are chosen by a closed table in the page script; a value from the feed is only a lookup key and never becomes part of an address, so there is no path traversal, no request to another host and no per-player picture. The files are the same for everyone and carry no player data. Which vehicle picture a card shows depends on its `type` (a field already in the allow-list); a type outside the table shows a letter, so an odd or hostile type string can neither select another file nor cause a request. The Landsraad board does the same with a house's name and the active decree's id (both already in the allow-list's Landsraad section; world data, the same for every player): a lookup key into a closed table, never part of an address. The tests cover a signed-out request (404), the exact names (200, `image/png`), and traversal, a trailing `.bak`, upper case and odd names (404).

## 10. Sessions, CSRF, XSS, transport

**Sessions**

- Opaque random session ids of at least 256 bits, stored server-side with the player reference, created at login, rotated on login, deleted on sign-out. No data in the cookie.
- Cookie: `Secure`, `HttpOnly`, `SameSite=Lax` while the Steam callback needs a cross-site navigation (use a `__Host-` prefixed name, no `Domain`), `Path=/`. The session cookie set **after** login can be `Strict`.
- Lifetime: idle expiry (for example 12 hours) and absolute expiry (for example 7 days). A "sign out everywhere" deletes all of a player's sessions. Unlink and delete-my-data end them too.
- No session ids in URLs, logs or referrers (`Referrer-Policy: no-referrer`).
- **Keeping sessions across a restart (`--keep-sessions`, issue 66).** The server keeps only the SHA-256 of each session id (memory and file alike), so neither a memory dump nor the file holds a value that can be put in a cookie; the form token is derived from the server key and the id, not stored. The player reference in the file is a keyed hash (the key is in its own owner-only file), never a Steam id. Both files are mode 0600 and live in the portal's own state folder; the collector's group cannot read them. **Threat:** someone who reads the sessions file learns session hashes, player references and times, but no cookie: a SHA-256 of a 256-bit random id cannot be turned back. Someone who reads **both** files and can also guess a Steam id can compute that player's reference; that tells them nothing a session needs. A stolen file therefore does not let anyone use a session; the residual risk is the same as before (a stolen live cookie, R1), unchanged in lifetime. A restart no longer ends sessions, so **an incident response must also remove the sessions file** (delete it and restart: everyone signs in again). Unlink and delete-my-data remove the player's sessions from the file at once. Fail closed: a damaged, foreign-key or malformed file restores nothing; an unusable key file turns the feature off for that run.
- **Cookies are read by hand, strictly (pilot).** A general cookie library reads quoted values and splits on whitespace, which lets a sibling subdomain smuggle in or hide a `__Host-` cookie. The pilot splits the header on `;`, matches the names exactly and case-sensitively, takes a cookie only if its name occurs once, and accepts the value only if it has exactly the shape the server issued (no quoting). Anything else is the same as no cookie.

**CSRF**

- The data endpoints are GET and read-only, and carry no state change, so CSRF cannot alter anything through them. They are also never answered cross-origin (no permissive CORS; `Cross-Origin-Resource-Policy: same-origin`).
- The few state-changing actions (start link, unlink, delete my data, sign out everywhere) are POST only, require a per-session CSRF token, check `Origin` and `Sec-Fetch-Site`, and rely on `SameSite` as a second layer. Nothing state-changing ever happens on GET.

**XSS and content from other players**

- The page's policy already forbids inline script and style, forbids eval, restricts connections to the same origin, and the page builds everything as text nodes. Keep `portal/tests/hygiene.test.mjs` as a release gate and add the hosted-specific headers: `frame-ancestors 'none'`, `base-uri 'none'`, `form-action 'self'`.
- The data that reaches the page includes strings typed by **other players** in the game (names, guild names, the message of the day). They are untrusted input in the page's own sense; the allow-list in `dom.js` and `svg.js` is what keeps them as text. Any future page change that uses an HTML string, a dynamic style or a user-supplied URL is a security change and needs its own review.
- No third-party scripts, fonts, analytics or tags on the hosted page. Not even "just for errors".

**Transport and headers**

- TLS 1.2 or later only, HSTS, no mixed content, no HTTP fallback. `Cache-Control: no-store` on every authenticated response (as `serve_page.py` already does), `X-Content-Type-Options: nosniff`.
- A response never varies by anything but the session; no shared cache may hold one player's response for another (no CDN caching of authenticated paths).

## 11. Rate limits and abuse

| Abuse | How it happens | Mitigation |
|---|---|---|
| Enumeration of Steam ids | Try ids against sign-in, link or "does this id exist" paths. Steam ids are public and sequential-looking. | No endpoint takes a Steam id as input at all (the id only ever comes from a verified Steam assertion). Uniform responses and timing for "not linked" and "linked". Rate limit the login start and callback by address and globally. |
| Enumeration of character names or actors | Probe for who plays what. | No search, no lookup by name or id, no autocomplete, no per-name error text. The link challenge (section 7) is per signed-in player and rate limited. |
| Scraping a player's data after takeover | A stolen session pages through its data. | The dataset is small and fixed; there is nothing to page. Short sessions, sign-out everywhere, anomaly flag on a session whose address or client changes sharply. |
| Hammering the collector through the front end | Many users cause many console reads. | The front end never triggers a console read. Refresh is on a schedule the collector owns; "refresh now" (if ever added) is limited per player (for example once per 10 minutes) and queued. |
| Console rate limit exhaustion | N linked players multiply console calls. | Budget the collector: reads per player per cycle are fixed and counted; honor `429` with back-off (already in the client); cap linked players per server (Q6). |
| Link squatting | Someone claims another player's actor. | The challenge needs control of the character; a second claim on a linked actor is refused and flagged (section 7). |
| Denial of service | Flood the front end. | Standard front-door limits; the collector is not reachable from the internet, so a flood cannot stop the data refresh. Datasets keep their last good snapshot, labelled with its age. |
| Slow or idle connections | A client sends a byte every few seconds, or opens many idle connections, so threads stay busy for hours. | The pilot (stdlib server) has a hard 30 second deadline for each connection from accept to the end of the answer, and serves at most 256 connections at once (of those, at most 192 may be sending a static file at one moment, section 11a): the next is closed at once and logged as one fixed-shape line without an address. Per-read timeouts alone would not do this. |
| Filling the sign-in state table | One client starts sign-ins and never finishes them until the global table is full for everybody. | The pilot allows one client (IPv4 address; IPv6 by its /64, IPv4-mapped IPv6 as its IPv4 address) at most 20 unfinished sign-ins, besides the global cap. |
| Social engineering of the operator | "Please unlink / relink me." | Operator actions need the player to sign in with Steam first, or a recorded manual process; no relink by chat message alone. |

## 11a. The vendored page's static files (issue 131)

The new portal page is the editor's own page code (`portal/vendor/`, copied at one pinned commit, never edited here), served read-only. This section is the threat note for the layer that serves it (`tools/hosted_static.py`, called from `tools/hosted_pilot.py`). The serving code lives in the pilot server because that is the only process that answers players: it already holds the session check, the limiter, the connection cap and the headers, and a second server would have to repeat all four.

- **A wider public-file surface, made small again by a fixed list.** The page needs about 2,240 files (scripts, styles, the typeface, pictures) where the classic pages needed a few dozen. The answer is not a pattern: the table is built from `portal/vendor/MANIFEST.json`, each file read into memory and checked against the manifest's size and SHA-256, and a request is one exact-string lookup on the path as it was sent (nothing is decoded, normalised or joined to a folder). A path that is not in the table is the same 404 as any other. The editor's own `index.html` and `locked.html`, the design module's notes and licences, and everything under `notices/` are not in it. If any file differs from the manifest, a path would shadow one of the portal's routes (`/`, `/login`, `/auth/callback`, `/logout`, `/logout-all`, `/unlink`, `/assets/`, `/portal/`, `/classic/`, `/api/`), a manifest row is malformed, or a file is a link out of the folder, **no table is built**: at start a switch that is on stops the start with a plain message, and later it leaves the files off and writes one fixed log line. Nothing under `/api/` is ever routed.
- **Static files carry no player data, and still need a session.** Every file is the editor's own public code or art. A visitor with no session gets the same 404 for a name in the table and one that is not, and a conditional request (`If-None-Match`) from a visitor is a 404 too, never a 304, so the answer does not say which names exist. This is **surface reduction, not secrecy**: the files are public in the editor's repository, and the reasons for the session check are the picture terms in the notices (the art is offered for a signed-in player's own page) and not running an open file server.
- **The shell page and its five scripts (issue 138).** The portal's own page is not a vendored file: it is `portal/shell/index.html`, answered at **`/new/`**, with its five scripts (`readonly.js`, `standin.js`, `adapter.js`, `source.js`, `livemap-stub.js`) at **`/shell/<name>`**. They are in a second, fixed part of the same table, pinned like the vendored files by `portal/shell/MANIFEST.json` (size and SHA-256 of exactly these six files; `.gitattributes` turns line-ending conversion off for the folder so the bytes on the server are the committed bytes). The table is built only from that manifest: a manifest that does not name exactly the six, a file that differs, is missing or is a link out of the folder, or a vendored file that would take an address under `/shell/`, **builds no table at all** (the vendored files go off too, one switch, all or nothing; at start a switch that is on stops the start). A request is the same exact-string lookup: `/shell`, `/shell/`, any other name, another case, an encoded name, a trailing slash, `/new`, `/new/x` and every name in the folder that is not one of the six (the manifest, for one) are the 404 of any unknown path, so there is **no directory listing and nothing is joined to a folder**. The page and scripts are `private, no-cache` with the file's SHA-256 as a strong ETag, `Vary: Cookie`, `nosniff` and the static policy (next bullets), a 304 included. They go through the same function as the vendored files, so they have the same session check (a visitor gets the 404 for the page and for a script, and never a 304), the same `static` and `static_all` buckets (they charge neither `read` nor `all`) and the same cap on files being sent at one moment. `/shell/` and `/new/` shadow no route (they are not in the reserved list and no vendored address may start with `/shell/`). The shell reads exactly two data requests, `/portal/data/profile.json` and the first dataset it names, with the session cookie; the data route is the one the classic pages use, unchanged: `no-store`, chosen by the session alone, a position past the end is a 404. The page and the scripts are code, not data: nothing in them is per player, and what is drawn comes only from the reader's own dataset. Editing a shell file means regenerating the manifest (`python3 tools/hosted_static.py write-shell-manifest`) in the same change; a test fails if the two disagree, and a server that is given a stale pair serves nothing rather than the file.
- **Caching never reaches the edge.** Scripts, styles, HTML and JSON are `Cache-Control: private, no-cache` with a strong ETag (the file's SHA-256): a repeat costs a 304. A picture whose name is the first 12 hex digits of its own SHA-256 (the server checks that, it does not trust the name) is `private, max-age=31536000, immutable`, because new content gets a new name. Everything else (fonts, SVG, map pictures, ordinary names) is `private, no-cache`. Never `public`, so the tunnel's edge does not store a file for a visitor without a session; `Vary: Cookie` is sent as well. Data answers and every error stay `no-store`.
- **Every static answer keeps** `X-Content-Type-Options: nosniff` and `Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`, a 304 included (an SVG opened directly is a document). The policy forbids inline script and any connection but this server.
- **The residual risk of a megabyte of script on the origin.** The vendored scripts run on the portal's own origin. A script that went wrong could `fetch('/')`, read the signed-in home page's form token and POST `/unlink`, which deletes the player's data for good (it also needs the `confirm` field). The session cookie is `HttpOnly`, so it cannot be read. What holds it: the scripts are byte-for-byte the pinned editor commit (the drift check in CI and the table's own check at start), the policy has no inline script and no third-party host, and the page runs with the editor's read-only mode, which refuses every write. What does not: a re-pin that brings a bad change in. A test that reads every vendored script for a request to anything but this server's GET routes belongs to the test layer (issue 134); until it exists, a re-pin needs a human read of the diff of the scripts.
- **Connections.** The pilot answers HTTP/1.0 (one connection per request, no keep-alive), as before. A page boot is about 35 to 50 requests and the tunnel may open that many connections at once, so the cap went from 64 to **256**, of which at most **192** may be sending a static file at one moment; a static request past that gets a 503 with `Retry-After: 1` while the data route keeps at least 64 places. The 30 second deadline per connection is unchanged. Idle keep-alive connections would hold a thread each for no gain here, so keep-alive was not added; the load test below is what decides, and it can be re-run when the numbers change.
- **Rate buckets.** Static requests use two buckets of their own: `static` per client (burst 400, 40 a second) and `static_all` for everybody (burst 1,200, 200 a second). A static request charges neither `read` nor `all`, so no amount of static traffic can empty what the data route needs; and the limiter still sits in front of everything (a visitor's static request is counted before the 404). A flood of static requests from many addresses can empty `static_all` and make static answers 429 for everybody, and cannot do more than that: the data, sign-in and sign-out routes are untouched. A static request also does not read the link table or run the sweep (the 60 second timer does that).
- **The load test** (`tests/test_hosted_static.py`, class `Load`; it runs with the rest of the Python tests, on the build machine, never on a player-facing host) has this **pass line**, every part of which must hold: (1) one signed-in page with 100 requests in flight at once, each on its own connection: all 200, no connection refused, no 429, no 503; (2) a whole session (boot, 70 Inventory pictures, the whole Crafting list of about 715 pictures, 5 Houses, both map pictures; about 830 requests) at no more than 50 a second, 6 at a time: all 200, none refused, the data route's `read` and `all` buckets charged for the data requests only, and at twice that pace the static bucket does answer 429 while the data route still answers; (3) 48 clients hammering static files for 3 seconds (enough to empty `static_all`) while a player asks for data 5 times a second: every data answer 200 and `no-store`, the slowest under 2 seconds, none refused, `all` as full as the data requests alone leave it. Not measured: the TLS hop (a handshake per request, the cost of the certificate chosen in the deployment notes) and the real tunnel connector.
- **The switch.** The vendored files and the shell page and its scripts are served only while the file `hosted-new-portal` (beside the revoked-list file; `--switch-file` names another) holds the word `on`. A missing file, any other content or a table that cannot be built is off (fail closed); the file is read again whenever its time or size changes, one `stat` per request, so a flip takes effect at once without a restart and without signing anyone out. The switch gates the whole new route family; the classic pages are not behind it.
- **The classic pages** stay at `/classic/` (the page, its scripts and styles, and its data at `/classic/data/...`), with the same session rule, the same data routes, `no-store`, and the same dataset-by-position scheme as `/portal/` (they are the same code). They are reachable with the switch off or on, so the old page is the way back.

## 12. Logging, privacy and retention

**Logging (no personal data)**

- Never log: Steam ids, actor ids, character, guild or base names, positions, dataset contents, session ids, the console key, `Authorization` headers, request bodies, full URLs with query strings from the callback.
- Log: event type, a short random request id, status, duration, an opaque player reference that **cannot be reversed without the store** (a random id, not an HMAC of the Steam id), and coarse error classes. Rate limiting uses a short-lived keyed hash of the network address that rotates (for example daily) and is not written to durable logs.
- Log retention is short (for example 14 days) and is stated.
- Errors shown to users never include names, ids or upstream text from the console.

**Data held, and for how long**

| Data | Held | Retention |
|---|---|---|
| Steam id | As a keyed hash (HMAC with a secret stored apart from the database) in the link table. Lookup at login hashes the verified id. A database leak alone does not reveal Steam ids or which one owns which actor. | Until unlink or deletion. |
| Link (server, actor id, when/how) | Encrypted at rest. | Until unlink or deletion. |
| Dataset | Latest snapshot only, one per (player, server), encrypted at rest. No history in the first release. | Overwritten each refresh; deleted on unlink or deletion. |
| Tombstone (pilot) | A salted hash of the Steam id of a player who deleted their data, in the pilot's state file with the revoked file names and a random pepper. It exists so that a new dataset name built later for the same person is not served; it is not a copy of the data, but it is a stable pseudonymous marker of the player (a Steam id has only about ten billion possible values and the pepper is in the same file), so the state file is personal data. | Until the operator removes it by hand. |
| Session | Server-side. | Until expiry, sign-out or deletion. |
| Logs | As above. | A short, stated window. |
| Backups | Encrypted; contain links and datasets. | Expire within a stated window (for example 30 days), after which a deleted player is gone from backups too. |

**Privacy**

- Linking is **opt-in**: the collector reads only players who completed the link. A player who never signs in is never read by the hosted service (they remain readable by anyone with the console key, which is outside this service).
- A plain statement shown before linking: what is read, what is shown, who can see it (the player, and the host operator), how long it is kept, how to remove it. Consent is recorded as the act of linking and can be withdrawn at any time by unlinking.
- **Deletion on request:** one action in the page ("unlink and delete my data") does it at once; a request through the operator is honored within a stated time (for example 30 days including backups). Deleting never needs the player to explain.
- **Access on request:** the player can see their own dataset (that is the page) and the fact of the link and its date.
- A Steam id is personal data and a character's base position is sensitive game data. Treat the host as a controller or processor under whatever privacy law applies to the operator and the players (Q8); this document does not give legal advice.
- No data is sold, shared or used for anything but the player's own view. No analytics beyond the operational counters above.

## 13. STRIDE

| ID | Threat | Component | Mitigation or accepted risk |
|---|---|---|---|
| S1 | Spoofing: forged Steam sign-in | Web front end, Steam | Server-side verification with Steam; exact claimed-id format; one-time state; nonce store; fixed return address (section 6). |
| S2 | Spoofing: session theft | Browser, session | `HttpOnly`, `Secure`, rotation, short lifetimes, sign-out everywhere; no tokens in URLs; CSP. Residual: a stolen live session reads that player's data until expiry (accepted R1). |
| S3 | Spoofing: claiming another player's character | Link step | Challenge needs control of the character; an actor belongs to one Steam id (a Steam id may have several actors); second claim refused and flagged (section 7). |
| S4 | Spoofing: a namesake is read | Collector | Name alone never links; ambiguity skips and reports. |
| T1 | Tampering: widened allow-list or altered page ships a leak | Repository, deploy | Reviews; the two-player leak test as a gate; hygiene test; deploys from CI only; signed or hashed artefacts. |
| T2 | Tampering: writing to the game or console | Collector | GET-only client, key without write scopes, no write code path; checked before use. |
| T3 | Tampering: a player alters their dataset or link | Front end | No write endpoint for datasets; link changes only through the verified flow; POST with CSRF token. |
| T4 | Tampering: console answer crafted by a malicious player (names, text) | Collector, page | Text cut and typed by `ALLOW`; the page renders text only (section 10). |
| R1 | Repudiation: who unlinked or relinked | Link table | Link and unlink events recorded with time, how, and an opaque reference, no personal data. |
| I1 | Information disclosure: cross-player read (IDOR) | Store, front end | Dataset chosen only from session; no id in any request; random object names; the two-player test. |
| I2 | Information disclosure: key leak | Collector | Section 8; separation; rotation; detection. Residual: a leak exposes every player in the key's scopes (accepted R3, Q2). |
| I3 | Information disclosure: database or backup leak | Store | Encrypted at rest with keys held apart; Steam ids hashed; short backup retention; limited fields. |
| I4 | Information disclosure: logs | Logging | Section 12 rules; short retention; no identifiers. |
| I5 | Information disclosure: caches, referrers, error pages | Front end | `no-store`, `no-referrer`, no CDN on authenticated paths, generic errors. |
| I6 | Information disclosure: another player's text in your page | Datasets | Guild lists reduced to names or counts (Q5); no roles, levels, status, positions of others. |
| I7 | Information disclosure: enumeration oracle | Sign-in, link | Uniform answers and timing; no lookups by id or name; rate limits (section 11). |
| D1 | Denial of service on the front end | Front end | Front-door limits; collector unreachable from outside; last good snapshot kept and labelled. |
| D3 | Denial of service: slow clients or idle connections hold the server's threads | Pilot server | A 30 second deadline per connection and a cap of 256 concurrent connections, 192 of them for static files (sections 11 and 11a). Residual: a flood from many addresses is still the front door's job. |
| T5 | Tampering: a deleted player is served again (a new dataset name for the same person; a state file that is empty, of the wrong shape or restored) | Pilot state file, link table | A tombstone of the player in the state file refuses every row of that Steam id, also rows added later; the state file is read strictly and any wrong shape serves nobody; a link row that cannot be understood freezes its dataset instead of vanishing; `--init-state` is refused once there is a table, a dataset or a state file. The operator lifts a tombstone only by hand. |
| D2 | Denial of service on the console through the collector | Collector | Fixed read budget, back-off on `429`, cap on linked players (Q6). With the spool (issue 58): a pause between reads, 400 reads and 3 builds per pass, a Steam id not on the server is not tried again for 15 minutes, a bounded queue, dropped requests remembered for a while (section 8a). |
| D4 | Denial of service: a flood of spool lines | Portal, spool, collector | One line per Steam id per 30 minutes, 60 lines per 10 minutes, 64 KiB at most (extra signs-in simply see the plain page); the collector reads at most 256 KiB, keeps 200 requests, drops anything malformed or older than a day. |
| T6 | Tampering: a crafted spool line steers the collector (path, route, method, second player) | Spool, collector | Exact line shape, 17 ASCII digits, no value is ever used as a path or a route; GET-only console client with a fixed path check; file names made by the collector (section 8a). |
| E4 | Elevation: portal compromise reaches the key through the collector | Portal, collector | The portal can only append bounded lines; the key and identity are readable by the collector's user alone; the unit allows no inbound connection and no capability (section 8a). Residual: both are on one host (accepted, N6, A4). |
| E1 | Elevation: front-end compromise reaches the key | Architecture | The front end never has the key and cannot reach the console. |
| E2 | Elevation: an operator or provider reads everything | Store, host | Accepted (R4): the host operator is trusted (N6, A4). Encryption at rest and separation of duties limit casual access, not a determined operator. |
| E3 | Elevation: XSS to act as the player | Page | Strict CSP, text-only rendering, no third-party script; state-changing actions need a CSRF token and `Origin` checks. |

**Accepted residual risks (to be signed off by the operator):** R1 a live stolen session; R2 shared or stolen Steam accounts; R3 the key's blast radius; R4 the host operator can read stored data.

## 14. Reuse versus new work

Reused as is: `ALLOW` and `scrub` (as the cutting mechanism, with a separate stricter hosted allow-list), the dataset shape, the page, the strict CSP, the hygiene and leak tests, the console client's habits (GET only, key never printed, no redirects, pinning, 429 back-off).

New and required before any real player is linked: a web application with Steam verification, sessions and CSRF; a store with per-player objects, encryption and a link table; a collector that reads linked players only; a hosted allow-list with the two-player leak test; the link method of section 7; rate limits; the logging rule; unlink and delete; backups with expiry; a deployment with separate collector and front end; a privacy statement.

Not reused: the private portal's local server, its `profile.json` that lists all datasets, and its All-characters views.

## 15. Open questions the operator must decide

1. **Q1. How is a Steam id tied to a character?** Answered as a fact on 2026-12-01 by a test on a real console, for one character: the plain GET route `/api/players/<actor id>` returns a platform id and platform name (section 7), so option 1 is viable and needs no new route from the console's maintainers. The operator confirmed on 2026-12-01 that the console's own Identity dialog shows the same value for their own character (one character only). The operator decided manual linking earlier and said that an account id from the console would come back as a new decision; that decision (generate the table from the console, read-only, on the operator's machine, and review it) is the operator's. In-game challenge (option 2) stays unneeded.
2. **Q2. Is a second place holding the console key acceptable?** The alternative is to keep the key only where it is today and push finished datasets to the hosted store by the operator's own machine (section 16, phase B).
3. **Q3. Who runs the host, on what, and who can access it?** One person or several? Where do backups go?
4. **Q4. Which servers?** Only the operator's own servers, or any community server whose operator runs the console and agrees? A different operator is a different trust relationship (their console, their key, their players).
5. **Q5. Do players see other guild members' names, only a count, or nothing?** The conservative default is a count and the viewer's own role.
6. **Q6. How many linked players per server at the start, and what refresh interval?** This sets the console read budget.
7. **Q7. What does an operator do about a disputed link or a takeover?** The process, and who is allowed to decide.
8. **Q8. Which privacy law and notice apply, and who is the responsible party?** Needs the operator (and possibly counsel); this document gives no legal advice.
9. **Q9. Is there any data that must not be hosted at all?** For example whether base positions are shown to the owner on a hosted page. The design assumes yes, with positions as the top-sensitivity field.
10. **Q10. Does the game's operator or publisher have terms about third-party sites reading player data from a console?** Not checked in this repository; must be checked before a public service.

## 16. Recommended phases

Each phase ends with a decision and a review. A phase starts only when the one before it has been used and nothing in it was found wrong.

- **Phase A: decisions (no code).** Answer Q1 to Q10. In particular find out whether the console exposes an account id (Q1), and pick the link method. Output: a one-page decision record next to this document.
- **Phase B: the smallest safe first step (built: `tools/build_hosted.py`, see `tests/test_build_hosted.py`; it also drops bases the viewer does not own).** *Not hosted.* Add a hosted-style per-player output to the private tool: given a list of players the operator names by hand, build one dataset each with the stricter hosted allow-list, and prove with the two-player leak test that nothing crosses. No network service, no Steam, no key anywhere new. This delivers the isolation property (G2) and the data minimization (section 9) with zero new attack surface, and it can be reviewed in isolation.
- **Phase C: a single-operator pilot (built as code and tests only, local only: `tools/hosted_pilot.py`, `tests/test_hosted_pilot.py`, checklist in `HOSTED-PORTAL-DEPLOYMENT.md`; nothing is deployed).** One host, the operator plus a few trusted players, manual linking (option 3), the collector run by the operator on the machine that already holds the key and pushing finished datasets to the store (so the front end still never has the key and the key is in no new place). Steam sign-in verified server-side, sessions, CSRF, logging rule, deletion. Needs: threat-model review of the real code, penetration test of the front end, restore and deletion drills.
- **Phase D: a collector on its own.** Only if the pilot shows it is needed: the collector reads linked players itself with a key it holds, with rotation and detection in place, after the operator has accepted R3 in writing.
- **Phase E: self-service linking.** The challenge method (option 2) or an account id (option 1), with abuse controls tested. Only after D is stable.
- **Phase F: other servers' operators.** A separate decision and a separate threat model (Q4).

**What would have to be true before Phase C starts:** Q1 answered with a link method that does not rely on a name; the two-player leak test exists and passes; the hosted allow-list is written and reviewed; deletion and backup expiry are demonstrated; the operator has signed off R1 to R4 and the privacy statement; the key's scopes are confirmed read-only; a review of the actual code by someone other than its author has taken place.

## 17. Self review: what I am least sure of

Written the way the project's eight-hat audit would put it, each hat naming its weakest spot in this document.

1. **Security.** The link step (section 7) is the weakest part and is only an option list. The in-game challenge depends on a console field the player can set and the console reports; I have not seen that such a field exists. If it does not, the realistic first release is manual linking, which is safe but does not scale.
2. **Steam protocol detail.** The section 6 description of Steam's OpenID sign-in is written from the protocol's general shape, not from a fresh reading of Steam's current documentation or a test. Details such as nonce handling and exactly what Steam's verification call checks must be confirmed against the live documentation before building. Treat the table as the list of things to verify, not as verified facts.
3. **Console facts.** I know only what this repository's code and tests show about the console (player search, permission candidates, actor ids, scopes by category). Whether the key can be restricted per player, whether routes reveal account ids, and whether the console logs key use are unknown and are open questions, not findings.
4. **Privacy and legal.** Retention windows and the "controller or processor" framing are placeholders for the operator to set, not advice. Consent by the act of linking may not be enough in every jurisdiction.
5. **Architecture.** I split collector and front end to keep the key out of the front end. That costs a store between them and a second thing to operate. For a handful of players, Phase B plus manual push may be all that is worth running, and the document may over-design for a small community.
6. **Operations.** Backup expiry, key rotation and the deletion drill are listed but not specified. Small hosts often skip exactly these. The phase plan makes them entry conditions for Phase C for that reason.
7. **Abuse.** Enumeration and takeover are covered by design rules, but I have not modelled a determined attacker who owns many Steam accounts and tries to claim actors by guessing challenge success. The challenge's length and single use are stated, not sized.
8. **Completeness.** Supply-chain risk (dependencies of a future web application), secrets in CI and the hosting provider's own controls get one line each or none. A future version of this document should add them when a stack is chosen, because they depend on the stack.
