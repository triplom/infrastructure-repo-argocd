# Screenshots (spec 007, the real workflow and the review gate)

| Image | Shows | Source | Captured | Redactions |
|---|---|---|---|---|
| `gate-01.png`, `gate-02.png` | Terminal rendering of `../gate.log`, the complete gate test (both phases: the workflow with the setting off, `protect.sh --apply`, the qa and prod promotions, the approval, the merge, the revert and the cleanup) | `scripts/evidence/term_shot.py` from the log | by the test itself | none needed: the log holds repository-relative paths only |
| `gate-prod-pr-blocked-01.png` | The production pull request #61 opened by `github-actions[bot]` while it is blocked: labels `promotion` and `env:prod`, "requested a review from the code owner", "At least 0 approving reviews are required" (the block is the code-owner rule, not a count) | the pull request page, anonymous headless Chromium | between the two phases | account avatars hidden in the page before capture |
| `gate-prod-pr-approved-merged-01.png` | The same pull request after the code owner approved it in the UI: approved, merged by a normal merge into the throw-away branch, head branch deleted; "Checks 6" are the pull_request runs described in table 5 of `../tables.md` | the pull request page, anonymous headless Chromium | after phase 2 | account avatars hidden in the page before capture |

The review state of each pull request is recorded as data too: `../prs/pr-*.json`. The images are presentation only; the evidence is the text they were made from.
