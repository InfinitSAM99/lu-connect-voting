# LU-CONNECT-VOTING — Milestone Record

**Repository:** https://github.com/InfinitSAM99/lu-connect-voting
**Owner:** InfinitSAM99 (LU INFINIT)
**Last updated:** after Milestone 5a-ii (candidate routes + tests)

This file is the single source of truth for what has been built, what was decided, what is pending, and why. Update it at the end of every milestone. Do not let it go stale.

---

## Current State (End of Milestone 2)

### Infrastructure
- **Database:** Neon PostgreSQL, production project `ep-curly-band-bdev52ij-pooler` (neondb)
- **Test database:** Neon PostgreSQL, isolated project `ep-mute-pond-be84y6c5-pooler` (neondb)
- **Backend host:** Render (not yet deployed — local dev only)
- **Repo:** single `main` branch, all work pushed

### Codebase Layout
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
**Last updated:** after Milestone 5a-ii (candidate routes + tests)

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

### Milestone 4 — Election Management APIs ✅ Complete
- CRUD for elections, positions, status transitions
- Date management with UTC storage
- Backend-validated status transitions

### Milestone 5 — Candidate Management 🟡 In progress (5a-ii done: routes + tests; 5b pending)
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
