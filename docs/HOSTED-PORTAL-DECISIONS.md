# Hosted Player Portal: decision record (Phase A)

Records the operator's answers to open questions in [`HOSTED-PORTAL-THREAT-MODEL.md`](HOSTED-PORTAL-THREAT-MODEL.md), section 15. Design only: nothing is built, and these decisions do not start a build.

Decided on 2026-12-01.

| Question | Decision | What follows from it |
|---|---|---|
| Q1. How is a Steam id tied to a character, if the console does not expose an account id? | **The operator links by hand.** | Phase C uses manual linking (option 3 of section 7). No in-game challenge is built first. If the console does turn out to expose an account id, that is a better source and comes back to the operator as a new decision; until then a name alone is never a link. |
| Q2. Is a second place holding the console key acceptable? | **No. The key stays where it is today.** | Phase D (a collector holding its own key) is not planned. The operator's own machine reads the console and pushes finished per-player datasets to the host, so the hosted side never holds the key. Risk R3 stays at its current size and does not grow. |
| Q4. Which servers? | **Only the operator's own.** | Phase F (other servers' operators) is not planned and would need its own decision and threat model. The trust relationships are the operator's console, the operator's key, the operator's players. |
| Q5. What does a player see of other guild members? | **A count and the viewer's own role only.** | The hosted allow-list keeps no other member's name, role, level, status, last seen or position. The guild section shows the guild name, the member count and the viewer's own role. The private portal is unchanged. |

## Still open

Q3 (who runs the host and who can access it), Q6 (linked players per server and refresh interval), Q7 (disputed links and takeovers), Q8 (privacy law and notice), Q9 (whether base positions are shown on a hosted page), Q10 (publisher terms). Q1 also stays open as a fact to check: whether any console route returns an account id for a player.

## Effect on the phase plan

- Phase A can finish once Q3 and Q6 to Q10 are answered.
- Phase B (a non-hosted per-player output with the stricter allow-list and the two-player leak test) is unchanged and needs no further decision. It must implement the Q5 guild rule: count and own role only.
- Phase C is a single-operator pilot with manual linking and the key kept on the operator's machine.
- Phases D and F are dropped from the plan for now. Phase E (self-service linking) waits on Q1's fact check.
