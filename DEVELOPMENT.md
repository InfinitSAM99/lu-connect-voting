# LU-CONNECT-VOTING — How We Work

## The Rule
Step by step. One command at a time. Plan before code. Test before declaring done.

## Shells
- **Termux** (`~/lu-connect-voting $`): run `git` commands only
- **Ubuntu** (`root@localhost:...#`): run `python`, `pytest`, `alembic`, file edits
- To enter Ubuntu: `proot-distro login ubuntu`
- To enter the project: `cd /data/data/com.termux/files/home/lu-connect-voting/api && source .venv/bin/activate`

## Testing
- Tests live in `api/tests/test_<feature>.py`
- Run from `api/` in Ubuntu: `pytest tests/ -q`
- Tests use `TEST_DATABASE_URL` only (never production)
- Full suite must pass before a milestone is done

## Git
- Always in Termux
- Never commit: `.env`, `*.pem`, `*.bak`, `__pycache__/`, `.venv/`
- Stage files by path, never `git add .`
- After commit, `git push origin main`

## Do NOT
- Print secrets
- Test against production
- Assume code — inspect it first
- Mix Termux and Ubuntu commands without labeling which is which
