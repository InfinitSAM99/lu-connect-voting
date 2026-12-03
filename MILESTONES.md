# LU-CONNECT-VOTING — Milestone Record

**Repository:** https://github.com/InfinitSAM99/lu-connect-voting
**Owner:** InfinitSAM99 (LU INFINIT)
**Last updated:** 2026-12-04 (after Milestone 5 completion and schema re-verification)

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
| POST /auth/student/activate | public (magic-link token) | consume activation token, mint JWTs, flip pending -> active |

**Student management (/students)**

| Endpoint | Auth | Purpose |
|---|---|---|
| POST /students/import | bearer (admin) | upload CSV, create pending students, return summary + (dev-mode) activation tokens |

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
- Student activation token: 7-day TTL, single-use, prefix `lu_activate_`.
- Student login token: 30-min TTL, single-use (issued by the service, not yet exposed over HTTP — see limitation 7).
- Refresh token format: `lu_rt_<43-char-urlsafe>`.
- Keys: RS256 PEM in `.env` as `LU_JWT_PRIVATE_KEY_PEM` / `LU_JWT_PUBLIC_KEY_PEM`.
- Audience sharing: admin and student tokens share one audience. Role is the only discriminator, checked at the dependency layer (`get_current_member` requires role='admin').
- Rotation: generate a new keypair, deploy alongside the old, wait 15 min, remove the old.

### Test Coverage

**Last recorded full-suite result: 85 passing.** Runtime about 4–6 min (Termux to Neon round trips).

Per-file counts as recorded:

| File | Tests |
|---|---|
| test_security.py | 22 (Argon2id, OTP gen, refresh token gen, JWT sign/verify/expiry/tamper/wrong-aud/wrong-iss) |
| test_otp_lifecycle.py | 11 (issue, consume, single-use, expiry, revoked-member block, non-founding block, duplicate email, reissue) |
| test_auth_endpoints.py | 17 (four admin auth routes, happy and error paths, cross-university isolation) |
| test_elections.py | 15 (CRUD, positions, status transitions, dates, auth) |
| test_candidates.py | 15 (CRUD, status transitions, delete rules, tenant isolation, election locking) |
| test_student_import.py | 8 (CSV import, partial success, duplicate handling, activation flow end-to-end) |

**Open discrepancy:** the per-file counts above sum to 88, not 85. One of the two figures is wrong. Reconcile with a `pytest --collect-only` run and correct this section. Earlier progression recorded: 50 after M2, 70 after M4, 85 after M5.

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
      schemas/                   auth.py, candidate.py, election.py, student.py
      services/                  email, auth, election, candidate,
                                 student_auth_service, student_import_service
      api/
        database.py              get_db
        deps.py                  get_current_member, require_admin, CurrentMember
        routes/                  auth, students, student_auth, elections, candidates
    migrations/versions/         5 migrations (see chain above)
    scripts/smoke_test_production.py
    tests/                       conftest.py + 6 test files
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

### Milestone 3 — Student Import + Profiles 🟡 Partially Complete

Student auth design is decided: CSV import + magic-link activation (chosen over OCR + secondary factor).

**Built:**
- Student CSV import (`/students/import`): header validation, row validation via Pydantic, id_number hashing, duplicate detection, per-row error reporting, batch recording in student_import_batches.
- Magic-link activation: student_auth_tokens table, issue_activation_token, consume_student_token, POST /auth/student/activate. Flips pending -> active, mints JWT + refresh token.
- 8 tests (test_student_import.py), including full end-to-end activation.

**Not built (the M3-finish batch):**
- Student profile endpoints: no GET /students/me or PATCH /students/me. Students cannot read or update their own course or profile_picture_url.
- POST /auth/student/login: issue_login_token exists in the service but no HTTP endpoint exposes it.
- Planned small fixes: import rollback (limitation 10), pending-login-token rejection (11), config docstring (12).

### Milestone 4 — Election Management APIs ✅ Complete
- CRUD for elections and positions.
- Status state machine with valid transitions, backend-validated.
- Date validation, UTC storage.
- Routes own the transaction boundary (fix for the FastAPI 0.165 `get_db` bug).
- 15 tests.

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
- `get_current_student` does not exist. `get_current_member` rejects non-admin roles with 401, so a sibling dependency is needed. Planned M6 step 0: refactor `api/app/api/deps.py`.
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

The lesson: write tests before declaring a milestone complete.

---

## Known Limitations (documented, not bugs)

1. **Access token revocation gap:** access tokens remain valid up to 15 min after revocation. Mitigated by `get_current_member` checking status='active' on every request.
2. **No refresh token rotation:** refresh tokens are not rotated on use. Deferred to M10 hardening.
3. **No device-trust challenge:** new devices need no additional verification. Deferred to M10.
4. **No audit log table:** auth and election actions go to stdout (Render logs are greppable). Full audit table is M7.
5. **Same email at multiple universities:** an email can exist at two universities, and the consume-code flow looks up by email only, returning the earliest-created match. Fix requires university_slug in the consume-code request; deferred until M3-finish or later.
6. **No RLS yet:** tenant isolation is enforced at the app layer (`get_current_member` + explicit WHERE clauses). RLS is M1c.
7. **Student cannot re-request a login link:** `issue_login_token` exists in student_auth_service.py but no HTTP endpoint calls it. A student who loses their activation link or logs out has no recovery path. Fix is in M3-finish.
8. **Student profiles not readable or writable:** course and profile_picture_url are populated by CSV import but no student-facing endpoint exposes them. Fix is in M3-finish.
9. **Election can open for voting with zero approved candidates:** `update_election_status` allows scheduled -> voting without checking candidate existence or approval status. Proposed fix is M6 decision 4.
10. **Import rollback scope:** `student_import_service.process_student_csv` calls session.rollback() inside the per-row loop, so a mid-file IntegrityError discards pending state of all prior rows in the same session, not just the failing row. Untested (no test imports duplicate rows within one CSV). Flagged for an import-hardening pass.
11. **Pending student can consume a login token:** `consume_student_token` will mint tokens for a pending student holding a purpose='login' token. `issue_login_token` requires status='active' at issue, so this is only reachable if a token was issued while active and consumed after the member was reverted to pending. Narrow but real. Consider rejecting pending unconditionally on login-purpose consumption.
12. **config.py docstring is wrong:** it claims secrets have no defaults and fail closed at import time, but all field declarations have default="", so the app starts with empty keys and fails later (first sign/verify). Fix is a one-line docstring change or removing the defaults; do not change behavior without checking all `settings.LU_*` reads first.
13. **No index on student_import_batches.uploaded_by:** only university_id is indexed, so "what did admin X import" is a table scan. Minor.
14. **Audience sharing between admin and student JWTs:** both use `LU_JWT_AUDIENCE_ADMIN`. Role is the only discriminator, checked by the dependency layer. Correct today, but a third role would need an audience-per-role scheme.
15. **Test count mismatch:** per-file counts sum to 88 against a recorded total of 85 (see Test Coverage). To be reconciled.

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

