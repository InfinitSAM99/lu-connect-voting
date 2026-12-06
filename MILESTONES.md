# LU-CONNECT-VOTING — Milestone Record

**Repository:** https://github.com/InfinitSAM99/lu-connect-voting
**Owner:** InfinitSAM99 (LU INFINIT)
**Last updated:** 2026-12-06. CI green at **304 passed** on `main`: trustee signatures, student election endpoints and their tests are in. Nothing deployed to production.

This file is the single source of truth for what has been built, what was decided, what is pending, and why. Update it at the end of every milestone. Do not let it go stale. Commands live in DEVELOPMENT.md, not here.

---

## Current State (as of 2026-12-05)

### Infrastructure
- **Production database:** Neon PostgreSQL, project `ep-curly-band-bdev52ij-pooler` (neondb), revision `5dbf6ead3d27` per `alembic current`. **Ten newer migrations are NOT applied** (see "Before deploy").
- **Test database:** Neon PostgreSQL, isolated project `ep-mute-pond-be84y6c5-pooler` (neondb). The test suite runs `alembic upgrade head` on it, so it is at head `a4f7c1d9e3b6` (confirm with `alembic current` against the test URL). The `lu_app` role exists on this database ONLY (created by hand 2026-12-04).
- **Backend host:** Render — configured, not yet deployed.
- **Repo:** single `main` branch, all work pushed. The repository is private for now (a public-release checklist is under Parked Plans).
- **Runtime environment:** Android + Termux + `proot-distro` Ubuntu, Python 3.12, venv at `api/.venv`.
- **Stack:** Python 3.12, FastAPI, SQLAlchemy 2.x (sync), Alembic, Pydantic v2, psycopg v3, Neon PostgreSQL, Resend (email), `cryptography` (ballot encryption), Render (deploy target).

### Verification provenance
- **CI (2026-12-05):** GitHub Actions runs the full suite as `lu_app` on every push to `main` and on pull requests. `118c83a`: 232 passed. `8e8e5d2`: 237. `dac581a`: 253 passed, `pip-audit` found no known vulnerabilities. Since then: `0e33ec4` (sealing) merged by `c7a81d1`, then `33382de` (seal guard, more seal tests, `key_split`, `tally`, ceremony and export scripts, `test_key_split.py`, `test_tally.py`). **CI on `33382de`: 285 passed, 1 failed** (`test_seal_refuses_to_run_if_rls_applies_to_its_owner`). Cause: migration `d1e5a9c3b7f4` had been edited to add the RLS guard after it was already applied to the shared test database, so that database kept the old `seal_ballot_box()`. Fixed by new migration `a4f7c1d9e3b6` (CREATE OR REPLACE of both seal functions), a test that hands the function to `lu_app`, and `test_seal_function_current.py` (checks the live function body). **After the fix: 288 passed.** Then the signatures and student-endpoints batch: **304 passed**, no failures. A static count of the zip taken from `33382de` finds 251 test functions across 34 files (parametrized tests expand to more, so this is not the CI number).
- **Schema fingerprint 2026-12-05** (`api/scripts/schema_fingerprint.py`): production is an exact prefix of the test DB; the only differences are objects from the unapplied migrations. `forbid_vote_change` is attached as `trg_ballots_append_only` and `trg_voter_participation_append_only`.
- **As lu_app (2026-12-05):** all test files pass one at a time with `LU_TEST_AS_APP_ROLE=true`: 224 tests plus 6 new leak tests (230). `test_security` has 24 tests, not 33.
- **Full suite:** 208 tests, 2026-12-04: 207 passed, 1 failed (old test helper), 1 Neon connection error at teardown. After the helper fix the two affected files passed (31).
- **Test DB:** migrations applied through head by the test suite.
- **Production DB:** at `5dbf6ead3d27`; schema fingerprint 2026-12-05 (`api/scripts/schema_fingerprint.py`) shows production is an exact prefix of the test DB: the only differences are the objects from the six-plus migrations not yet applied. None of the M6 schema is on production yet.

### Database Schema

**15 tables** (14 application tables + `alembic_version`):
`universities`, `elections`, `election_positions`, `candidates`, `university_members`, `admin_invitation_codes`, `admin_sessions`, `university_api_keys`, `student_import_batches`, `student_auth_tokens`, `election_keys`, `voter_participation`, `ballots`, `rate_limit_hits`, `alembic_version`.

(Production currently has the first 10 plus `alembic_version` = 11 tables.)

**Migration chain** (linear, head = `a4f7c1d9e3b6`):

```
<base>
  -> 422a2288dc21  create election foundation with restrict deletes
  -> a2605fff22ff  create membership tables
  -> 7567fe78e6ac  add 15 admin limit trigger
  -> 8a5880b2fa5d  add student imports api keys and id_number update
  -> 5dbf6ead3d27  add student auth tokens            <- PRODUCTION IS HERE
  -> b7c1e4a9d2f0  add voting tables                  (not on production)
  -> c2d9f6a1b8e3  key test and date lock             (not on production)
  -> d4a8b2c6e1f7  add rate_limit_hits                (not on production)
  -> e5b9c3d7f2a8  lock positions and candidates      (not on production)
  -> f6a1c4d8b2e9  block early stop            (not on production)
  -> a7d2e5b8c1f4  grant lu_app privileges       (not on production)
  -> b8e3f7a2c5d1  rls pilot on elections             (not on production)
  -> c9f4a8b3d6e2  rls on all tenant tables + tenant_for_* lookups  (not on production)
  -> d1e5a9c3b7f4  seal the ballot box when voting ends             (not on production)
  -> a4f7c1d9e3b6  reapply seal functions with the RLS guard        (not on production)
```

#### universities
- id (UUID PK), name, slug (unique), country, created_at. Multi-tenant root.

#### elections
- id, university_id FK -> universities.id ON DELETE RESTRICT.
- name, description, status (CHECK: draft/nominations/scheduled/voting/closed/certified/archived).
- starts_at, ends_at — both nullable; CHECK `ends_at IS NULL OR starts_at IS NULL OR ends_at > starts_at`.
- created_at.

#### election_positions
- id, election_id FK ON DELETE RESTRICT.
- title, description, display_order, candidate_slots (default 20), is_required, created_at.
- UNIQUE (election_id, title) `uq_position_title_per_election`. CHECK display_order > 0, candidate_slots >= 1.

#### candidates
- id, position_id FK -> election_positions.id ON DELETE RESTRICT.
- candidate_number, full_name, manifesto, photo_url, status (pending/approved/rejected/withdrawn), created_at.
- UNIQUE (position_id, candidate_number). CHECK candidate_number > 0.

#### university_members
- id, university_id FK RESTRICT; email, full_name, role (admin/student), status (pending/active/revoked), is_founding_admin.
- Student-only fields: id_number_hash (keyed HMAC, plaintext never stored), admission_number, course, profile_picture_url.
- created_at, updated_at.
- Constraints: `uq_member_university_email`, partial uniques on admission_number, id_number_hash and founding admin, plus role/status/student-field CHECKs.

#### admin_invitation_codes
- id, member_id FK CASCADE; code_hash (Argon2id), expires_at, consumed_at, created_at. CHECK expires_at > created_at.

#### admin_sessions
- id, member_id FK CASCADE; token_hash (unique, Argon2id of refresh token), device_label, created_at, last_used_at, expires_at.
- Also used for student refresh tokens.

#### university_api_keys, student_import_batches
- As before (added 8a5880b2fa5d). No index on `student_import_batches.uploaded_by` (limitation 13).

#### student_auth_tokens (5dbf6ead3d27)
- id, member_id FK CASCADE; token_hash (Argon2id), purpose (activation/login), expires_at, consumed_at, created_at.
- Tokens carry their row id, so consumption does one Argon2 check (limitation 17 fixed).

#### election_keys (b7c1e4a9d2f0, test_hash added in c2d9f6a1b8e3)
- election_id (PK, FK RESTRICT), public_key (base64 X25519, 32 bytes), fingerprint (sha256 of raw key), tested_at, test_hash.
- The private key never reaches the server. Trustees hold it (design below).

#### voter_participation (b7c1e4a9d2f0)
- PK (election_id, member_id), both FK RESTRICT. Records THAT a student voted, never WHAT. The primary key is the double-vote guard.

#### ballots (b7c1e4a9d2f0)
- id, election_id FK RESTRICT (indexed), ciphertext (bytea), receipt_hash (sha256 of receipt, unique).
- No voter and no timestamp, on purpose.

#### rate_limit_hits (d4a8b2c6e1f7)
- PK (scope, key_hash, window_start), hits (CHECK >= 1), index on window_start. Fixed-window counters using database time. Old rows are cleaned up opportunistically.

### Database Triggers
- `trg_enforce_university_admin_limit` (university_members): 15-admin cap with `pg_advisory_xact_lock`, race-safe; revoked admins free a seat.
- `forbid_vote_change` (b7c1e4a9d2f0, changed in d1e5a9c3b7f4): blocks edits to `ballots` and `voter_participation`. The only DELETE allowed is from inside the seal trigger.
- `trg_elections_seal_ballot_box` (d1e5a9c3b7f4, SECURITY DEFINER, pinned `search_path`): when status leaves `voting` (including straight to `archived`), that election's participation rows and ballots are deleted and written back in random order in the same transaction, so they share one xmin. Guards: it fails loudly if row level security applies to the function owner (`row_security_active`, otherwise the deletes would match nothing and the count checks would pass at 0 = 0); it compares row counts before and after; `forbid_vote_change` allows a DELETE only when `pg_trigger_depth() > 1`, `app.sealing` equals that election's id, and the election is no longer `voting`, so setting the flag by hand does not open a way in. Execute is revoked from PUBLIC.
- `trg_election_keys_lock`: the election key cannot be inserted, changed or deleted once the election is `voting`, `closed`, `certified` or `archived`.
- `trg_elections_lock` (`lock_election_dates`): once an election is in `voting` or later, dates and university cannot change and status cannot go back to draft/nominations/scheduled.
- `trg_positions_lock` and `trg_candidates_lock` (e5b9c3d7f2a8): positions and candidates cannot be inserted, updated or deleted once the election is `scheduled` or later. They take `FOR SHARE` on the election row so a status change and a content write cannot interleave. Moving back to `nominations` unlocks (the state machine allows it from `scheduled`).
- `trg_elections_no_early_stop` (f6a1c4d8b2e9): status cannot leave `voting` before `ends_at` (database time).

### API Endpoints

All error responses use structured `{"error": "...", "message": "..."}` bodies (inside FastAPI's `detail`).

**Authentication (/auth)**

| Endpoint | Auth | Purpose | Rate limit (per IP) |
|---|---|---|---|
| POST /auth/consume-code | public | exchange one-time code for tokens | 5 / 10 min |
| POST /auth/refresh | public | refresh token -> new access token | 30 / min |
| POST /auth/issue-code | bearer (founding admin) | invite a sub-admin | — |
| POST /auth/revoke-all | bearer (founding admin) | revoke another admin | — |

**Student authentication (/auth/student)**

| Endpoint | Auth | Purpose | Rate limit (per IP) |
|---|---|---|---|
| POST /auth/student/activate | public (magic-link token) | consume activation or login token, mint JWTs | 10 / min |
| POST /auth/student/login | public | request a login link by `{email, university_slug}`; same 200 on every path; 60 s cooldown per student | 5 / 10 min |

**Student management (/students)**
- POST /students/import (admin), POST /students/{member_id}/resend-activation (admin), GET and PATCH /students/me (student; only `course` and `profile_picture_url` editable).

**Student elections (CI green, 304)**
- GET /students/me/elections: the student's own university's elections in `scheduled`, `voting`, `closed` or `certified`, each with `has_voted` and an advisory `can_vote` (status, database time and not yet voted).
- GET /students/me/elections/{id}: ballot view with positions and APPROVED candidates only; 404 for another university's election or one not yet scheduled.
- `has_voted` reads the student's own `voter_participation` row; it never links to a ballot.

**Elections (/elections)**
- POST /elections, GET /elections, GET /elections/{id}, POST /elections/{id}/positions, PATCH /elections/{id}/status (all admin).
- Election key (admin): PUT /elections/{id}/key (upload public key), POST /elections/{id}/key/challenge (sealed test message), POST /elections/{id}/key/verify (trustee answer unlocks the key for opening).

**Candidates (/candidates)**
- Add, list, transition status and delete (admin, tenant-scoped, only while the election is draft or nominations).

**Voting**

| Endpoint | Auth | Purpose |
|---|---|---|
| POST /elections/{id}/vote | bearer (student) | cast one encrypted ballot; body `{"choices": {position_id: candidate_id}}`; returns a receipt shown once. 201, or 409 already_voted / voting_not_open / voting_not_ready, 422 invalid_ballot, 404 other university |

**Observer (public, rate limited)**

| Endpoint | Purpose | Rate limit (per IP) |
|---|---|---|
| POST /elections/{id}/receipts/check | `{found: true/false}` for a receipt in that election | 10 / min |
| GET /elections/{id}/observer | fingerprint, every ballot hash, ballot and participation counts, key fingerprint; only after `closed`/`certified`, or `archived` once `ends_at` has passed (database time) | 30 / min |

Observer fingerprint algorithm (`lu-observer-v1`): leaf = sha256(ciphertext) hex; sort leaves ascending; fingerprint = sha256("lu-observer-v1\n" + election_id + "\n" + count + "\n" + leaves joined by "\n"). Order-independent, so insertion order cannot leak.

### State Machines

Election status (`election_service.VALID_TRANSITIONS`):

```
draft       -> nominations | archived
nominations -> scheduled | draft | archived
scheduled   -> voting | nominations | archived
voting      -> closed | archived
closed      -> certified | archived
certified   -> archived
archived    -> (terminal)
```

Guards:
- ->scheduled and ->voting require both starts_at and ends_at.
- ->voting requires a TESTED election key and at least one approved candidate in every position (`_require_ready_for_voting`). This closes former limitation 9.
- Positions and candidates are frozen from `scheduled` onward, in both the app and the database.
- Leaving `voting` is blocked before `ends_at`, in the app and the database.

Candidate status: `pending -> approved | rejected`, `approved -> withdrawn`; rejected and withdrawn are terminal. Mutations only while the election is draft or nominations (`MUTABLE_ELECTION_STATES`), now also enforced by DB triggers.

### Cryptographic Design

**Accounts and tokens**
- Hashing: Argon2id (m=19456, t=2, p=1 — OWASP 2024).
- JWT: RS256, iss=lu-infinit, aud=lu-connect-voting-admin. Access 15 min; refresh 30 days rolling.
- Admin OTP (sub-admin): 10 min, single-use, `LU-XXXX-XXXX`. Founding OTP: 30 min.
- Student activation token: 7 days, single-use, `lu_activate_` prefix, carries its row id. Student login token: 30 min, same format, row-locked on use.
- Refresh token format `lu_rt_<32 hex session id>_<43-char secret>`. The id lets refresh load one session row and do one Argon2 check (4f52a34).
- Student ID numbers: keyed HMAC (`LU_ID_HASH_SECRET`), so duplicates are detectable.
- Admin and student tokens share one audience; the DB row's role is the discriminator.
- Key rotation: new keypair, deploy alongside the old, wait 15 min, remove the old.

**Ballots (`app/core/ballot_crypto.py` — NEEDS INDEPENDENT SECURITY REVIEW)**
- Sealed box: ephemeral X25519 + HKDF-SHA256 (info binds the scheme name, ephemeral and recipient public keys) + AES-256-GCM. Output: ephemeral public key (32) | nonce (12) | ciphertext.
- Since 2026-12-04 (`lu-vote-v2`): ballots and key challenges are bound to their election as authenticated data.
- Ballot plaintext: JSON map `position_id -> candidate_id` (null for a skipped optional position), length-prefixed and zero-padded to a multiple of 1024 bytes sized by the number of positions, so ciphertext length does not reveal skips.
- Receipt: `LU-` + 128 random bits (urlsafe). Only its sha256 is stored.
- Vote transaction: election row locked `FOR SHARE` (an admin status change waits for in-flight votes); status AND database time must both say voting is open; key must be tested; every required position needs an approved candidate of that position; participation insert (`ON CONFLICT DO NOTHING ... RETURNING`) and ballot insert happen in one transaction. A failed ballot does not burn the vote.

**Trustee key ceremony and counting (33382de — NEEDS INDEPENDENT SECURITY REVIEW)**
- `app/core/key_split.py` (standard library only): 2-of-3 by the pair method. For each trustee pair (1-2, 1-3, 2-3) a fresh random pad is drawn; one trustee gets the pad, the other gets secret XOR pad. Each trustee holds two pieces; any two trustees share exactly one pair and can recover the key; one trustee alone learns nothing. Share format `LU-SHARE-1:<set id>:<pair>:<a|b>:<base64>:<8-hex checksum>`. `combine` refuses shares from different ceremonies, incomplete pairs and disagreeing results (a wrong share is caught when two complete pairs are present).
- `scripts/key_ceremony.py generate`: makes the X25519 key, splits it, self-tests that every pair recovers the same public key and that no single trustee can, writes `trustee-1..3.txt` (mode 0600) and `public.json`, and refuses a non-empty output folder. The private key is never written or printed. Run on an offline machine; hand each trustee only their own file.
- `scripts/export_ballots.py`: exports ciphertexts of a closed, certified or archived election, one base64 line each, using `LU_EXPORT_DATABASE_URL` (owner role; `lu_app` is RLS-scoped and sees nothing). Refuses other statuses; never prints the URL.
- `app/core/tally.py` and `key_ceremony.py tally`: recomputes the `lu-observer-v1` fingerprint from the exported ballots and stops if it differs from the published one; recombines the key from two trustees' files and stops if its public key differs from the election's; opens ballots in random order; prints totals and skip counts per position only. One unreadable ballot stops the count and reports only how many, never which.
- Trustee signatures (CI green, 304): `app/core/signing.py` and `key_ceremony.py sign`. Each trustee gets an Ed25519 signing key at generate (private line `LU-SIGN-1` in their own file, public keys in `public.json`). At close two trustees sign `lu-trustee-sign-v1 \n election_id \n fingerprint`; `tally` now REQUIRES `--public-json` and `--signatures` and stops unless 2 different trustees' signatures are valid for this election, ceremony and fingerprint (one bad signature stops everything).
- Not built: the server does not store or publish the signatures; the combined private key exists in memory on the counting machine; share files are plain text on the trustees' media.

### Approved Voting Design
- New key per election; 3 outside trustees, any 2 can open; the platform owner holds no key.
- Offline key ceremony; trustees check the key fingerprint before voting.
- Encrypted ballots, receipts, observer fingerprints, hard close at `ends_at`.
- Eligibility: own university only, all positions in the election.
- Optional positions may be skipped; required positions may not.
- Trustees should sign the observer fingerprint at close (the scripts compare the fingerprint but do not sign it yet).

### Test Coverage

**Last full-suite run: CI 2026-12-05, 253 tests** (see Verification provenance). New since 208 includes test_rls_leaks, test_security_headers, test_hardening; test_ballot_seal (7) awaits CI.

New in `33382de`: `test_key_split.py` (9 test functions: every pair recovers, one trustee cannot, tampering and mixed ceremonies refused), `test_tally.py` (8, including a full ceremony-then-count run), and more cases in `test_ballot_seal.py` (7 test functions; covers close as `lu_app`, other elections untouched, direct delete/update still blocked after close, archive straight from voting, no-votes close, and the RLS guard). Earlier this session: test_voting.py (16, including a concurrent double-vote test and decrypting a stored ballot), test_observer.py (7), test_rate_limit.py (3), test_content_lock.py (4), plus the election-key and voting-guard tests added in M6 step 2. Earlier files unchanged: test_security, test_auth_edge_cases, test_auth_endpoints, test_student_profile, test_candidates, test_elections, test_otp_lifecycle, test_student_login, test_resend_activation, test_student_import, test_m3_hardening, test_import_emails.

Test-suite notes:
- Rate limiting is switched off by default in tests (`LU_RATE_LIMIT_ENABLED=false`, autouse fixture); the rate-limit tests turn it on.
- Because content is frozen from `scheduled`, test helpers must seed positions and candidates while the election is draft/nominations and then move it forward.
- `pool_pre_ping` is on for the test engine (Neon connections drop sometimes).
- Starlette prints a harmless `httpx` deprecation warning.

**Coverage** (one older run at 119 tests): 88%. Re-measure after M6. **Mutation check** (older): 7 of 8 mutations caught.

### End-to-End Verified on Production
`api/scripts/smoke_test_production.py` creates a throwaway university and founding admin, exercises the auth flow, and cleans up. It predates the student and voting flows and does not cover them. Extend it before the first real election.

### Continuous integration
- `.github/workflows/ci.yml`: job `tests` (pip install pinned requirements, throwaway JWT keys and ID-hash secret generated per run, `pytest` with `LU_TEST_AS_APP_ROLE=true`) and job `audit` (`pip-audit`, report-only).
- Only real secret: repo secret `TEST_DATABASE_URL` (must start `postgresql+psycopg://`). `DATABASE_URL` is a dummy so CI cannot reach production. A concurrency group allows one run at a time (the shared Neon test DB deadlocks otherwise).
- Do NOT set `LU_RESEND_API_KEY` in CI: its absence is "dev mode", and student import tests depend on it (a dummy key made 5 tests fail).
- The CI log prints the throwaway key values; harmless, but add masking if the repo goes public.
- Do not run pytest on the phone while CI is running (same test DB).

### Repository layout (confirm with `tree`)

```
lu-connect-voting/
  DEVELOPMENT.md      commands, resume steps, workflow
  MILESTONES.md       this file
  README.md
  api/
    app/
      main.py                    app + router registration
      core/                      config, database, security, ballot_crypto,
                                 security_headers, body_limit, web_policy,
                                 key_split, tally
      models/                    base, election, membership, student_auth, integration, voting
      schemas/                   auth, candidate, election, student, student_profile
      services/                  email, auth, election, candidate, student_auth,
                                 student_import, election_key, ballot, ballot_audit,
                                 rate_limit
      api/
        database.py              get_db
        deps.py                  get_current_member, get_current_student, require_admin
        routes/                  auth, students, student_auth, student_me, elections,
                                 candidates, voting, observer
    migrations/versions/         15 migrations (chain above)
    scripts/                     smoke_test_production.py, schema_fingerprint.py,
                                 key_ceremony.py, export_ballots.py
    tests/                       conftest.py + test files
    .env (git-ignored), .env.example, alembic.ini, pytest.ini, requirements.txt (pinned)
  database/   SQL / seed assets
  docs/       design notes
  mobile/     empty, future Expo apps
  verifier/   future ballot verification tooling
```

---

## Milestones

### Milestone 1a — Election Foundation ✅ Complete
4 tables with ON DELETE RESTRICT everywhere to protect election history.

### Milestone 1b — Membership + 15-Admin Cap ✅ Complete
3 membership tables, unique indexes, race-safe 15-admin trigger.

### Milestone 1c — RLS Hardening 🟩 Nearly complete (test DB)
Row-Level Security as defense in depth.

**Done**
- Role `lu_app` (NOSUPERUSER, NOBYPASSRLS) on the TEST DB only; grants migration `a7d2e5b8c1f4`. `GRANT lu_app TO neondb_owner` is a test-only convenience.
- `set_tenant()` plus `after_begin` hook in `app/core/database.py` (transaction-local; `SET LOCAL ROLE lu_app` when `session.info["as_app"]`). `_authenticate` calls `set_tenant()` after the JWT is verified.
- Policy `tenant_isolation` on `elections` (`b8e3f7a2c5d1`) and 12 more tables (`c9f4a8b3d6e2`).
- SECURITY DEFINER lookups with pinned `search_path`: `tenant_for_slug`, `tenant_for_election`, `tenant_for_session`, `tenant_for_token`, `tenant_for_admin_email`.
- Public routes wired: login (slug), activate (token id, in the service), consume-code (admin email; ambiguous email fails closed), refresh (session id, in the service), receipt check and observer (election id, route dependency).
- Tests: all files pass as `lu_app`; `tests/test_rls_leaks.py` covers all 13 tenant tables.
- Test DB password rotated 2026-12-05 after it appeared in a traceback.

**Remaining**
1. At deploy: create `lu_app` on production by hand BEFORE applying `a7d2e5b8c1f4`, then switch `DATABASE_URL` (migrations stay on `neondb_owner`).

### Milestone 2 — Authentication ✅ Complete
Argon2id, RS256 JWT, OTP and refresh tokens, Resend email, 4 auth endpoints, status check on every request.

### Milestone 3 — Student Import + Profiles ✅ Complete
CSV import with savepoints per row, magic-link activation and login, student profile endpoints, admin resend-activation. Limitations 16, 17 and 19 since fixed.

### Milestone 4 — Election Management APIs ✅ Complete
CRUD, backend-validated state machine, UTC storage, routes own the transaction.

### Milestone 5 — Candidate Management ✅ Complete
Add, approve, reject, withdraw, delete; frozen once voting is near.

### Milestone 6 — Secure Voting Engine 🟨 In progress (API side done)

**Built and pushed**
- Voting tables (election_keys, voter_participation, ballots), election key upload and test challenge, opening guard, date lock.
- Postgres-backed rate limiting on 4 auth routes and 2 observer routes.
- Cast encrypted vote endpoint with race-safe double-vote guard.
- DB freeze triggers for positions and candidates.
- Receipt check and public observer report.
- Full suite green in CI at 253 (`dac581a`).
- Ballot box sealing (migration `d1e5a9c3b7f4`, `tests/test_ballot_seal.py`) merged into `main` (`c7a81d1`); seal guard (RLS check, hand-set flag cannot open deletes) and extra seal tests in `33382de`.
- Trustee ceremony, 2-of-3 pair-method splitting, ballot export and counting scripts with tests (`33382de`).

**Remaining**
1. Confirm CI on `33382de` and record the count.
2. Limitation 27: sealing is in `main` (partial fix); security review still needed.
3. Trustee signatures are done and tested; a rehearsal of the full ceremony on the real offline machine is still to do. The server still does not store or publish the signatures.
4. Independent review of `ballot_crypto.py`, `key_split.py`, `tally.py` and the sealing trigger.
5. Deploy prep (see "Before deploy").
6. Extend the production smoke test to the student and voting flow.

**2026-12-06 closing batch for M6 (separate commits, CI to confirm):**
- Admin one-time code: row lock, so a code works once even when used twice at the same time.
- `LU_ENV=production` startup guard (`app/core/prod_guard.py`): refuses to boot without valid JWT keys, ID-hash secret (32+), Resend key and a real sender; with docs on, DEBUG on or rate limits off. `/students/import` never returns tokens in production. Any other `LU_ENV` value stops startup.
- Candidate `photo_url` must be https.
- Trustee signing keys (`ceremony`, `trustee_signing_keys`) go on file with the election key and lock with it. Two different trustees must sign the key fingerprint (`key_ceremony.py sign --kind key`) before voting can open. Signatures are tied to the fingerprint signed, so a replaced key needs new signatures.
- `POST /elections/{id}/signatures` (founding admin) verifies and stores key and close signatures; `trustee_signatures` is append-only with RLS. `GET /elections/{id}/key` is public from `scheduled`; the observer report now carries the keys and signatures so observers can verify them.
- Migration b3d7a1f5c9e2 (apply to the production DB at deploy, then re-run `schema_fingerprint.py`).
- Still open for M6: independent review (25), client-side sealing (29), a rehearsal of the full ceremony on a throwaway election.

### Milestone 7 — Results & Auditing ⬜ Not Started
Secure tallying, verification, append-only audit log table (DB triggers blocking edits and deletes), certification. Overlaps with the trustee counting scripts. Candidate snapshot at voting-open moves here.

### Milestone 8 — Mobile Apps ⬜ Not Started
Expo apps for student and admin, sharing a design system and one API client package. Design direction is recorded below. Backend gaps found earlier (a student-facing election list, and a way to see whether the student has voted) are written in the pending batch: `/students/me/elections`.

### Milestone 9 — LU INFINIT Owner Platform ⬜ Not Started
Web dashboard first (tables, filters, big screens), mobile companion later.
- University registry (register, suspend, rename, slug, plan).
- Founding admin codes (replaces the "not yet built" mechanism).
- Cross-university election health and scheduling WITHOUT access to ballots, keys or results.
- Billing: plans, monthly/yearly prices per plan, per-university overrides, versioned prices, billing state `trial / active / grace / unpaid`, audit of price changes. See Parked Plans.
- Own login with required 2FA and a separate token audience.

### Milestone 10 — Production Prep ⬜ Not Started
Security audit and penetration test, load testing, backups with a tested restore, monitoring, refresh token rotation, proper IP+email rate limiting, an email queue, TOTP/passkey 2FA, least-privilege DB role, incident runbook, legal review.

---

## Bugs Found During Development (and fixed)

**M2 (found by tests)**
1. `_verify_otp_for_member` ordering was non-deterministic; now orders by expires_at DESC.
2. `get_db` committed after the yield, which FastAPI 0.165 never runs; every write was lost. Routes now own commit/rollback.
3. `revoke_all_sessions` could violate `ck_session_expiry_after_creation`; now `created_at + 1 microsecond`.
4. `revoke-all` route broken by the same get_db issue.

**Found by code review during M3-finish**
5. Student import rollback discarded good rows (fixed with a savepoint per row).
6. Case-variant duplicate emails (lowercase before the check).
7. Pending student could consume a login token.
8. Token reissue could violate `ck_student_token_expiry` under clock skew.
9. Concurrent token use (fixed with a row lock; no concurrency test).
10. Student auth dependency was never committed until 1bc06b6.

**M6**
11. **Double vote returned 201.** The first participation guard trusted `rowcount` after `ON CONFLICT DO NOTHING`; a second vote by the same student succeeded. Fixed by using `RETURNING` on the core table and treating "no row" as already voted; the concurrent double-vote test passes. The exact cause of the `rowcount` behavior was not confirmed.
12. Five older tests failed after the freeze triggers because their helpers inserted positions into a `scheduled` election. Test setup was fixed; product code was correct.

The lesson: write tests before declaring a milestone complete, run the FULL suite (the freeze broke tests in files we had not touched), and check `git status` is clean.

---

## Known Limitations (documented, not bugs)

1. **Access token revocation gap:** valid up to 15 min after revocation; mitigated by the status check on every request.
2. **No refresh token rotation:** deferred to M10 (add reuse detection).
3. **No device-trust challenge.** Students: latest login wins (2026-12-04); a replaced session triggers an email (efc1ade). Admins can still hold several sessions.
4. **No audit log table:** actions go to stdout. Full audit table is M7.
5. **Same email at multiple universities (admins):** `/auth/consume-code` looks up by email only. Fix: add university_slug to the request. Since 2026-12-05 consume-code resolves the tenant by email (tenant_for_admin_email); an admin at 2+ universities now fails closed.
6. ~~No RLS yet~~ - RLS is in place on the test DB (M1c); production is pending deploy.
9. ~~Election can open with zero approved candidates~~ — fixed in M6 (opening guard).
13. **No index on student_import_batches.uploaded_by.** Minor.
14. **Admin and student JWTs share an audience.** A third role needs an audience-per-role scheme (LU INFINIT owner will need its own).
16. ~~ID hash cannot detect duplicates~~ — fixed (HMAC with `LU_ID_HASH_SECRET`).
17. ~~Token consumption scans all tokens~~ — fixed (token carries its row id; older links stop working).
18. **Login timing leak.** Rate limiting added in M6; the timing difference between existing and unknown accounts remains. Proper fix is M10.
20. **Emails sent from in-process background tasks:** lost on restart, no retry. Proper queue in M10.
21. **Per-IP rate limits and shared campus Wi-Fi:** many students behind one IP can lock each other out (login is 5 per 10 min). Key on IP plus email, or loosen. Also needs `--proxy-headers` on Render so the limit sees the real client IP.
22. **Insertion-order correlation (partly fixed by sealing at close; still true while voting is open and in backups/WAL):** someone with raw database access could match `voter_participation` rows to `ballots` by insertion order. Options: shuffled export for counting, or separate transactions.
23. ~~Admins can close voting early~~ — fixed 2026-12-04 (app check and trigger).
24. **Observer fingerprint trusts the server** (mostly fixed 2026-12-06: the count needs signatures from 2 trustees, and the server now verifies, stores and publishes them with the observer report, b3d7a1f5c9e2). Still true: trustees must check the published signatures and keys match their own files, and observers should record the fingerprint at close. The tally script checks the ballots against a fingerprint the operator passes in, so observers must record it at close.
25. **`ballot_crypto.py`, `key_split.py` and `tally.py` have had no independent review.** Non-negotiable before real elections.
28. **Ceremony weak points:** the private key lives in memory on the counting machine; trustee share files are plain text; the pair method gives each trustee two pieces and has no verifiable secret sharing (a trustee can hand over a wrong piece; it is caught, but not attributed to a trustee).
29. **The server seals ballots, so it sees each vote in plaintext for a moment.** `cast_vote` receives the choices over TLS and encrypts them with the election key; the server never holds a private key, but a compromised or dishonest server could record vote + voter at that moment. The honest claim is "the database cannot be read", not "the server never sees votes". Real fix: seal on the student's phone (M8) with the key and fingerprint from `GET /elections/{id}/key`, the server then storing opaque ciphertext. That needs the tally to count garbage ballots as spoiled instead of stopping, and a ballot format fixed in the app. Do this before real elections.
30. **Trustee keys are only as good as the ceremony.** The founding admin uploads the election key and the trustee signing keys. Two trustees now have to sign the key fingerprint before voting opens, and the keys are public from `scheduled`, so a swapped key is caught only if trustees actually compare the published key and fingerprint with their own files. This is process, not code.
31. **Admins are the root of voter eligibility.** The student import decides who can vote; there is no audit log yet (M7), so a dishonest admin could import fake voters. Publish import counts next to participation counts.
32. **Import cost:** about 2-3 Argon2 hashes per student in one request. High-entropy tokens could use HMAC-SHA256 instead, and the import needs a row cap, before importing thousands of students.
26. **Fixed-window rate limits** allow a short burst across a window boundary. Acceptable for now.
27. **Voter-ballot link (confirmed 2026-12-04, test DB):** voter_participation and ballots share xmin while voting is open. Partly fixed by sealing at close (d1e5a9c3b7f4, merged, with a guard against RLS silently matching nothing), which also removes insertion order from the live tables (limitation 22). Still exposed: database reads during voting, WAL, backups and point-in-time history, dead row versions until `VACUUM voter_participation, ballots`, and the time between `ends_at` and an admin closing. Needs security review before any real election.

(Items 7, 8, 10, 11, 12, 15 and 19 were closed earlier; numbers are kept so references stay valid.)

---

## Important Decisions Recorded

### Technology
- Backend: Python 3.12, FastAPI, SQLAlchemy 2.x (sync), Alembic, Pydantic v2, psycopg v3. Neon PostgreSQL, one project per environment, multi-tenant by university_id. Custom auth (PyJWT + RS256, Argon2id). Resend email. Render hosting.
- Frontend: React Native / Expo for mobile; LU INFINIT owner platform as a web dashboard.
- LU Connect (the social app) rewrite: Python/FastAPI, not Node, to reuse auth, Neon and Render; add Node only if chat/calls need a realtime service. Migrate from Supabase in pieces (auth, then storage, then chat, then feeds), running side by side.

### Explicitly rejected
- Supabase (for this project), Better Auth, per-university databases, Duo (cost per user, third-party dependency in login), SMS codes (cost, SIM-swap), Sign in with Google (not 2FA; students may lack Google accounts).

### Design choices
- Admin tokens: 30-day rolling refresh. Founding admin cannot self-revoke; goes through LU INFINIT (M9). Founding admin codes issued only by LU INFINIT.
- Admin 15-cap enforced by DB trigger.
- Student auth: CSV import + magic link. No self-registration.
- One session per student: access tokens carry the session id, checked on every student request.
- Students may edit only `course` and `profile_picture_url`.
- Rate limiting is Postgres-backed (database time, shared across instances) rather than in-memory.
- Content freeze starts at `scheduled` (option (a)); an admin who needs a fix moves the election back to `nominations`.
- Observer data is public only after the election closes, to avoid leaking turnout during voting.
- The platform owner can never read ballots, hold election keys, or edit results.

### Security posture
- Secrets in `.env` (git-ignored) and Render env vars; PEM keys git-ignored; LU_ prefix on platform secrets.
- No plaintext secrets logged in production. Test suite refuses to run if TEST_DATABASE_URL == DATABASE_URL.
- Production DB password rotated 2026-12-04 after an inadvertent terminal exposure; not recorded in any repo file.

---

## Open Decisions (need the owner's answer)

**Decided 2026-12-04 (item 1, early close):** no early stop. Voting runs to `ends_at`; if something serious happens, do not certify and re-conduct the election.

**Decided 2026-12-04 (item 2):** latest login wins, students only.

1. **Admin early-close** (`voting -> closed/archived` before `ends_at`):
   (a) block until `ends_at` passes (database time); (b) only the founding admin may stop early, with an audit row; (c) leave as is. **Recommendation: (b)** (needs a small migration and an audit table).
2. **One session per account:** adopt "latest login wins": activation or login revokes the student's other sessions, the access token carries a session id that is checked on every request, and the old device gets an email. Not a substitute for the double-vote guard.
3. **Key splitting (2 of 3):** implemented as (a), the pair method, in `33382de` (no new library). Treated as the working choice; the reviewer may still prefer (b) Shamir secret sharing with a well-vetted tool.
4. **Fonts for the apps:** keep the handwriting font for headings only, and a clean font (Inter or system) for ballots, receipts and results?

---

## Parked Plans (later, in rough order)

### Security roadmap
- Before deploy: HTTPS + HSTS, strict CORS, security headers, request size limits, API docs off in production, least-privilege DB role (no DDL; `ballots` insert/select only; migrations under a separate role), Neon backups with a tested restore, `pip-audit`, secret scanning, CI that runs tests, Sentry with no tokens/emails/ballots in logs, Cloudflare in front.
- Accounts: refresh token rotation with reuse detection; TOTP 2FA (free, `pyotp`, recovery codes hashed) required for LU INFINIT and founding admins and before sub-admins open or close elections; optional for students; passkeys (`py_webauthn`) for LU INFINIT and founding admins; session list with revoke; sensitive actions need confirmation; server-side enforcement (403 until 2FA is set up).
- Voting integrity: crypto review, trustee ceremony, decorrelate insertion order, audit log with append-only triggers.
- Mobile: tokens in Keychain/Keystore, screenshot blocking on the ballot screen, server-enforced minimum app version, no secrets in the bundle.
- Later: RLS (M1c), penetration test, load test, incident runbook, key rotation drills.

### Premium plans and billing (M9)
- Plans per university, monthly or yearly, prices set in LU INFINIT with per-university overrides; Kenyan payments via M-Pesa (Daraja) plus bank/invoice; first version can be manual "mark as paid".
- Billing state `trial / active / grace / unpaid` stored in the database and enforced by the API at `->scheduled` and `->voting` transitions and at vote casting.
- **Never lock an election already in `voting`.** Payment must be settled before `scheduled`; lapsed payment blocks new elections only. Grace period with warnings. Prices are versioned; every billing change is audited.
- Admin app Premium page: monthly/yearly toggle with a "Save X%" tag, plan sections, current plan marked, recommended plan highlighted in green, billing status and invoice history. Unpaid universities can log in and view data but cannot open elections.

### Making the repository public (not done)
- Scan history for secrets (`gitleaks` or `git log -p` grep) and rotate anything found; confirm `git ls-files` has no `.env` or `.pem`.
- Mask the throwaway key values that CI prints; require approval for fork pull-request workflows; keep `TEST_DATABASE_URL` private.
- Trim this file first: Neon endpoint names, role setup and the list of known weaknesses.
- After switching visibility: secret scanning, push protection, Dependabot alerts.

### Face verification (optional per university)
- Reference photo must be admin-controlled (CSV or registrar), not the student-editable profile picture.
- Biometric data is sensitive under Kenya's Data Protection Act: explicit consent, impact assessment, possible ODPC registration; check with a lawyer first.
- Needs liveness detection and a manual-approval fallback; store only pass/fail, no images, and keep it out of the vote transaction to protect ballot secrecy.
- Rollout: at activation, then at voting-session start, then right before voting.

---

## Design Direction (M8 and LU INFINIT)

**Palette** (pure black dominant, white for contrast, green sparingly)
- Background `#000000`; surfaces `#0A0A0A` and `#141414`; borders `#262626`.
- Text `#FFFFFF`, muted `#A3A3A3`. Green `#22C55E` (text on green `#000000`).
- Light theme (optional): background `#FFFFFF`, text `#000000`, borders `#E5E5E5`, green `#15803D`.
- Status: error `#EF4444` (red is for errors and destructive actions only), warning `#F59E0B`.
- Green stays under about 10% of a screen: primary buttons, selected candidate, active tab, vote-confirmed state. Layers are separated by borders, not shadows.

**Style: "cardless"** (from the LU Connect screenshots)
- Pure black, hairline dividers, full-width rows instead of boxes; small muted section labels, white titles, dim subtitles.
- Vertical timeline with circle nodes for status (used for election status: green done, white current, gray upcoming).
- Underlined tabs, bottom sheets on `#0A0A0A` with one full-width primary button, pill buttons.
- Keep out: gold/premium styling, glow logos, call and ringtone screens, rounded gray cards.
- Primary button green with black text; secondary is a white outline on black.

**Build order**
1. Shared design system and one API client package (monorepo).
2. LU INFINIT core as a web dashboard (university registry, founding admin codes).
3. Student app (login, election list, ballot, receipt).
4. Admin app (import students, elections, candidates, key ceremony status, Premium page).
5. LU INFINIT grows (monitoring, audit, billing).
6. LU Connect rewrite as a separate track.

Old LU Vote and LU Connect screens were reviewed for flow and layout only; a screen map (keep / redesign / drop, each mapped to an endpoint) is still to be written when M8 starts.

---

## Before deploy (checklist)

- Run `VACUUM voter_participation, ballots;` after closing each election.
- Apply migrations to production in order: `b7c1e4a9d2f0`, `c2d9f6a1b8e3`, `d4a8b2c6e1f7`, `e5b9c3d7f2a8`, `f6a1c4d8b2e9`, `a7d2e5b8c1f4`, `b8e3f7a2c5d1`, `c9f4a8b3d6e2`, `d1e5a9c3b7f4`, `a4f7c1d9e3b6`. Review each first; re-run `alembic current` after.
- Set `LU_ID_HASH_SECRET` on Render and back it up somewhere safe (losing it breaks duplicate detection for imported students).
- Create the `lu_app` role on production by hand with psql (NOSUPERUSER NOBYPASSRLS, password generated locally, never pasted anywhere) BEFORE applying a7d2e5b8c1f4, then switch the Render `DATABASE_URL` to `lu_app`. Migrations keep running as `neondb_owner`.
- Run uvicorn with `--proxy-headers` on Render so rate limits see real client IPs.
- Leave `LU_ENABLE_API_DOCS` unset on Render; set `LU_CORS_ORIGINS` to the web app addresses once they exist.
- Keep `LU_RATE_LIMIT_ENABLED` unset or `true` in production.
- After the migrations, run `python scripts/schema_fingerprint.py DATABASE_URL` and the same for `TEST_DATABASE_URL` from `api/`, then `diff` them: the output must be empty. Also compare the `lu_app` grants by hand (the script does not cover roles).
- Run the production smoke test, extended to the student and voting flow.
- Independent security review of `ballot_crypto.py`, `key_split.py`, `tally.py` and the sealing trigger.
- Run a full ceremony rehearsal offline: `generate`, upload the public key, vote on a test election, close it, `export_ballots.py`, `tally` with two trustees' files, and compare against the observer report.

---

## How to Resume

Exact commands are in DEVELOPMENT.md. In outline:

1. Work in Android + Termux; enter Ubuntu via proot-distro. Run git in Termux, and python/pytest/alembic in Ubuntu with the venv active.
2. Run the full test suite (not just new tests) and confirm it matches the latest CI count above.
3. Run the production-safe smoke test after any schema or auth change.
4. Check `alembic current` / `alembic history` against the migration chain above (production is behind the test DB on purpose until deploy).
5. Work from main, commit atomically, push to origin/main.

If `from app...` imports fail with ModuleNotFoundError, you are either not in Ubuntu or the venv is not active.

### Development workflow
1. Plan the milestone in prose and review before code.
2. Implement in small steps, verifying each.
3. Write tests before declaring complete.
4. Run the full suite before commit.
5. Run the smoke test after any schema or auth change.
6. Commit atomically with descriptive messages; push to GitHub.

### Things to NOT do
- Never edit a migration that has been applied anywhere (test DB included). Add a new one: alembic will not re-run an applied revision, so the edit silently never reaches that database.
- Never commit `.env` or `*.pem` files.
- Never print secret values in the terminal or in a chat.
- Never run tests against production (TEST_DATABASE_URL must differ).
- Never create a new Alembic migration without reviewing it first.
- Never skip the pre-commit git check-ignore on secrets.
- Never change requirements.txt without re-running tests.
- Never paste connection strings with passwords into any chat, log, or document.
- Never apply migrations to production by hand outside the deploy checklist.

---

## NEXT (in order)

**Handoff 2026-12-06**
- `main` CI is green at 304 passed. Nothing deployed to production; on the phone run pytest one file at a time, never while CI runs.
- The production smoke test is NOT extended to voting on purpose: votes cannot be cleaned up (append-only triggers, RESTRICT keys), so a voting smoke test must run against a throwaway database, never production.
- The CI log prints the throwaway JWT keys and ID-hash secret (visible in screenshots too). Harmless, but mask them before the repo goes public.

1. Store and publish trustee signatures with the observer report (limitation 24).
2. Full ceremony rehearsal on a throwaway database: generate, vote, close, export, sign, count.
3. Independent security review: `ballot_crypto.py`, `key_split.py`, `signing.py`, `tally.py`, limitation 27, the sealing trigger.
4. TOTP 2FA; deploy prep; decide on making the repo public (Parked Plans).
