# Contributing to `labkiln`

All changes to `main`—features, bug fixes, docs, and maintenance—follow a strict branch → review → PR → CI/regression → squash-and-merge workflow.

## 1. Branch From Up-to-Date `main`

Never commit or push directly to `main`. Create a descriptive branch per logical change:

```bash
git checkout main
git pull --ff-only origin main
git checkout -b feat/<short-slug>   # or fix/, docs/, chore/
```

## 2. Implement & Complete Code Review

Before opening a pull request:
- Review your full `git diff` for correctness, edge cases, clarity, and unintended edits.
- Keep vendored upstream reference/script files listed in `scripts/sync_upstream_skills.py` (`MANIFEST`) untouched.
- Add or update regression tests in `tests/` whenever changing behavior, CLI flags, state-machine logic, or skill helper scripts.

## 3. Run Local Verification Checks

```bash
# 1. Verify upstream vendored files and all SKILL.md relative links
uv run python scripts/sync_upstream_skills.py --check

# 2. Verify README relative links
uv run python -c "
import re, sys
from pathlib import Path
text = Path('README.md').read_text(encoding='utf-8')
links = re.findall(r'\[[^\]]+\]\(([^)#]+)\)', text)
rel = [l for l in links if not l.startswith(('http://', 'https://', 'mailto:'))]
broken = [l for l in rel if not Path(l).exists()]
print(f'Checked {len(rel)} relative links in README.md; broken={len(broken)}')
sys.exit(1 if broken else 0)
"

# 3. Lint source, tests, templates, scripts, and skill helper scripts
uv run ruff check src tests templates scripts \
  skills/failure-repair/scripts/triage_run.py \
  skills/trial-eval-and-report/scripts/build_report_skeleton.py \
  skills/paper-writing/scripts/build_paper_claims.py

# 4. Run full regression suite
uv run pytest -v
```

## 4. Open Pull Request & Pass CI / Regression Tests

Push your branch and open a PR against `main`:

```bash
git push -u origin <branch-name>
gh pr create --base main --head <branch-name> --title "<type>: <summary>" --body "..."
```

Fill out `.github/PULL_REQUEST_TEMPLATE.md` and wait for all required GitHub Actions checks (`.github/workflows/ci.yml`) to pass:
- **`Lint & Skills`** (Python 3.12): upstream skills & link check, `README.md` link check, Ruff lint.
- **`Regression Tests (Python 3.11)`** & **`Regression Tests (Python 3.12)`**: `pytest -v` plus a live CLI smoke check (`doctor`, `init`, `install-skills`, `next --json`, `wiki stats --json`, `hyp baseline`).

Fix any failures on the same branch and push until every required check is green.

## 5. Squash-and-Merge & Delete Feature Branch

`labkiln` enforces **squash-and-merge only** and automatic remote branch deletion on merge:

```bash
gh pr merge <pr-number> --squash --delete-branch
git checkout main
git pull --ff-only origin main
git branch -d <branch-name>   # use -D if git notes squash commit differs from branch tip
```
