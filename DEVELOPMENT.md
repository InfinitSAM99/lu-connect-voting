Perfect. You are in nano and the file is empty and ready.

Let's paste Part 1 (the first half). Copy the text below (everything between the --- START --- and --- END --- markers) and paste it into nano:

--- START ---

LU-CONNECT-VOTING — How We Work

This file documents the process of building this project. For the current state of the project, see MILESTONES.md. For the vision, see the original blueprint.

---

The Rule That Governs Everything

Step by step, one command at a time, plan before code, test before declaring done.

Every milestone in this project has caught real production bugs by slowing down. Rushing produces code that works in dev and breaks in production. We are building a university election platform — bugs become lost votes and broken trust. Slow is correct here.

---

Environment

Development Device

· Android phone running Termux
· Ubuntu running via proot-distro inside Termux
· Project path inside Ubuntu: /data/data/com.termux/files/home/lu-connect-voting
· Project path inside Termux: ~/lu-connect-voting

Shell Discipline

Command type Shell Why
git (status, add, commit, push) Termux GitHub CLI is configured in Termux only
pip, python, alembic, pytest Ubuntu (venv active) Python venv lives in Ubuntu
File editing (cat >, nano, ls) Ubuntu Files live in the shared path

Prompts Tell You Where You Are

· Termux prompt: ~/lu-connect-voting $
· Ubuntu prompt: root@localhost:/data/data/com.termux/files/home/lu-connect-voting/api#
· Ubuntu with venv: (.venv) root@localhost:...

If the prompt doesn't match, stop and fix it before running anything.

Entering Ubuntu

proot-distro login ubuntu

Exiting Ubuntu

exit

Entering the API directory (Ubuntu)

cd /data/data/com.termux/files/home/lu-connect-voting/api
source .venv/bin/activate

---

--- END ---

After pasting, tell me "Part 1 done". Do NOT save or exit yet.

Excellent. Now let's paste Part 2 (the second half) right below what you just pasted.

Copy the text below (everything between the --- START --- and --- END --- markers) and paste it into nano:

--- START ---

The Workflow for Every Milestone

1. Plan first (no code)

Write out, in prose: What the milestone delivers, what it explicitly does NOT deliver, which tables/endpoints are involved, and which tests will verify it. The developer reviews the plan and replies. If anything is unclear or wrong, we fix the plan — not the code.

2. Implement in small steps

Each step is a single command or file write. After each step: run a verification, paste the output, and stop. Never bundle multiple independent steps into one response. If a step fails, we know exactly which step failed.

3. Write tests before declaring the milestone complete

Not "tests are nice." Tests are the definition of done.
Minimum coverage: Unit tests for pure functions, integration tests against the test DB, HTTP tests for every endpoint, and error path tests. Not just happy paths.

4. Run the full suite before committing

Not just the new tests. Run pytest tests/. This catches regressions in previously-passing tests caused by new changes.

5. Run the production smoke test after any schema or auth change

python scripts/smoke_test_production.py
This is the only thing that touches the real database during development. It cleans up after itself. If it fails, the milestone is not done.

6. Commit atomically with a descriptive message

One logical change per commit. Messages explain the why, not just the what. Include "Verified:" lines when tested.

7. Push to GitHub

git push origin main
Verify the push succeeded. If it fails, do not proceed — fix it first.

---

Testing Discipline

Test Database Isolation

· Production DB: DATABASE_URL in .env — real data, treated with respect.
· Test DB: TEST_DATABASE_URL in .env — completely separate Neon project, can be wiped freely.
· Safety check in conftest.py: pytest.exit() refuses to run if TEST_DATABASE_URL == DATABASE_URL.

Test Isolation Model

· Migrations applied once per session (not per test) — fast.
· Each test starts with a TRUNCATE of all app tables — fast, deterministic.
· Why TRUNCATE and not rollback: route handlers use db.commit() at the end. Transaction-rollback isolates the test but not the route, causing state to leak. TRUNCATE gives every test a truly clean slate.
· Setup writes in tests must db_session.commit() — the test session and route session are different objects. Uncommitted test writes are invisible to the route.

Email Mocking

· Tests patch send_admin_one_time_code to a ResendRecorder (no real emails sent).
· Each test can inspect mock_resend.calls to verify what was sent.

Slow Tests Are Expected

Each DB-touching test is ~5–10s because of Termux → Neon network round trips. A full suite run is ~4 minutes. This is fine. Do not skip tests to make the suite faster.

---

Security Rules (non-negotiable)

Never commit secrets

.env, lu_infinit_jwt_private.pem, lu_infinit_jwt_public.pem are all in api/.gitignore. Before every commit:
git check-ignore -v api/.env api/lu_infinit_jwt_private.pem api/lu_infinit_jwt_public.pem
All three must print matched patterns. If any is silent, do not commit — fix the .gitignore first.

Never print secret values

When diagnosing config:
python -c "from app.core.config import settings; import re; print(re.sub(r'://[^@]+@', '://***:***@', settings.DATABASE_URL))"

Never run tests against production

conftest.py enforces this. Never bypass it.

Never write plaintext secrets to the database

Hash column names must literally end in _hash — code_hash, token_hash, national_id_hash. No plaintext column exists for these. The service layer must hash before writing; enforced by naming and by tests.

Never print raw OTPs in production logs

In dev mode (no Resend API key), the OTP is logged — deliberately, so you can test locally. In production mode (Resend configured), the plaintext OTP is never logged. Enforced in email_service.py.

---

Migrations Discipline

· Every migration is reviewed before applying. Read it. Diff it against the models. Only then alembic upgrade head.
· Never edit a migration after it's applied. If a change is needed, write a new migration.
· Test DB gets the same migrations as production. If a migration breaks production, it breaks in tests too.

Migration review checklist:

☐ down_revision chains correctly
☐ All expected tables/columns/indexes present
☐ Partial indexes use postgresql_where=sa.text(...)
☐ Foreign keys use correct ondelete (RESTRICT for history, CASCADE for dependent data)
☐ CHECK constraints present
☐ downgrade() drops in correct reverse order

---

--- END ---

After pasting, tell me "Part 2 done". Do NOT save or exit yet.

Great. Here is Part 3 (the final section). Copy the text below and paste it at the very bottom of your nano editor.

--- START ---

Git Discipline

Commit messages

Format:
<type>(<scope>): <short summary>
<optional body explaining why, not what>
<optional "Verified:" lines listing what was tested>

Types: feat, fix, test, chore, refactor, docs, style, perf.

Branch strategy

Currently: single main branch, all work pushed. No feature branches.
Why: solo developer, atomic commits, tested before push. Branching adds ceremony without benefit at this scale.
When to reconsider: when there are ≥2 contributors, or when a change is large enough to warrant staged review.

Push after every milestone

Never leave a milestone's work unpushed. If your phone dies, the work dies with it. GitHub is the backup.

---

Debugging

The first thing to check when something fails

1. Which shell am I in? (see prompts above)
2. Is the venv active? (which python should show .venv/bin/python)
3. Am I in the right directory? (pwd should show .../api)
4. Did I paste the command correctly? (shell may have mangled line breaks)

When tests fail

1. Read the actual error, not the summary. The traceback names the exact line, the exact exception, the exact value.
2. Look for the simple explanation first. Most failures are ModuleNotFoundError, NameError, wrong DB URL, or a missing db_session.commit().
3. Don't guess. Add debug printing if the error is unclear.

The diagnostic test pattern

When a bug is unclear, write a minimal standalone test that:

· Reproduces the exact failing scenario.
· Prints [BEFORE], [HTTP], [AFTER] state.
· Uses a truly fresh session (not the test session) for the [AFTER] check.
  This isolates "is it the code?" from "is it the test?" in one run. Delete the diagnostic after fixing.

When a migration fails

1. Don't panic. The migration is almost always rolled back cleanly by Alembic's transactional DDL.
2. Check alembic current. If it's the previous revision, nothing was applied.
3. Read the SQL error. PostgreSQL tells you exactly which constraint/column/type failed.
4. Fix the migration, don't fix the DB. Never manually edit the DB to match a broken migration.

---

Documentation Discipline

· MILESTONES.md — update at the end of every milestone. Sections: State, Milestones, Bugs Found, Decisions, Known Limitations.
· DEVELOPMENT.md (this file) — update only when the process changes, not the state.
· Docstrings — every module and non-trivial function has one. Explain why, not just what.
· Inline comments — only where the code is non-obvious. Never comment on what the code obviously does.

---

What "Done" Means for a Milestone

A milestone is complete when all of these are true:

☐ Plan was written and approved before code
☐ All planned code is implemented
☐ Tests exist and cover happy paths and error paths
☐ Full test suite passes (pytest tests/ -q → all green)
☐ Production smoke test passes (python scripts/smoke_test_production.py)
☐ MILESTONES.md updated with the milestone and any bugs found
☐ git check-ignore confirms secrets are still ignored
☐ Commit is atomic with a descriptive message
☐ Push to GitHub succeeded

If any item is unchecked, the milestone is not done.

---

What to Do When Stuck

1. Slow down. The problem is almost always simpler than it looks.
2. Print the actual value. Not "I think it's X" — print X.
3. Check the last thing that worked. What changed between then and now?
4. Ask for the plan, not the code. If a solution isn't obvious, write out the plan in prose. The bug often reveals itself in the plan.
5. Never commit broken code to get unstuck. Fix it or revert it.

---

Recovery Scenarios

"I accidentally printed a secret"

· Change the secret immediately.
· The old value must be treated as compromised forever.
· Update api/.env, restart, redeploy.

"I accidentally committed .env or a PEM file"

· Do not simply git rm and commit again — the file is still in the history.
· Rotate every secret in that file immediately.
· Use git filter-repo to rewrite history as last resort.

"A migration is broken in production"

· Read the error — usually a constraint violation on existing data.
· Write a new migration that fixes the data, then the constraint.
· Never edit the applied migration.

"Tests pass locally but fail on Render"

· Almost always an environment difference: missing LU_* variable, different Python version.
· Check Render's env var UI matches api/.env.example.
· Check Render's Python version matches local.

---

The Long View

This project will take months to complete. It will go through phases where progress feels slow, where tests fail repeatedly, where features get redesigned. That is normal — it is what building serious software looks like.

The single most important discipline is not skipping the process when it feels tedious. Every shortcut in a voting platform becomes a security incident or a broken election later. The process is the product.
--- END ---

After pasting, tell me "Part 3 done".







Documentation checkpoint — writing the milestone record

Before we do anything else, we're writing a proper MILESTONES.md (and a DEVELOPMENT.md for "how we work") so:

· You can hand this project to another developer (or your future self) without re-explaining everything
· Every decision, bug, and gotcha is documented
· The next session starts with a clear roadmap

Two files, both committed to the repo. Neither contains secrets.

---

Next single command (Termux, in ~/lu-connect-voting)

Create the milestone record at the repo root:

```bash
cd ~/lu-connect-voting && cat > MILESTONES.md <<'EOF'
# LU-CONNECT-VOTING — Milestone Record

**Repository:** https://github.com/InfinitSAM99/lu-connect-voting
**Owner:** InfinitSAM99 (LU INFINIT)
**Last updated:** after Milestone 2 completion

This file is the single source of truth for what has been built, what was decided, what is pending, and why. Update it at the end of every milestone. Do not let it go stale.

---

## Current State (End of Milestone 2)

### Infrastructure
- **Database:** Neon PostgreSQL, production project `ep-curly-band-bdev52ij-pooler` (neondb)
- **Test database:** Neon PostgreSQL, isolated project `ep-mute-pond-be84y6c5-pooler` (neondb)
- **Backend host:** Render (not yet deployed — local dev only)
- **Repo:** single `main` branch, all work pushed

### Codebase Layout
```

api/
├── app/
│   ├── main.py                    FastAPI app, mounts /auth router
│   ├── core/
│   │   ├── config.py              Pydantic settings, LU_ prefixed secrets
│   │   ├── database.py            SQLAlchemy engine + SessionLocal
│   │   └── security.py            Argon2id, JWT RS256, OTP, refresh tokens
│   ├── models/
│   │   ├── base.py                DeclarativeBase
│   │   ├── election.py            University, Election, ElectionPosition, Candidate
│   │   └── membership.py          UniversityMember, AdminInvitationCode, AdminSession
│   ├── schemas/
│   │   └── auth.py                Pydantic request/response models
│   ├── services/
│   │   ├── email_service.py       Resend wrapper with dev-mode fallback
│   │   └── auth_service.py        Issue/consume/refresh/revoke logic
│   └── api/
│       ├── database.py            get_db dependency (route owns commit)
│       ├── deps.py                get_current_member dependency
│       └── routes/
│           └── auth.py            4 endpoints with error mapping
├── migrations/
│   ├── env.py
│   └── versions/
│       ├── 422a2288dc21_create_election_foundation_with_.py
│       ├── a2605fff22ff_create_membership_tables.py
│       └── 7567fe78e6ac_add_15_admin_limit_trigger.py
├── scripts/
│   └── smoke_test_production.py   End-to-end verification on production
├── tests/
│   ├── conftest.py                Fixtures: TRUNCATE isolation, migrations, email mock
│   ├── test_security.py           22 tests: crypto core
│   ├── test_otp_lifecycle.py      11 tests: OTP flow against real DB
│   └── test_auth_endpoints.py     17 tests: HTTP routes via TestClient
├── .env                           (git-ignored, real secrets)
├── .env.example                   (committed, names only)
├── .gitignore                     (protects .env + PEM keys)
├── alembic.ini
├── pytest.ini
└── requirements.txt               fully pinned

```

### Database Schema (7 tables)

**`universities`**
- `id` (UUID PK), `name`, `slug` (unique), `country`, `created_at`
- Multi-tenant root

**`elections`**
- `id`, `university_id` FK → `universities.id` **ON DELETE RESTRICT**
- `name`, `description`, `status` (enum: draft/nominations/scheduled/voting/closed/certified/archived)
- `starts_at`, `ends_at` (with check: `ends_at > starts_at`), `created_at`

**`election_positions`**
- `id`, `election_id` FK → `elections.id` **ON DELETE RESTRICT**
- `title`, `description`, `display_order`, `candidate_slots` (default 20, not a max), `is_required`, `created_at`
- Unique (`election_id`, `title`)

**`candidates`**
- `id`, `position_id` FK → `election_positions.id` **ON DELETE RESTRICT**
- `candidate_number`, `full_name`, `manifesto`, `photo_url`
- `status` (enum: pending/approved/rejected/withdrawn), `created_at`
- Unique (`position_id`, `candidate_number`)

**`university_members`**
- `id`, `university_id` FK → `universities.id` **ON DELETE RESTRICT**
- `email`, `full_name`, `role` (admin/student), `status` (pending/active/revoked)
- `is_founding_admin` (bool), `national_id_hash` (TEXT, student-only), `admission_number` (student-only)
- `created_at`, `updated_at`
- Constraints:
  - `UNIQUE (university_id, email)`
  - `UNIQUE (university_id, national_id_hash) WHERE national_id_hash IS NOT NULL`
  - `UNIQUE (university_id, admission_number) WHERE admission_number IS NOT NULL`
  - `UNIQUE (university_id) WHERE is_founding_admin = true` (exactly one founding admin per university)
  - CHECK: role='student' requires national_id_hash AND admission_number
  - CHECK: role='admin' forbids national_id_hash AND admission_number
  - CHECK: is_founding_admin implies role='admin'

**`admin_invitation_codes`**
- `id`, `member_id` FK → `university_members.id` **ON DELETE CASCADE**
- `code_hash` (TEXT — Argon2id of the raw code)
- `expires_at`, `consumed_at`, `created_at`
- CHECK: `expires_at > created_at`

**`admin_sessions`**
- `id`, `member_id` FK → `university_members.id` **ON DELETE CASCADE**
- `token_hash` (TEXT, unique — Argon2id of the prefixed refresh token)
- `device_label`, `created_at`, `last_used_at`, `expires_at`
- CHECK: `expires_at > created_at`

### Database Trigger

**`trg_enforce_university_admin_limit`** (BEFORE INSERT OR UPDATE OF role, status, university_id ON university_members)
- Enforces **15-admin cap per university**
- Uses `pg_advisory_xact_lock(hashtext(university_id::text))` to serialize concurrent admin inserts per university (prevents race)
- Counts only `role='admin' AND status IN ('pending','active')` — revoked admins do not occupy a seat
- Raises `ERRCODE = '23514'` on violation

### Auth Endpoints

| Endpoint | Auth | Returns |
|---|---|---|
| `POST /auth/consume-code` | public | access + refresh tokens + member profile |
| `POST /auth/refresh` | public | new access token |
| `POST /auth/issue-code` | bearer (founding admin only) | delivery status + expires_at |
| `POST /auth/revoke-all` | bearer (founding admin only) | revoked session count |

All error responses use structured `{"error": "...", "message": "..."}` bodies.

### Cryptographic Design

- **Hashing:** Argon2id (`m=19456, t=2, p=1` — OWASP 2024 parameters)
- **JWT:** RS256, `iss=lu-infinit`, `aud=lu-connect-voting-admin`
- **Access token TTL:** 15 min
- **Refresh token TTL:** 30 days (rolling on use)
- **OTP (sub-admin):** 10 min TTL, single-use
- **OTP (founding admin):** 30 min TTL, single-use
- **OTP format:** `LU-XXXX-XXXX` (8 chars from safe alphabet, no ambiguous characters)
- **Refresh token format:** `lu_rt_<43-char-urlsafe>`
- **Keys:** RS256 PEM in `.env` as `LU_JWT_PRIVATE_KEY_PEM` / `LU_JWT_PUBLIC_KEY_PEM`
- **Rotation:** generate new keypair, deploy alongside old, wait 15 min, remove old

### Test Coverage: 50 tests, all passing
- `test_security.py` — 22 (Argon2id, OTP gen, refresh token gen, JWT sign/verify/expiry/tamper/wrong-aud/wrong-iss)
- `test_otp_lifecycle.py` — 11 (issue, consume, single-use, expiry, revoked-member block, non-founding block, duplicate email, reissue)
- `test_auth_endpoints.py` — 17 (all four routes, happy paths + all error paths, cross-university isolation)

**Runtime:** ~4 min (slow because Termux on phone → Neon network round trips).

### End-to-End Verified on Production
`api/scripts/smoke_test_production.py` creates a throwaway university + founding admin, exercises the full auth flow, and cleans up. Last run: all 8 steps passed, cleanup succeeded, production left pristine.

---

## Milestones

### Milestone 1a — Election Foundation ✅ Complete
- 4 tables: universities, elections, election_positions, candidates
- All FKs use `ON DELETE RESTRICT` to protect election history
- Migration `422a2288dc21` applied to production Neon
- Verified: 3 RESTRICT FKs + constraints + indexes on real DB

### Milestone 1b — Membership + 15-Admin Cap ✅ Complete
- 3 tables: university_members, admin_invitation_codes, admin_sessions
- 4 partial/plain unique indexes enforcing: one email per university, one student per national_id_hash per university, one admission_number per university, one founding admin per university
- DB trigger with advisory lock: 15-admin cap, race-safe
- Migration `a2605fff22ff` + `7567fe78e6ac` applied to production Neon
- Verified with rollback-safe SQL tests: 15 admins pass, 16th blocked, cross-university independence, revoke frees a seat, second founding admin blocked, duplicate student national_id blocked

### Milestone 2 — Authentication ✅ Complete
- Cryptographic core with Argon2id, RS256 JWT, OTP/refresh token generators
- Email service (Resend) with dev-mode fallback
- 4 auth endpoints, all error-mapped
- `get_current_member` middleware with status check on every request
- 50 tests, all green
- 4 production bugs caught by tests (see "Bugs Found" below)
- Real RS256 keypair generated, keyed into `.env`
- Production smoke test verified end-to-end

### Milestone 1c — RLS Hardening ⬜ Deferred
- PostgreSQL Row-Level Security as a defense-in-depth layer
- Deferred until app layer is stable (avoid RLS + connection pooling interactions breaking things mid-development)

### Milestone 3 — Student CSV Import + Profiles ⬜ Not started
- Student CSV upload, duplicate detection, error reporting
- Student profiles table
- Student auth flow (OCR or CSV+password — design decision pending)
- Feeds Milestone 6 (voting)

### Milestone 4 — Election Management APIs ⬜ Not started
- CRUD for elections, positions, status transitions
- Date management with UTC storage
- Backend-validated status transitions

### Milestone 5 — Candidate Management ⬜ Not started
- Candidate registration, approval, rejection, withdrawal
- Freeze list when voting opens

### Milestone 6 — Secure Voting Engine ⬜ Not started
- Eligibility verification
- Anonymous ballot casting
- Cryptographic ballot encryption (ElectionGuard evaluation pending)
- Duplicate vote prevention
- Trustee key management

### Milestone 7 — Results & Auditing ⬜ Not started
- Secure tallying, verification, audit trail, certification

### Milestone 8 — Mobile Apps ⬜ Not started
- React Native / Expo admin app
- React Native / Expo student app
- Old `lu-voting` project to be inspected for UI inspiration

### Milestone 9 — LU INFINIT Owner Platform ⬜ Not started
- University registration by LU INFINIT
- Founding admin assignment
- Global scheduling
- Multi-university monitoring

### Milestone 10 — Production Prep ⬜ Not started
- Security audits, load testing, backups, monitoring, rate limiting, incident response, legal/procedure review

---

## Bugs Found During Development (and fixed)

Every one of these was caught by tests before reaching users:

1. **`auth_service._verify_otp_for_member` non-deterministic ordering** — Ordered codes by `created_at DESC`, but two codes inserted in the same transaction share the same server-default `created_at` (Postgres `now()` is transaction-start). Sometimes the wrong code was picked. Fixed: order by `expires_at DESC` (most recently issued always has the furthest expiry).

2. **`api/database.py::get_db` not committing under FastAPI 0.165** — Relied on yielding then calling `session.commit()` after the yield. FastAPI 0.165 tears down `yield` dependencies via `aclose()`, which raises `GeneratorExit` at the yield point. Code after the yield never ran. Every write on every endpoint was silently discarded. Fixed: `get_db` only yields and closes; routes own the transaction boundary via explicit commit/rollback.

3. **`revoke_all_sessions` — invalid expiry** — Set `expires_at = now()`. Could violate `ck_session_expiry_after_creation` (which requires `expires_at > created_at`) when `now <= created_at` (same-second revoke, clock skew). Fixed: `expires_at = created_at + interval '1 microsecond'` — always satisfies the constraint and always in the past.

4. **`revoke-all` route broken by dependency chain** — Same underlying `get_db` issue. Fixed by same change as bug 2.

The lesson: **write tests before declaring a milestone complete.** Four bugs would have shipped as production surprises otherwise.

---

## Important Decisions Recorded

### Technology
- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2.x (sync), Alembic, Pydantic v2, psycopg (v3)
- **Database:** Neon PostgreSQL — one project, one database, multi-tenant by `university_id` FK. No per-university databases.
- **Auth:** Custom (not Better Auth). PyJWT + RS256. Argon2id hashing.
- **Email:** Resend
- **Frontend (future):** React Native / Expo
- **Hosting:** Render (backend) + Neon (database)

### Explicitly rejected
- **Supabase** — blueprint said "I have explicitly chosen Neon instead"
- **Better Auth** — JavaScript-first, does not integrate cleanly with FastAPI
- **Per-university databases** — one shared DB, tenant-isolated by app + (eventually) RLS

### Design choices
- **Admin tokens:** "forever" replaced with 30-day rolling refresh (security)
- **Founding admin self-revoke:** blocked — must go through LU INFINIT (Milestone 9)
- **Founding admin codes:** issued only by LU INFINIT, not by the founding admin themselves (prevents a compromised founding admin from reissuing their own code)
- **Admin 15-cap:** enforced at DB trigger level with advisory lock, not just code
- **Passwordless admin auth:** email + OTP is the auth boundary. Email compromise = account compromise. Known limitation, documented. Device-trust can be added later (Milestone 10).
- **Student auth design:** still under evaluation. Options: OCR + secondary factor, or CSV-match + first-login binding. Decision deferred to Milestone 3 planning.

### Security posture
- Secrets in `.env` (git-ignored) and Render env vars, never committed
- PEM keys git-ignored via `api/.gitignore`
- `LU_` prefix on all platform secrets to prevent confusion with third-party libraries
- All hashing uses Argon2id with OWASP 2024 parameters
- All tokens use RS256 (asymmetric — public key can verify without exposing private key)
- No plaintext secrets ever logged in production mode
- Test suite refuses to run if `TEST_DATABASE_URL` == `DATABASE_URL`

### Known limitations (documented, not bugs)
- **Email revocation gap:** Access tokens remain valid up to 15 min after revocation (bearer credential). Mitigated by `get_current_member` checking `status='active'` on every request.
- **No access token rotation:** Refresh tokens are not rotated on use. Documented for Milestone 10 hardening.
- **No device-trust challenge:** New devices don't require additional verification. Milestone 10.
- **No audit log table:** Auth actions logged to stdout (Render logs are greppable). Full audit table is Milestone 7.
- **Single admin per email per university only:** An email can exist at two universities. The consume-code flow looks up by email only, and returns the earliest-created match. Fix is to add `university_slug` to the consume-code request — deferred until Milestone 3 or 8.
- **No RLS yet:** Tenant isolation is enforced at the app layer (`get_current_member` + explicit WHERE clauses). RLS is Milestone 1c hardening.

---

## How to Resume This Project

1. **Environment:** Android + Termux + `proot-distro login ubuntu`
2. **Enter API:** `cd /data/data/com.termux/files/home/lu-connect-voting/api && source .venv/bin/activate`
3. **Run tests:** `pytest tests/ -q` (should be 50 passed)
4. **Run smoke test:** `python scripts/smoke_test_production.py` (production-safe, cleans up)
5. **Check migrations:** `alembic current` and `alembic history`
6. **Git:** work from `main`, commit atomically, push to `origin/main`

### Shell discipline (learned the hard way)
- **Git commands** run in Termux (`~/lu-connect-voting`)
- **Python/alembic/pytest** run in Ubuntu with venv active
- **Ubuntu prompt** always shows `root@localhost:/data/data/...`
- **Termux prompt** shows `~/lu-connect-voting`
- If `python -c "from app..."` fails with `ModuleNotFoundError`, you're either not in Ubuntu or venv not active

### Development workflow
1. Plan milestone in prose (review before code)
2. Implement in small steps, verify each
3. Write tests before declaring complete
4. Run full suite (not just new tests) before commit
5. Run smoke test after any schema or auth change
6. Commit atomically with descriptive messages
7. Push to GitHub

### Things to NOT do
- Never commit `.env` or `*.pem` files
- Never print secret values in the terminal
- Never run tests against production (`TEST_DATABASE_URL` must differ)
- Never create a new Alembic migration without reviewing it first
- Never skip the pre-commit `git check-ignore` on secrets
- Never change `requirements.txt` without re-running tests
EOF
echo "MILESTONES.md created, $(wc -l < MILESTONES.md) lines"
```

Paste the output. Expected: MILESTONES.md created, <N> lines where <N> is around 250.
