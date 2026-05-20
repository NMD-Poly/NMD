---
name: commit
description: "Auto-commit using Conventional Commits standard. TRIGGER: automatically after every logical work block (new feature, bugfix, refactor, docs update, end of session). No questions to Maksym."
---

# Commit — Polymarket Prediction System

Auto-commit after completing a work block. Uses **Conventional Commits** format.

## When to trigger

- Finished a new feature or module
- Fixed a bug
- Refactored existing code (no behaviour change)
- Updated docs, STATE.md, CONTEXT.md, or agent files
- Added or updated tests
- End of a working session (if there are changes)

**No questions.** Never ask "should I commit?", "push?", "what message?" — just do it.

---

## Conventional Commits format

```
<type>(<scope>): <short description>
```

### Types

| Type | When to use | Example |
|------|-------------|---------|
| `feat` | New feature or capability | `feat(engine): add Kelly fraction cap validation` |
| `fix` | Bug fix | `fix(gamma): correct token_id JSON parsing` |
| `refactor` | Code restructuring, no behaviour change | `refactor(rate_model): extract NegBin CDF helper` |
| `perf` | Performance improvement | `perf(xtracker): replace serial fetch with asyncio.gather` |
| `test` | Adding or updating tests | `test(kelly): add edge case for P_market=0.99` |
| `docs` | Documentation, STATE.md, CONTEXT.md, REQ.md | `docs: update STATE.md backlog after BT-01 run` |
| `chore` | Dependencies, config, .env.example, CI | `chore: add httpx to requirements.txt` |
| `data` | Changes to historical_rates.py or data pipeline | `data: add 5 resolved markets to historical_rates` |

### Scope (optional but recommended)

Use the module or layer name: `engine`, `gamma`, `xtracker`, `rate-model`, `frontend`, `kelly`, `edge`, `backtest`, `api`, `db`

### Short description rules

- Imperative mood — "add", "fix", "update" (not "added", "fixes", "updating")
- No capital letter at start
- No period at end
- Max 72 characters

### Full example messages

```
feat(xtracker): add parallel slug fetch with asyncio.gather
fix(gamma): parse clobTokenIds as JSON string not list
refactor(kelly): extract fractional cap into separate function
perf(api): cache count-signals response with 30s TTL
test(edge): add boundary tests for |edge| < 0.05 threshold
docs: update STATE.md — BT-01 complete, Brier score 0.17
data: add 3 resolved musk bracket markets to historical_rates
chore: bump anthropic SDK to 0.97.0
```

---

## Workflow

### Step 1: Check status

```bash
git status
```

If no changes — exit. Nothing to commit.

### Step 2: Stage files

```bash
git add <specific files>
```

**IMPORTANT:**
- Do NOT use `git add .` or `git add -A`
- Stage only the specific changed files

**Never commit:**
- `.env` — contains ANTHROPIC_API_KEY and other live secrets
- `tmp/` — temporary work files
- `__pycache__/`, `*.pyc`, `.DS_Store`
- `frontend/node_modules/`
- `data/raw/` — raw market data, gitignored

### Step 3: Commit

```bash
git commit -m "<type>(<scope>): <description>"
```

### Step 4: Push

```bash
git push
```

If push fails — report reason and suggest resolution. Don't crash silently.

### Step 5: Backup .env

```bash
PROJECT_NAME=$(basename "$PWD")
BACKUP_DIR="$HOME/Library/Mobile Documents/com~apple~CloudDocs/backups/$PROJECT_NAME"
mkdir -p "$BACKUP_DIR"
cp .env "$BACKUP_DIR/.env" 2>/dev/null && echo ".env backed up to iCloud" || echo "No .env found, skipping backup"
```

---

## Checklist

- [ ] `git status` — changes exist
- [ ] `git add` specific files only (not .env, not tmp/, not node_modules/)
- [ ] `git commit -m` with Conventional Commits format
- [ ] `git push`
- [ ] `.env` backed up to iCloud (if .env exists)
