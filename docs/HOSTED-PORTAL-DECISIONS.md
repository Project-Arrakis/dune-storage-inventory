# Hosted Player Portal: decision record (Phase A)

Records the operator's answers to the open questions in [`HOSTED-PORTAL-THREAT-MODEL.md`](HOSTED-PORTAL-THREAT-MODEL.md), section 15. Design only: nothing is built, and these decisions do not start a build.

Decided on 2026-12-01 (Q1, Q2, Q4, Q5 in the first round, the rest in a second round the same day).

| Question | Decision | What follows from it |
|---|---|---|
| Q1. How is a Steam id tied to a character, if the console does not expose an account id? | **The operator links by hand.** | Phase C uses manual linking (option 3 of section 7). No in-game challenge is built first. If the console does turn out to expose an account id, that is a better source and comes back to the operator as a new decision; until then a name alone is never a link. |
| Q2. Is a second place holding the console key acceptable? | **No. The key stays where it is today.** | Phase D (a collector holding its own key) is not planned. The operator's own machine reads the console and pushes finished per-player datasets to the host, so the hosted side never holds the key. Risk R3 stays at its current size and does not grow. |
| Q4. Which servers? | **Only the operator's own.** | Phase F (other servers' operators) is not planned and would need its own decision and threat model. The trust relationships are the operator's console, the operator's key, the operator's players. |
| Q5. What does a player see of other guild members? | **A count and the viewer's own role only.** | The hosted allow-list keeps no other member's name, role, level, status, last seen or position. The guild section shows the guild name, the member count and the viewer's own role. The private portal is unchanged. |
| Q3. Who runs the host, and who can access it and its backups? | **The operator alone.** | One person holds all access. There is no separation of duties to design in the pilot; the host operator is trusted by design (section 13, R4). Backups are the operator's too and still expire on the stated schedule. Any helper added later is a new decision. |
| Q6. Linked players per server and refresh interval? | **Up to 10 players, refreshed every 30 minutes.** | A fixed console read budget of at most 10 players per cycle, counted per cycle; back-off on `429` stays. Raising either number is a new decision. |
| Q7. A disputed link or a suspected takeover? | **Freeze and ask the operator.** | The link is frozen, the data is not shown to anyone until the operator decides, and a second claim on an already linked character is refused and flagged (section 7). Unlink and delete stay available to the player at any time, **except on a frozen link**: a frozen link is shown to nobody and is released only by the operator, and a player on a frozen link cannot delete it themselves (a second claimant must not be able to delete the first one's data). The code does this; the original wording above was narrowed on 2026-12-01 at review. |
| Q8. Privacy rules, notice, responsible party? | **The operator is the responsible party and gives a short plain notice before linking.** | The notice states what is read, what is shown, who can see it (the player and the operator), how long it is kept and how to unlink and delete. The operator confirms for themselves which legal requirements apply where they and the players are; this repository gives no legal advice. |
| Q9. Show a player's own base positions on a hosted page? | **Yes, only the signed-in owner's own.** | Live Map and base positions are offered hosted, never anyone else's, and positions stay the most sensitive field (asset C): no position in logs, errors or any aggregate. |
| Q10. Do the publisher's or host's terms allow a third-party site to read player data from a console? | **Checked by the operator: allowed.** | Recorded on the operator's word; this repository holds no copy of those terms. Phase C no longer waits on this check. If the terms or the answer change, hosting stops until it is re-checked. |

## Still open

All ten questions are decided. One **fact** is **partly answered, not closed**: whether any console route can tie a Steam id to a character (Q1).

- From the repository's fixtures: the console's player profile and search rows carry `account_id` and `fls_id`; whether either maps to a Steam id is unproven (next section).
- From a read of the console's HTTP API reference by an agent (**unverified** until checked against the live reference or a real call; the addon route must not be called to check it): no documented route takes a Steam id or its hash, and no player-portal route is documented. The only documented route returning platform ids is the addon bridge call `players.identity.list` (a POST needing an installed, approved addon with players read), which returns name, actor id, account id, funcom id, platform id and platform name for **every** character. The game database holds the mapping, and the console's own portal is reported to look up by a SHA-256 hash of the Steam id through an internal job, not an API-key route.
- What follows: a hosted key that could call that route would expose every player's Steam id, and it is a POST, so it is never given to a hosted site. The two workable ways are an **operator-side pilot table** (the operator pulls the list locally and builds the Steam id to character table by hand; the key stays on the operator's machine) or a **new read-only route that takes a Steam-id hash**, which only the console's maintainers can add (nothing is posted upstream from this project).

Until then manual linking is the only link method, which is what Q1 decided.

## The Q1 fact check, as far as this repository can answer it

Checked on 2026-12-01 from the repository's own console fixtures (`tests/fake_console.py`, written to the console's real answer shapes with the values replaced), not by calling a console:

- The **player profile** answer and the **player search rows** carry identifier fields besides the actor id: `account_id` (profile) and `fls_id` (profile and search rows). So the console does return per-player identifiers that are not the actor id.
- What they are is **not established here**. `fls_id` is the game service's own player handle (the public-safe scan treats the handle form as a player identifier). Nothing in the repository says that `account_id` or `fls_id` is, contains or maps to a Steam id, and the README says the actor id is not one.
- So option 1 of section 7 of the threat model (link by an id the console returns) is **possible but unproven**. It needs one check on a real console by the operator: whether either field equals or can be turned into the Steam id of a known account (for example the operator's own), compared on the operator's machine without writing either value to any file, issue or log.
- If one does, the link is: Steam sign-in proves the account, the console field names the actor. The collector would then hold those ids while linking; they must stay out of every dataset (the allow-list and the hosted forbidden-key check already refuse `id`-ending keys and Steam-id-shaped text).
- If neither does, manual linking (decided in Q1) stays the only method.

A second check, now answered for vehicles: the vehicles and care packages in a portal feed were assumed to be the viewer's own. A real portal feed (looked at by the operator, not saved here) shows that this cannot be verified for vehicles: its 27 vehicle rows carry no ownership field at all (their keys are condition and fuel figures, the map, the name, the type, modules and a position), while its base list mixes Owned and Shared. So Phase B no longer assumes it. `tools/build_hosted.py` fails closed on vehicles: a vehicle is kept only when its own row says the viewer owns it (`ownership` Owned, `access` owner or `relationship` owner, compared without case, and no owner-like field that says otherwise); every other row is dropped, and when none is left the dataset leaves vehicles out ("not reported") instead of showing none. The problems list says how many rows were dropped, counts only. Vehicles read from a console keep working, because each row the console marks Owner now carries `ownership` Owned. A `console-portal.json` fetched before this change has no such field, so its vehicles are dropped from a hosted build until the next fetch.

Care packages are still **unconfirmed**: the real feed has them disabled with an empty history, so whether a care package row ever carries an owner field is not known. The same fail-closed rule applies if one does: a row with an owner field is kept only when it says the viewer owns it; a row with no owner field is the viewer's own history, as the feed is defined. This stays open until a feed with real care package history is looked at.

## Effect on the phase plan

- Phase A is finished: every question is answered. Only the Q1 fact check remains, and it does not block Phase B or Phase C.
- Phase B (a non-hosted per-player output with the stricter allow-list and the two-player leak test) is unchanged and needs no further decision. It must implement the Q5 guild rule: count and own role only.
- Phase C is a single-operator pilot with manual linking and the key kept on the operator's machine. It exists as code and tests only (`tools/hosted_pilot.py`), listening on this computer; nothing is deployed, and [`HOSTED-PORTAL-DEPLOYMENT.md`](HOSTED-PORTAL-DEPLOYMENT.md) lists the steps and, apart, the choices only the operator can make.
- Phases D and F are dropped from the plan for now. Phase E (self-service linking) waits on Q1's fact check.
