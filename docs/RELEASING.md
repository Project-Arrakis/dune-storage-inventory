# Releasing

This repository follows the organization's release requirement, Requirement 34: one release scheme for every repository. This page is the portal's side of it: what the files are, what the maintainer runs, and what the host checks. The words *operator* (decides and approves), *maintainer* (runs the tag and release commands) and *Admin* (the GitHub role) are the requirement's.

## The scheme in short

- Versions are SemVer. A tag is `vX.Y.Z` (final), `vX.Y.Z-beta.N` (feature-complete, deployed to a test target) or `vX.Y.Z-rc.N` (frozen except fixes, every check green, evidence complete). `-alpha.N` exists but is never published. The stage is dotted (`rc.10` sorts above `rc.9`).
- **The `VERSION` file holds the target `X.Y.Z`, never the stage.** The stage lives only in the tag.
- **The final is the same commit as the last accepted `-rc.N`**, tagged again. A fix is a new commit and the next `-rc.N`. Anything that is deployed needs at least one `-rc.N` before its final.
- Tags are annotated, made on a commit that is on `main`, and never moved, renamed or deleted (a documented emergency repair approved by the operator is the one exception). A mistake is answered by a new tag.
- Only a final release is marked Latest. Production runs a final tag only.
- **Tagging is publishing**: pushing the tag runs `.github/workflows/release.yml`, which creates the GitHub release.

## The files

| File | What it does |
|---|---|
| `VERSION` | The target version, one line, `X.Y.Z`. |
| `tools/release_check.py` | The tag check and the pre-tag check, the release notes from `CHANGELOG.md`, the check-run gate, and the lookup of the candidate behind a final. Standard library only; it changes nothing. |
| `.github/workflows/release.yml` | On a `v*` tag (or run by hand with an existing tag): verify, then create or resume the release as a draft, fill the notes, promote assets for a final, publish. |
| `deploy/imperium/imperium-verify-commit.sh` | The host's check that the checkout is exactly the release meant ([HOSTED-PORTAL-DEPLOYMENT.md](HOSTED-PORTAL-DEPLOYMENT.md), 7a). |
| `tests/test_release_check.py`, `tests/test_deploy_templates.py` | The tests of both scripts. |

The tag check fails unless: the tag has the right shape; `VERSION` at the commit equals the tag without `v` and without the stage; `CHANGELOG.md` at the commit has a `## [X.Y.Z] - YYYY-MM-DD` section; the commit is on `origin/main`; the tag is annotated and points at that commit; and, for a final tag, an `-rc.N` tag of the same `X.Y.Z` points at the same commit. The workflow also requires every check run of the commit to have finished and succeeded, and the `test` check to be among them.

## Cutting a release (the maintainer)

Nothing below is run by this repository's automation except the workflow after the tag is pushed. The commands are placeholders: `<FULL_SHA>` is the full 40-digit commit id of the merged release PR.

1. **Release PR** (branch `release/X.Y.Z`, own issue): set `VERSION` to `X.Y.Z`; in `CHANGELOG.md` move the entries under `## [X.Y.Z] - date` (the PR's merge date; the final does not change the file) and keep `## [Unreleased]` above it; link the evidence. The three audit layers of Requirement 20 apply to it as to any change. Merge it.
2. **Pre-tag check**, on the merged commit, before any tag exists:

   ```
   git fetch origin --tags
   python3 -I tools/release_check.py check --tag vX.Y.Z-beta.1 --ref <FULL_SHA> --pre-tag
   python3 -I tools/release_check.py notes --tag vX.Y.Z-beta.1 --ref <FULL_SHA>
   gh api "repos/<OWNER>/<REPO>/commits/<FULL_SHA>/check-runs?per_page=100" --paginate > runs.json
   python3 -I tools/release_check.py checks --json runs.json --require test
   ```

   Each must print `ok` (or the notes). The pre-tag check also fails when the tag name is already taken: a tag is never moved, take the next number. The last command is the same check-run gate the workflow runs after the tag exists; a red or unfinished check there would leave a tag that cannot be released, so it is run here first. Tag creation is the last step: do it only when all of this passes and the candidate is ready to publish.
3. **Tag the candidate** (Admin only, once the tag ruleset is on):

   ```
   git tag -a vX.Y.Z-beta.1 <FULL_SHA> -m "dune-storage-inventory X.Y.Z beta 1"
   git push origin refs/tags/vX.Y.Z-beta.1
   ```

   The workflow creates a draft, writes the notes from the changelog section, and publishes a pre-release that is not Latest. If a step fails (an attach, the notes), fix the cause and run the workflow again from the Actions tab with the tag as input: it resumes the same draft and never moves the tag. A release that is already published is left alone.
4. **Run the candidate on the test target** ([HOSTED-PORTAL-DEPLOYMENT.md](HOSTED-PORTAL-DEPLOYMENT.md), 7a, `--target test`), record the evidence, and the operator's acceptance in the release evidence file. A fix goes in as an ordinary PR that adds its line under the same `## [X.Y.Z]` section, and the next candidate is tagged. A beta that is accepted is **not** promoted: its commit gets `-rc.1` (a second run on the test target, nothing changed), and a final is only ever cut from an `-rc.N`.
5. **Promote**: the final is the same commit as the last accepted `-rc.N`.

   ```
   python3 -I tools/release_check.py check --tag vX.Y.Z --ref <FULL_SHA> --pre-tag
   git tag -a vX.Y.Z <FULL_SHA> -m "dune-storage-inventory X.Y.Z"
   git push origin refs/tags/vX.Y.Z
   ```

   The check refuses a final whose commit is not the commit of an existing annotated `-rc.N` tag of the same version. The portal publishes no files today, so there is nothing to promote; the workflow stops instead of copying if a candidate ever has assets, because the checksum check of the promotion is not written yet. It writes the same notes and publishes the final as Latest.

A production emergency may shorten only the time a candidate spends on the test target. It never skips the `-rc.N`, the same-commit rule or the evidence, and the shortening, its reason and the operator's approval are recorded in the evidence.

## Deploying (the operator)

Production takes a final tag only; a test target also takes a candidate tag or a full commit id of `main`. On the host: `git fetch origin --tags`, `git checkout --detach <tag>`, then `sh deploy/imperium/imperium-verify-commit.sh <tag>` (production) or `... --target test <tag or id>`. The script prints the tag, the full commit id, whether it is on `origin/main` and the stage; it refuses a lightweight tag, a commit that is not on `origin/main`, a bare commit id or a candidate tag on production, and a checkout that is not exactly that commit. The script resolves the tag twice and refuses it if the two answers differ. Rollback is the previous tag, written down at the last deploy; the script does not know it. The first tagged deploy has no previous tag: its rollback target is the bare commit id recorded before it (see the deployment page, step 0 and step 16), a one-time exception that ends with that deploy. State outside git (the state file, the link table, the datasets, environment and key files) is not covered by a tag: back it up first, as section 9 of the deployment page says.

## Not yet in place

Signed tags, build-provenance attestations and an SBOM are on the security roadmap and not required yet; a tag gives traceability, not authenticity. The tag rulesets and "Immutable releases" are repository settings that the operator owns; the maintainer applies them once the first release has worked (the JSON is in the adoption pull request). Until then the rule "never moved or deleted" is kept by hand.
