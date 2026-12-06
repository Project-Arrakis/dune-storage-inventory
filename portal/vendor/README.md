# Vendored editor page code

The hosted portal runs the editor's own page code (Tau, `Project-Arrakis/tabr-tau`), read-only, instead of a hand-built copy of it.
That code is copied here **at one pinned commit and is never edited here**. A change goes to the editor repository first; then the
pin moves.

The pin is `59f351d8a8467a609bba0ddaedbf60cbe12f6e1e`: an editor commit that has the read-only mode (editor issue 1503), the hosted-use
art notice, the read-only Research tab (editor issue 1556) and the guarded Bases cells (editor issue 1558). The mode is off unless `window.TAU_READ_ONLY === true`; **the shell page must set it before the first editor script runs.**

## What is here

| Path | Is | Copied from (at the pin) |
|---|---|---|
| `tau/` | the editor's web page: scripts, styles, `index.html`, and the pictures the editor's hosted-use notice offers | `internal/web/static/` |
| `design/` | the design module: styles, icons, the typeface, licence, notice and provenance (no Go code) | `design/` |
| `notices/` | the editor's licence, its art notice and, once the pin has it, the hosted-notices text; they travel with the copy | `LICENSE`, `docs/art-notice.md`, `internal/notices/HOSTED-NOTICES.txt` |
| `PIN` | the pinned commit, one line | |
| `MANIFEST.json` | every vendored file with size, SHA-256, git blob id and source path; the pin; the design tag, its commit and tree; totals; what was left out and why | |
| `vendor.json` | the rules that say which upstream files are vendored (hand-maintained, not vendored) | |

Everything under `tau/`, `design/` and `notices/` is byte for byte what the editor repository holds at the pin. `.gitattributes` turns
off line-ending conversion for this folder.

## Pictures

A picture is vendored only where the editor's own art notice offers it for the read-only hosted use. The rules offer the item, row, skill and research pictures, the
category glyph, the house symbols, the Command Center art (not `items/`, not `standards/`) and **two map pictures: `arrakeen.png` and
`harko-village.png`**. When the pinned notice has a "Read-only hosted use" section, `check` fails if any vendored picture is not offered
there, and a pin that is not marked as a placeholder must have that section.

Left out on purpose (each with its count in `MANIFEST.json`, `leftOut`): `maps/hagga-basin.png` and `maps/deep-desert.png` (held back by the
editor's notice: copies of console pictures), `maps/sink-basin.png` and `maps/icons/` (no hosted-use entry), `categories/` (not offered
until the rights are confirmed), `lcc/art/items/` and `lcc/art/standards/` (not offered until confirmed), the design module's Go code,
tests and demonstration page, and the editor's Go third-party notices (the page carries no Go code).

## Commands

Check for drift (CI runs this; so do the tests):

```
python tools/vendor_tau.py check
python tools/vendor_tau.py check --base origin/main
```

`check` fails when a vendored file differs from the manifest in size or hash, a file is missing or extra, `PIN` and the manifest name
different commits, a vendored picture is not offered by the copied notice, or (with `--base`) a vendored file changed against that ref
while the pin did not move.

Re-pin (the only way to change a vendored file): make a checkout or worktree of the editor repository that has the new commit and the
design tag its `design/VERSION` names, then

```
python tools/vendor_tau.py vendor --tau <editor checkout> --pin <full 40-character commit>
```

The command reads the files from the editor's git objects at the pin (never from a working tree), refuses a file no rule in `vendor.json`
names, refuses a design folder that differs from its tag, rebuilds `tau/`, `design/` and `notices/` from nothing and rewrites `PIN` and
`MANIFEST.json`. Commit all of it together. Add `--placeholder` only for a pin that lacks the read-only mode (the manifest then says so, and the notice check is relaxed).

The serving step (a later issue) must serve only the paths in `MANIFEST.json`, and not everything under `notices/`.
