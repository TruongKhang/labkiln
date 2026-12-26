## Summary

<!-- Describe what changed and why. -->

## Scope & Changes

- 

## Pre-PR Code Review Checklist

- [ ] Developed on a dedicated branch created from up-to-date `main` (not `main` directly).
- [ ] Self/peer review of full `git diff` completed (logic, edge cases, error handling, docs aligned).
- [ ] No unintended edits or untracked artifacts; vendored upstream files in `scripts/sync_upstream_skills.py` `MANIFEST` remain untouched.

## Verification

- [ ] `scripts/sync_upstream_skills.py --check` passed (0 broken links, all vendored files in `MANIFEST` intact).
- [ ] `README.md` relative links verified (0 broken).
- [ ] `ruff check` passed across `src`, `tests`, `templates`, `scripts`, and skill helper scripts.
- [ ] `pytest -v` passed locally and GitHub Actions regression matrix (Python 3.11 & 3.12 + CLI smoke check) is green.

## Merge Strategy

- [ ] Use **Squash and merge** once all required checks pass, and delete the feature branch after merge.
