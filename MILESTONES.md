# LU-CONNECT-VOTING — Milestone Record

**Repository:** https://github.com/InfinitSAM99/lu-connect-voting
**Owner:** InfinitSAM99 (LU INFINIT)
**Last updated:** 2026-12-04 (after resend-activation)

This file is the single source of truth for what has been built, what was decided, what is pending, and why. Update it at the end of every milestone. Do not let it go stale. Commands live in DEVELOPMENT.md, not here.

---

## Current State (as of 2026-12-04)

### Infrastructure
- **Production database:** Neon PostgreSQL, project `ep-curly-band-bdev52ij-pooler` (neondb), revision `5dbf6ead3d27` per `alembic current`.
- **Test database:** Neon PostgreSQL, isolated project `ep-mute-pond-be84y6c5-pooler` (neondb), revision `5dbf6ead3d27`.
- **Backend host:** Render — configured, not yet deployed.
- **Repo:** single `main` branch, all work pushed.
- **Runtime environment:** Android + Termux + `proot-distro` Ubuntu, Python 3.12, venv at `api/.venv`.
- **Stack:** Python 3.12, FastAPI, SQLAlchemy 2.x (sync), Alembic, Pydantic v2, psycopg v3, Neon PostgreSQL, Resend (email), Render (deploy target).

### Verification provenance
- **Test DB:** 11 tables; all constraints, indexes and triggers verified at revision `5dbf6ead3d27` on 2026-12-04.
- **Production DB:** at revision `5dbf6ead3d27` per `alembic current`; constraint-level re-inspection was not performed this session.

### Database Schema

**11 tables** (10 application tables + `alembic_version`):
`universities`, `elections`, `election_positions`, `candidates`, `university_members`, `admin_invitation_codes`, `admin_sessions`, `university_api_keys`, `student_import_batches`, `student_auth_tokens`, `alembic_version`.

**Migration chain** (linear, head = `5dbf6ead3d27`):

```
<base>
  -> 422a2288dc21  create election foundation with restrict deletes
  -> a2605fff22ff  create membership tables
  -> 7567fe78e6ac  add 15 admin limit trigger
  -> 8a5880b2fa5d  add student imports api keys and id_number update
  -> 5dbf6ead3d27  add student auth tokens
```

#### universities
- id (UUID PK), name, slug (unique), country, created_at.
- Multi-tenant root.

#### elections
- id, university_id FK -> universities.id ON DELETE RESTRICT.
- name, description, status (String(20), CHECK in: draft/nominations/scheduled/voting/closed/certified/archived).
- starts_at, ends_at — both nullable; CHECK `ends_at IS NULL OR starts_at IS NULL OR ends_at > starts_at`.
- created_at.

#### election_positions
- id, election_id FK -> elections.id ON DELETE RESTRICT.
- title, description, display_order, candidate_slots (default 20), is_required, created_at.
- UNIQUE (election_id, title) as `uq_position_title_per_election`.
- CHECK display_order > 0, candidate_slots >= 1.

#### candidates
- id, position_id FK -> election_positions.id ON DELETE RESTRICT.
- candidate_number, full_name, manifesto, photo_url.
- status (CHECK in: pending/approved/rejected/withdrawn), created_at.
- UNIQUE (position_id, candidate_number) as `uq_candidate_number_per_position`.
- CHECK candidate_number > 0.

#### university_members
- id, university_id FK -> universities.id ON DELETE RESTRICT.
- email, full_name, role (CHECK: admin/student), status (CHECK: pending/active/revoked), is_founding_admin.
- Student-only fields (nullable, enforced by CHECK): id_number_hash (hashed, plaintext never stored), admission_number, course, profile_picture_url.
- created_at, updated_at.
- Constraints:
  - `uq_member_university_email` UNIQUE (university_id, email).
  - `uq_member_university_admission_number` UNIQUE partial (university_id, admission_number) WHERE admission_number IS NOT NULL.
  - `uq_member_university_id_number_hash` UNIQUE partial (university_id, id_number_hash) WHERE id_number_hash IS NOT NULL.
  - `uq_member_university_founding_admin` UNIQUE partial (university_id) WHERE is_founding_admin = true.
  - `ck_member_role`, `ck_member_status`, `ck_member_founding_admin_is_admin`, `ck_member_student_fields_only_for_students`, `ck_member_student_admission_required`.

#### admin_invitation_codes
- id, member_id FK -> university_members.id ON DELETE CASCADE.
- code_hash (Argon2id of raw code), expires_at, consumed_at, created_at.
- CHECK expires_at > created_at (`ck_code_expiry_after_creation`).
- Index `ix_code_member_unconsumed` on (member_id, consumed_at).

#### admin_sessions
- id, member_id FK -> university_members.id ON DELETE CASCADE.
- token_hash (unique, Argon2id of prefixed refresh token), device_label, created_at, last_used_at, expires_at.
- CHECK expires_at > created_at (`ck_session_expiry_after_creation`).
- Index `ix_session_member_expires` on (member_id, expires_at).
- Also used for student refresh tokens (the student magic-link flow reuses this table).

#### university_api_keys (added 8a5880b2fa5d)
- id, university_id FK -> universities.id ON DELETE RESTRICT.
- name, key_hash, created_at, revoked_at.
- Index `ix_university_api_keys_university_id`.

#### student_import_batches (added 8a5880b2fa5d)
- id, university_id FK -> universities.id ON DELETE RESTRICT.
- uploaded_by FK -> university_members.id ON DELETE RESTRICT.
- filename, total_rows, success_count, error_count, created_at.
- Index `ix_student_import_batches_university_id`. No index on uploaded_by alone (known limitation 13).

#### student_auth_tokens (added 5dbf6ead3d27)
- id, member_id FK -> university_members.id ON DELETE CASCADE.
- token_hash (Argon2id), purpose (CHECK: activation/login), expires_at, consumed_at, created_at.
- CHECK expires_at > created_at (`ck_student_token_expiry`).
- Index `ix_student_token_member_purpose` on (member_id, purpose).

### Database Trigger

`trg_enforce_university_admin_limit` (BEFORE INSERT OR UPDATE OF role, status, university_id ON university_members)
- Enforces a 15-admin cap per university.
- Uses `pg_advisory_xact_lock(hashtext(university_id::text))` to serialize concurrent admin inserts per university (race-safe).
- Counts only role='admin' AND status IN ('pending','active'); revoked admins do not occupy a seat.
- Raises ERRCODE 23514 on violation.
- Created by migration 7567fe78e6ac. Verified present on the test DB.

### API Endpoints

All error responses use structured `{"error": "...", "message": "..."}` bodies.

**Authentication (/auth)**

| Endpoint | Auth | Purpose |
|---|---|---|
| POST /auth/consume-code | public | exchange one-time code for tokens |
| POST /auth/refresh | public | exchange refresh token for new access token |
| POST /auth/issue-code | bearer (founding admin) | invite a sub-admin |
| POST /auth/revoke-all | bearer (founding admin) | revoke another admin |

**Student authentication (/auth/student)**

| Endpoint | Auth | Purpose |
|---|---|---|
| POST /auth/student/activate | public (magic-link token) | consume an activation or login token, mint JWTs; activation flips pending -> active |
| POST /auth/student/login | public | request a new login link by `{email, university_slug}`; always the same 200 response; link only sent to an active student; 60 s cooldown |

**Student management (/students)**

| Endpoint | Auth | Purpose |
|---|---|---|
| POST /students/import | bearer (admin) | upload CSV, create pending students, queue activation emails after commit, return summary (+ plaintext tokens in dev mode only) |
| POST /students/{member_id}/resend-activation | bearer (admin) | new activation token and email for a pending student of own university; 404, 409 not_pending, 502 email_failed |
| GET /students/me | bearer (student) | the caller's own profile (never includes id_number_hash) |
| PATCH /students/me | bearer (student) | update `course` and/or `profile_picture_url` only; other fields 422, empty body 400 |

**Elections (/elections)**

| Endpoint | Auth | Purpose |
|---|---|---|
| POST /elections | bearer (admin) | create election |
| GET /elections | bearer (admin) | list elections for caller's university |
| GET /elections/{id} | bearer (admin) | election detail with positions |
| POST /elections/{id}/positions | bearer (admin) | add position to draft election |
| PATCH /elections/{id}/status | bearer (admin) | transition status |

**Candidates (/candidates)**

| Endpoint | Auth | Purpose |
|---|---|---|
| POST /candidates/elections/{eid}/positions/{pid} | bearer (admin) | add candidate |
| GET /candidates/elections/{eid}/positions/{pid} | bearer (admin) | list candidates |
| PATCH /candidates/elections/{eid}/positions/{pid}/{cid}/status | bearer (admin) | transition candidate status |
| DELETE /candidates/elections/{eid}/positions/{pid}/{cid} | bearer (admin) | delete pending/rejected candidate |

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

Guard: ->scheduled and ->voting require both starts_at and ends_at set.

Candidate status (`candidate_service.VALID_CANDIDATE_TRANSITIONS`):

```
pending   -> approved | rejected
approved  -> withdrawn
rejected  -> (terminal)
withdrawn -> (terminal)
```

Guard: candidate mutations are only allowed while the election is draft or nominations (`MUTABLE_ELECTION_STATES`).

### Cryptographic Design

- Hashing: Argon2id (m=19456, t=2, p=1 — OWASP 2024 parameters).
- JWT: RS256, iss=lu-infinit, aud=lu-connect-voting-admin.
- Access token TTL: 15 min. Refresh token TTL: 30 days (rolling on use).
- Admin OTP (sub-admin): 10 min TTL, single-use, format LU-XXXX-XXXX.
- Admin OTP (founding): 30 min TTL, single-use.
- Student activation token: 7-day TTL, single-use, prefix `lu_activate_`; emailed to each student after a CSV import.
- Student login token: 30-min TTL, single-use, requested through POST /auth/student/login (60 s cooldown per student). Uses the same generator and `lu_activate_` prefix as activation tokens. Consumed at /auth/student/activate, row-locked so it cannot be used twice concurrently.
- Refresh token format: `lu_rt_<43-char-urlsafe>`.
- Keys: RS256 PEM in `.env` as `LU_JWT_PRIVATE_KEY_PEM` / `LU_JWT_PUBLIC_KEY_PEM`.
- Audience sharing: admin and student tokens share one audience. Role is the only discriminator, checked at the dependency layer (`get_current_member` requires role='admin').
- Rotation: generate a new keypair, deploy alongside the old, wait 15 min, remove the old.

### Test Coverage

**Last full-suite run: 149 passed** (2026-12-04, about 19.5 min, Termux to Neon).

| File | Tests |
|---|---|
| test_security.py | 22 |
| test_auth_edge_cases.py | 20 |
| test_auth_endpoints.py | 17 |
| test_student_profile.py | 17 |
| test_candidates.py | 15 |
| test_elections.py | 11 |
| test_otp_lifecycle.py | 11 |
| test_student_login.py | 11 |
| test_resend_activation.py | 10 |
| test_student_import.py | 9 |
| test_m3_hardening.py | 4 |
| test_import_emails.py | 2 |

**Coverage** (pytest-cov, one run at 119 tests; the tool is installed in the venv but deliberately not in requirements.txt): 88% overall. The lowest files at that time were email_service.py (43%, since covered by test_auth_edge_cases.py), database wiring, and unhappy-path error branches in the M2/M4/M5 routes.

**Mutation check** (deliberately breaking one line at a time to see whether tests fail): 7 of 8 mutations were caught. The survivor changed the login route's status filter; it is a redundant guard, since `issue_login_token` also refuses non-active students and has its own service-level tests.

### End-to-End Verified on Production

`api/scripts/smoke_test_production.py` creates a throwaway university and founding admin, exercises the full auth flow, and cleans up. Last recorded run: all 8 steps passed, cleanup succeeded. It predates the student flow and does not cover it.

### Repository layout

Based on the last recorded layout plus files known to exist since; confirm with `tree` and correct if it has drifted.

```
lu-connect-voting/
  DEVELOPMENT.md      commands, resume steps, workflow
  MILESTONES.md       this file
  README.md
  api/
    app/
      main.py                    app + router registration
      core/                      config.py, database.py, security.py
      models/                    base.py, election.py, membership.py (+ student auth/import models)
      schemas/                   auth.py, candidate.py, election.py, student.py, student_profile.py
      services/                  email, auth, election, candidate,
                                 student_auth_service, student_import_service
      api/
        database.py              get_db
        deps.py                  get_current_member, require_admin, CurrentMember
        routes/                  auth, students, student_auth, student_me, elections, candidates
    migrations/versions/         5 migrations (see chain above)
    scripts/smoke_test_production.py
    tests/                       conftest.py + 12 test files
    .env (git-ignored), .env.example, alembic.ini, pytest.ini, requirements.txt (pinned)
  database/   SQL / seed assets
  docs/       design notes
  mobile/     empty, future Expo apps
  verifier/   future ballot verification tooling
```

---

## Milestones

### Milestone 1a — Election Foundation ✅ Complete
- 4 tables: universities, elections, election_positions, candidates.
- All FKs use ON DELETE RESTRICT to protect election history.
- Migration 422a2288dc21 applied to production.
- Verified: 3 RESTRICT FKs + constraints + indexes on a real DB.

### Milestone 1b — Membership + 15-Admin Cap ✅ Complete
- 3 tables: university_members, admin_invitation_codes, admin_sessions.
- Unique indexes enforcing: one email per university, one id_number_hash per university, one admission_number per university, one founding admin per university.
- DB trigger with advisory lock: 15-admin cap, race-safe.
- Migrations a2605fff22ff + 7567fe78e6ac applied to production.
- Verified: 15 admins pass, 16th blocked, cross-university independence, revoke frees a seat, second founding admin blocked, duplicate student id_number blocked.

### Milestone 1c — RLS Hardening ⬜ Deferred
- PostgreSQL Row-Level Security as a defense-in-depth layer.
- Deferred deliberately until the app layer (including M6) is stable.

### Milestone 2 — Authentication ✅ Complete
- Cryptographic core: Argon2id, RS256 JWT, OTP/refresh token generators.
- Email service (Resend) with dev-mode fallback.
- 4 auth endpoints, all error-mapped.
- `get_current_member` dependency with a status check on every request.
- 50 tests at milestone close.
- 4 production bugs caught by tests (see "Bugs Found").
- Real RS256 keypair generated, keyed into `.env`.
- Production smoke test verified end-to-end.

### Milestone 3 — Student Import + Profiles ✅ Complete

Student auth design: CSV import + magic-link activation (chosen over OCR + secondary factor).

**Built:**
- **CSV import** (`POST /students/import`): header and row validation, id_number hashing, per-row error reporting, batch recording. Each row inserts inside a savepoint, so one bad row never discards earlier good rows. Duplicate checks are case-insensitive on email.
- **Activation emails:** queued after the import commits and sent in the background; one failed email does not fail the rest. With no Resend key (dev mode) tokens are returned in the response instead.
- **Magic-link consumption** (`POST /auth/student/activate`): accepts activation and login tokens. The token row is locked while consumed. Pending students cannot use login tokens.
- **Login link request** (`POST /auth/student/login`): body `{email, university_slug}`; same 200 response on every path; link only emailed to an active student; 60 s cooldown; if the email fails the token is discarded.
- **`get_current_student`** dependency (shared `_authenticate` helper with the admin dependency; role read from the DB row).
- **Profile endpoints** (`GET`/`PATCH /students/me`): only `course` and `profile_picture_url` are editable; picture must be an https URL of at most 500 characters; any other field is rejected with 422.
- **Email:** `send_student_magic_link`; setting `LU_STUDENT_LINK_BASE_URL` (if empty, the email shows the raw token).
- **54 tests added** across five files (see Test Coverage).

**Deliberately not built:**
- Profile picture upload (needs file storage; URL only for now).

**Carried forward:** limitations 16, 17, 18 and 20.

**Added after close:** admin resend-activation endpoint (commit 2395191, closes limitation 19).

### Milestone 4 — Election Management APIs ✅ Complete
- CRUD for elections and positions.
- Status state machine with valid transitions, backend-validated.
- Date validation, UTC storage.
- Routes own the transaction boundary (fix for the FastAPI 0.165 `get_db` bug).
- 11 tests.

### Milestone 5 — Candidate Management ✅ Complete
- Service (add/list/update-status/delete) and admin-only, tenant-scoped routes; router registered in main.py.
- Registration, approval, rejection, withdrawal.
- Candidate list frozen once voting opens (enforced via `MUTABLE_ELECTION_STATES = {"draft", "nominations"}`).
- 15 tests. Commit 6147f33 pushed.

### Milestone 6 — Secure Voting Engine ⬜ Planned, Not Started

Scope (pending final approval at M6 planning):
- Eligibility verification: student is active, election is in voting, within the date window.
- Anonymous ballot casting: ballot rows decoupled from voter identity.
- Duplicate-vote prevention: token consumption + UNIQUE constraint, race-safe.
- No cryptographic ballot secrecy in M6 (ElectionGuard / homomorphic encryption deferred; see Decision Log).

Dependencies identified:
- `get_current_student` exists (added in M3, in `api/app/api/deps.py`); M6 routes can use it directly.
- New tables required: voter_tokens, votes. Not yet designed at migration level.

**Decision Log (pending, deferred to M6 planning):**
1. Crypto option: plaintext votes with anonymous voter tokens (fastest, no cryptographic secrecy) vs ElectionGuard homomorphic (correct, large effort) vs encrypt-at-rest only. Recommendation on file: plaintext + anonymous tokens, ElectionGuard explicitly deferred.
2. Eligibility scope: all positions in the election vs position-specific eligibility (year/faculty). Recommendation on file: all positions.
3. Freeze list: explicit immutable candidate snapshot at voting-open vs current status-gating. Recommendation on file: status-gating is enough for M6; snapshot moves to M7 with the audit trail.
4. Pre-flight on the ->voting transition: add a candidate-existence check to `election_service.update_election_status` (changes M5 behavior) vs leave and document. Recommendation on file: add the check.

### Milestone 7 — Results & Auditing ⬜ Not Started
- Secure tallying, verification, audit trail, certification.

### Milestone 8 — Mobile Apps ⬜ Not Started
- React Native / Expo admin app and student app.
- Old lu-voting project to be inspected for UI inspiration.

### Milestone 9 — LU INFINIT Owner Platform ⬜ Not Started
- University registration by LU INFINIT, founding admin assignment, global scheduling, multi-university monitoring.

### Milestone 10 — Production Prep ⬜ Not Started
- Security audits, load testing, backups, monitoring, rate limiting, incident response, legal/procedure review.

---

## Bugs Found During Development (and fixed)

All four were caught by tests before reaching users:

1. **auth_service._verify_otp_for_member non-deterministic ordering.** Ordered codes by created_at DESC, but two codes inserted in the same transaction share the same server-default created_at (Postgres now() is transaction-start), so the wrong code was sometimes picked. Fixed: order by expires_at DESC (the most recently issued code always has the furthest expiry).
2. **api/database.py::get_db not committing under FastAPI 0.165.** It yielded and then called session.commit() after the yield. FastAPI 0.165 tears down yield dependencies via aclose(), which raises GeneratorExit at the yield point, so code after the yield never ran. Every write on every endpoint was silently discarded. Fixed: get_db only yields and closes; routes own the transaction boundary via explicit commit/rollback.
3. **revoke_all_sessions invalid expiry.** Set expires_at = now(), which could violate ck_session_expiry_after_creation (requires expires_at > created_at) when now <= created_at (same-second revoke, clock skew). Fixed: expires_at = created_at + interval '1 microsecond' — always satisfies the constraint and is always in the past.
4. **revoke-all route broken by dependency chain.** Same underlying get_db issue; fixed by the same change as bug 2.

**Found by code review during M3-finish** (fixed, with tests unless noted):

5. **Student import rollback discarded good rows.** `session.rollback()` inside the per-row loop wiped every earlier row while `success_count` and the token list still counted them. Fixed with a savepoint per row.
6. **Case-variant duplicate emails.** The duplicate check compared the email as typed, but rows are stored lowercased, so `CAROL@x.org` after `carol@x.org` slipped through to the database constraint. Fixed by lowercasing before the check.
7. **Pending student could consume a login token.** Fixed: login-purpose tokens are rejected for pending students.
8. **Token reissue could violate `ck_student_token_expiry`.** Expiring old tokens set `expires_at` from the app clock, which can break `expires_at > created_at` under clock skew (same class as bug 3). Fixed: `created_at + 1 microsecond`. No test reproduces the skew itself.
9. **Concurrent token use.** Two simultaneous requests with the same token could both succeed. Fixed with a row lock on the matched token. Not covered by a concurrency test.

10. **Student auth dependency never committed.** `get_current_student` and `_authenticate` in deps.py existed only locally until commit 1bc06b6.

The lesson: write tests before declaring a milestone complete, and check `git status` is clean.

---

## Known Limitations (documented, not bugs)

1. **Access token revocation gap:** access tokens remain valid up to 15 min after revocation. Mitigated by the dependencies checking status='active' on every request.
2. **No refresh token rotation:** refresh tokens are not rotated on use. Deferred to M10 hardening.
3. **No device-trust challenge:** new devices need no additional verification. Deferred to M10.
4. **No audit log table:** auth and election actions go to stdout (Render logs are greppable). Full audit table is M7.
5. **Same email at multiple universities (admins):** an email can exist at two universities, and `/auth/consume-code` looks up by email only, returning the earliest-created match. Students are not affected (their login takes `university_slug`). Fix for admins: add university_slug to the consume-code request.
6. **No RLS yet:** tenant isolation is enforced at the app layer (auth dependencies + explicit WHERE clauses). RLS is M1c.
9. **Election can open for voting with zero approved candidates:** `update_election_status` allows scheduled -> voting without checking candidate existence or approval status. Proposed fix is M6 decision 4.
13. **No index on student_import_batches.uploaded_by:** only university_id is indexed, so "what did admin X import" is a table scan. Minor.
14. **Audience sharing between admin and student JWTs:** both use `LU_JWT_AUDIENCE_ADMIN`. Role is the only discriminator, checked by the dependency layer. Correct today, but a third role would need an audience-per-role scheme.
16. **ID number hash cannot detect duplicates:** `id_number_hash` is Argon2, which is salted, so the same ID number hashes differently each time and the unique index on (university_id, id_number_hash) can never fire for real data. The M1b verification of "duplicate student id_number blocked" should be re-checked. Fix: a keyed deterministic hash (HMAC with a server secret) for this column. Decide before M6.
17. **Token consumption scans all unexpired tokens:** `consume_student_token` loads every unexpired, unconsumed student token and runs an Argon2 check on each. After a large import this is slow per click. Fix: put a lookup ID in the token format. Do before real-world use.
18. **Login endpoint leaks timing; no rate limiting:** an existing account does an Argon2 hash and an email send, so its response is slower than an unknown one. The 60 s per-student cooldown is a stopgap, not rate limiting. Proper fix is M10.
20. **Emails are sent from in-process background tasks:** a server restart loses queued emails and there is no retry or delivery tracking. Acceptable for now; revisit with a proper queue in M10.

(Items 7, 8, 10, 11 and 12 from the previous list were fixed in M3-finish; numbers are kept so references stay valid. See "Found by code review" under Bugs. Items 15 and 19 were closed on 2026-12-04.)

---

## Important Decisions Recorded

### Technology
- Backend: Python 3.12, FastAPI, SQLAlchemy 2.x (sync), Alembic, Pydantic v2, psycopg v3.
- Database: Neon PostgreSQL — one project per environment (prod + test), multi-tenant by university_id FK. No per-university databases.
- Auth: custom (not Better Auth). PyJWT + RS256. Argon2id hashing.
- Email: Resend.
- Frontend (future): React Native / Expo.
- Hosting: Render (backend) + Neon (database).

### Explicitly rejected
- Supabase — Neon was chosen explicitly instead.
- Better Auth — JavaScript-first, does not integrate cleanly with FastAPI.
- Per-university databases — one shared DB, tenant-isolated by app layer and (eventually) RLS.

### Design choices
- Admin tokens: "forever" replaced with a 30-day rolling refresh (security).
- Founding admin self-revoke: blocked; must go through LU INFINIT (M9).
- Founding admin codes: issued only by LU INFINIT, not by the founding admin. Mechanism not yet built (M9).
- Admin 15-cap: enforced at DB trigger level with an advisory lock, not just in code.
- Passwordless admin auth: email + OTP is the auth boundary, so email compromise means account compromise. Known limitation, documented.
- Student auth: CSV import + magic-link activation, chosen over OCR + secondary factor. Implemented in M3, tests green.
- Student refresh tokens reuse the admin_sessions table. A future "list admin sessions" UI must filter by member role.
- Students may edit only `course` and `profile_picture_url`; name, email, admission number and ID stay admin-controlled via CSV import. Pictures are https URLs only; upload is deferred.
- Student login is requested with `university_slug`, always returns the same response, and only emails active students.
- Student magic links point at `LU_STUDENT_LINK_BASE_URL` once a frontend exists; until then emails carry the raw token.

### Security posture
- Secrets live in `.env` (git-ignored) and Render env vars, never committed.
- PEM keys are git-ignored via api/.gitignore.
- LU_ prefix on all platform secrets.
- All hashing uses Argon2id with OWASP 2024 parameters; all tokens use RS256.
- No plaintext secrets logged in production mode.
- Test suite refuses to run if TEST_DATABASE_URL == DATABASE_URL.
- Production DB password rotated 2026-12-04 after an inadvertent terminal exposure. The new password is not recorded in any repo file.

---

## How to Resume

Exact commands are in DEVELOPMENT.md. In outline:

1. Work in Android + Termux; enter Ubuntu via proot-distro. Run git in Termux, and python/pytest/alembic in Ubuntu with the venv active.
2. Run the full test suite (not just new tests) and confirm it matches the count above.
3. Run the production-safe smoke test after any schema or auth change.
4. Check `alembic current` / `alembic history` against the migration chain above.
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
- Never commit `.env` or `*.pem` files.
- Never print secret values in the terminal or in a chat.
- Never run tests against production (TEST_DATABASE_URL must differ).
- Never create a new Alembic migration without reviewing it first.
- Never skip the pre-commit git check-ignore on secrets.
- Never change requirements.txt without re-running tests.
- Never paste connection strings with passwords into any chat, log, or document.


---

## RESUME HERE (session of 2026-12-04, updated; overrides older sections)

**Pushed**
- Rate limiting: Postgres-backed, 4 routes (admin consume-code 5/10min, refresh 30/min, student activate 10/min, student login 5/10min per IP). Migration d4a8b2c6e1f7.
- Cast vote: POST /elections/{id}/vote (ballot_service.py, routes/voting.py). 16 tests.
- DB freeze: triggers on election_positions and candidates, locked from 'scheduled' onward. Migration e5b9c3d7f2a8. 3 tests. Back to 'nominations' unlocks.

**Tests:** 158 + 3 step 2 + 3 rate limit + 16 voting + 3 content lock = about 183 expected. Full run still pending.

**Approved voting design**
- New key per election, 3 outside trustees, any 2 open; owner holds none
- Offline key ceremony; trustees check key fingerprint before voting
- Encrypted ballots, receipts, observer fingerprints, hard close at ends_at
- Voting needs an approved candidate for every position; own university only
- Ballot plaintext padded to a fixed size; optional positions may be skipped, required may not

**Next**
1. Receipt check endpoint and observer fingerprints
2. Trustee ceremony and counting scripts (key-splitting tool chosen with a security reviewer)
3. Full test run

**Before deploy**
- Migrations NOT applied to production: b7c1e4a9d2f0, c2d9f6a1b8e3, d4a8b2c6e1f7, e5b9c3d7f2a8 (apply together, in order)
- Set LU_ID_HASH_SECRET on Render and back it up
- uvicorn needs --proxy-headers on Render; LU_RATE_LIMIT_ENABLED unset or true
- Security review of encryption (ballot_crypto.py)
- Decide: admins can still close or archive during voting

**Security review list**
- Insertion order of voter_participation and ballots could correlate voters with ballots for someone with raw DB access (shuffled export, or separate transactions)
- Per-IP login limit can lock out a whole campus behind shared Wi-Fi; key it on IP plus email or loosen it
- Student login endpoint still leaks timing (limitation 18)
- ID: the double-vote guard was fixed by switching to RETURNING; the exact cause of the earlier rowcount failure was not confirmed
