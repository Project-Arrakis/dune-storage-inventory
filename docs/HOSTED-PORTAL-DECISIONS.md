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
| Q7. A disputed link or a suspected takeover? | **Freeze and ask the operator.** | The link is frozen, the data is not shown to anyone until the operator decides, and a second claim on an already linked character is refused and flagged (section 7). Unlink and delete stay available to the player at any time. |
| Q8. Privacy rules, notice, responsible party? | **The operator is the responsible party and gives a short plain notice before linking.** | The notice states what is read, what is shown, who can see it (the player and the operator), how long it is kept and how to unlink and delete. The operator confirms for themselves which legal requirements apply where they and the players are; this repository gives no legal advice. |
| Q9. Show a player's own base positions on a hosted page? | **Yes, only the signed-in owner's own.** | Live Map and base positions are offered hosted, never anyone else's, and positions stay the most sensitive field (asset C): no position in logs, errors or any aggregate. |
| Q10. Do the publisher's or host's terms allow a third-party site to read player data from a console? | **Checked by the operator: allowed.** | Recorded on the operator's word; this repository holds no copy of those terms. Phase C no longer waits on this check. If the terms or the answer change, hosting stops until it is re-checked. |

## Still open

All ten questions are decided. One **fact** is still to be checked: whether any console route returns an account id for a player (Q1). Until then manual linking is the only link method.

## Effect on the phase plan

- Phase A is finished: every question is answered. Only the Q1 fact check remains, and it does not block Phase B or Phase C.
- Phase B (a non-hosted per-player output with the stricter allow-list and the two-player leak test) is unchanged and needs no further decision. It must implement the Q5 guild rule: count and own role only.
- Phase C is a single-operator pilot with manual linking and the key kept on the operator's machine.
- Phases D and F are dropped from the plan for now. Phase E (self-service linking) waits on Q1's fact check.
