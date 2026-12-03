# LU-CONNECT-VOTING — How We Work

This file documents the **process** of building this project. For the **current state** of the project, see `MILESTONES.md`. For the vision, see the original blueprint (not committed — kept in the developer's notes).

---

## The Rule That Governs Everything

**Step by step, one command at a time, plan before code, test before declaring done.**

This is not a suggestion. Every milestone in this project has caught real production bugs by slowing down. Rushing produces code that works in dev and breaks in production. We are building a **university election platform** — bugs become lost votes and broken trust. Slow is correct here.

---

## Environment

### Development Device
- **Android phone** running **Termux** (Android terminal emulator)
- **Ubuntu** running via `proot-distro` inside Termux (provides a full Linux userspace)
- Project path inside Ubuntu: `/data/data/com.termux/files/home/lu-connect-voting`
- Project path inside Termux: `~/lu-connect-voting` (equivalent)

### Shell Discipline

| Command type | Shell | Why |
|---|---|---|
| `git` (status, add, commit, push) | **Termux** | GitHub CLI is configured in Termux only |
| `pip`, `python`, `alembic`, `pytest` | **Ubuntu** (venv active) | Python venv lives in Ubuntu, only Ubuntu has the right Python environment |
| File editing (`cat >`, `nano`, `ls`) | Ubuntu | Files live in the shared path, but `nano` and `openssl` are in Ubuntu |

### Prompts Tell You Where You Are

- **Termux prompt:** `~/lu-connect-voting $`
- **Ubuntu prompt:** `root@localhost:/data/data/com.termux/files/home/lu-connect-voting/api#`
- **Ubuntu with venv:** `(.venv) root@localhost:...`

**If the prompt doesn't match, stop and fix it before running anything.**

### Entering Ubuntu
```bash
proot-distro login ubuntu
exit
cd /data/data/com.termux/files/home/lu-connect-voting/api
source .venv/bin/activate

Paste the output. Expected: `DEVELOPMENT.md` now has roughly **60 lines** (this chunk). Then I'll give you the next chunk to append (`>>` instead of `>`).
