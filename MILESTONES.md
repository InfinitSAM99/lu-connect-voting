# LU-CONNECT-VOTING — Milestone Record

**Repository:** https://github.com/InfinitSAM99/lu-connect-voting
**Owner:** InfinitSAM99 (LU INFINIT)
**Front-end repo:** https://github.com/InfinitSAM99/lu-infinit-apps (private). Its MILESTONES.md tracks the apps; this file stays the source of truth for the backend.
**Last updated:** 2026-12-07. CI green at **377 passed** on `main` (`58d5e29`, public university list; the commit before it, `c42d004`: M7 backend plus the audit and candidate-snapshot wrap-up). Nothing deployed to production.

This file is the single source of truth for what has been built, what was decided, what is pending, and why. Update it at the end of every milestone. Do not let it go stale. Commands live in DEVELOPMENT.md, not here.

---

## Current State (as of 2026-12-06)

### Infrastructure
- **Production database:** Neon PostgreSQL, project `ep-curly-band-bdev52ij-pooler` (neondb), revision `5dbf6ead3d27` per `alembic current`. **SUPERSEDED 2026-12-07: all 14 newer migrations were applied to production by accident, see the update at the end of this file.**
- **Test database:** Neon PostgreSQL, isolated project `ep-mute-pond-be84y6c5-pooler` (neondb). The test suite runs `alembic upgrade head` on it, so it is at head `d5f9c3b7e1a2` since the M7 CI run (confirm with `alembic current` against the test URL). The `lu_app` role exists on this database ONLY (created by hand 2026-12-04).
- **Backend host:** Render — configured, not yet deployed.
- **Repo:** `main` is the working branch, all work pushed (`origin/main` = `51da78c`). The branch `claude/seal-ballot-box` was merged in `c7a81d1`; delete it on GitHub if it still exists. The repository is private for now (a public-release checklist is under Parked Plans).
- **Runtime environment:** Android + Termux + `proot-distro` Ubuntu, Python 3.12, venv at `api/.venv`.
- **Stack:** Python 3.12, FastAPI, SQLAlchemy 2.x (sync), Alembic, Pydantic v2, psycopg v3, Neon PostgreSQL, Resend (email), `cryptography` (ballot encryption, Ed25519 signatures), Render (deploy target).

### Verification provenance
- **CI history:** GitHub Actions runs the full suite as `lu_app` on every push to `main` and on pull requests. `118c83a`: 232 passed. `8e8e5d2`: 237. `dac581a`: 253 passed, `pip-audit` found no known vulnerabilities. `33382de` (seal guard, `key_split`, `tally`, ceremony and export scripts): 285 passed, 1 failed (`test_seal_refuses_to_run_if_rls_applies_to_its_owner`). Cause: migration `d1e5a9c3b7f4` had been edited to add the RLS guard after it was already applied to the shared test database, so that database kept the old `seal_ballot_box()`. Fixed by new migration `a4f7c1d9e3b6` (CREATE OR REPLACE of both seal functions), a test that hands the function to `lu_app`, and `test_seal_function_current.py` (checks the live function body): **288 passed**. Then the signing keys and student-endpoints batch (`ae1bab2`, `b738e54`): **304 passed**, no failures. Then the closing batch (`e30140e` .. `b2cae45`, housekeeping `acec8e9`, `51da78c`): **331 passed**, no failures (2026-12-06).
- **M7 wrap-up, CI green (374), 2026-12-06** (`c42d004`): audit entries for admin invites, revocations and student activation resends, candidate snapshot at voting-open, 5 new tests.
- **M7 backend, CI green (369), 2026-12-06:** the three `backend-m7.mbox` patches (phone-side sealing, results and certification, audit log) merged into `main` as `b9ae813`. The first run had 368 passed and 1 failed (`test_audit_log.py::test_paging_goes_newest_first`: the test created elections named `E0`..`E2`, below the 3-character minimum, so the create call returned 422; test bug, product code correct). Fixed by naming them `Election n`; the rerun passed 369. Gain over the closing batch: 38 tests.
- **Closing batch, CI green (331):** `e30140e` (one-time code row lock), `7d181dc` (production guard), `1858b05` (https photo URL), `d9cff29` (key attestation, stored and published signatures, public key page, migration `b3d7a1f5c9e2`), `b2cae45` (tests for the OTP race, production guard and photo URL), then two housekeeping commits (`acec8e9`, `51da78c`). Because the suite runs `alembic upgrade head` on the test DB, `b3d7a1f5c9e2` is applied there.
- **Schema fingerprint 2026-12-05** (`api/scripts/schema_fingerprint.py`): production is an exact prefix of the test DB; the only differences are objects from the unapplied migrations. Re-run after `b3d7a1f5c9e2` is applied anywhere. `forbid_vote_change` is attached as `trg_ballots_append_only` and `trg_voter_participation_append_only`.
- **As lu_app (2026-12-05):** all test files pass one at a time with `LU_TEST_AS_APP_ROLE=true`: 224 tests plus 6 new leak tests (230). `test_security` has 24 tests, not 33.
- **Full suite (older):** 208 tests on 2026-12-04: 207 passed, 1 failed (old test helper), 1 Neon connection error at teardown. After the helper fix the two affected files passed (31).
- **Production DB:** at `5dbf6ead3d27`. None of the M6 schema is on production yet.

### Database Schema

**18 tables** (17 application tables + `alembic_version`):
`universities`, `elections`, `election_positions`, `candidates`, `university_members`, `admin_invitation_codes`, `admin_sessions`, `university_api_keys`, `student_import_batches`, `student_auth_tokens`, `election_keys`, `voter_participation`, `ballots`, `rate_limit_hits`, `trustee_signatures`, `election_results`, `audit_log`, `alembic_version`.

(Production currently has the first 10 plus `alembic_version` = 11 tables.)

**Migration chain** (linear, 18 migrations, head = `d5f9c3b7e1a2`; single head confirmed from the migration files):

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
  -> f6a1c4d8b2e9  block early stop                   (not on production)
  -> a7d2e5b8c1f4  grant lu_app privileges            (not on production)
  -> b8e3f7a2c5d1  rls pilot on elections             (not on production)
  -> c9f4a8b3d6e2  rls on all tenant tables + tenant_for_* lookups  (not on production)
  -> d1e5a9c3b7f4  seal the ballot box when voting ends             (not on production)
  -> a4f7c1d9e3b6  reapply seal functions with the RLS guard        (not on production)
  -> b3d7a1f5c9e2  trustee signatures                 (not on production)
  -> c4e8b2a6d0f1  election results (M7)              (not on production)
  -> d5f9c3b7e1a2  audit log (M7)                     (not on production)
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
- candidate_number, full_name, manifesto, photo_url (must be https), status (pending/approved/rejected/withdrawn), created_at.
- UNIQUE (position_id, candidate_number). CHECK candidate_number > 0.

#### university_members
- id, university_id FK RESTRICT; email, full_name, role (admin/student), status (pending/active/revoked), is_founding_admin.
- Student-only fields: id_number_hash (keyed HMAC, plaintext never stored), admission_number, course, profile_picture_url.
- created_at, updated_at.
- Constraints: `uq_member_university_email`, partial uniques on admission_number, id_number_hash and founding admin, plus role/status/student-field CHECKs.

#### admin_invitation_codes
- id, member_id FK CASCADE; code_hash (Argon2id), expires_at, consumed_at, created_at. CHECK expires_at > created_at.
- Consumption now takes a row lock, so a code works once even when used twice at the same time (`e30140e`).

#### admin_sessions
- id, member_id FK CASCADE; token_hash (unique, Argon2id of refresh token), device_label, created_at, last_used_at, expires_at.
- Also used for student refresh tokens.

#### university_api_keys, student_import_batches
- As before (added 8a5880b2fa5d). No index on `student_import_batches.uploaded_by` (limitation 13).

#### student_auth_tokens (5dbf6ead3d27)
- id, member_id FK CASCADE; token_hash (Argon2id), purpose (activation/login), expires_at, consumed_at, created_at.
- Tokens carry their row id, so consumption does one Argon2 check (limitation 17 fixed).

#### election_keys (b7c1e4a9d2f0; test_hash added in c2d9f6a1b8e3; ceremony and trustee signing keys added in b3d7a1f5c9e2)
- election_id (PK, FK RESTRICT), public_key (base64 X25519, 32 bytes), fingerprint (sha256 of raw key), tested_at, test_hash.
- Also holds the ceremony id and the trustees' Ed25519 public signing keys (`ceremony`, `trustee_signing_keys`); they lock together with the election key. Exact column definitions: see migration `b3d7a1f5c9e2`.
- The private key never reaches the server. Trustees hold it (design below).

#### voter_participation (b7c1e4a9d2f0)
- PK (election_id, member_id), both FK RESTRICT. Records THAT a student voted, never WHAT. The primary key is the double-vote guard.

#### ballots (b7c1e4a9d2f0)
- id, election_id FK RESTRICT (indexed), ciphertext (bytea), receipt_hash (sha256 of receipt, unique).
- No voter and no timestamp, on purpose.

#### election_results (c4e8b2a6d0f1)
- PK (election_id, digest), election_id FK RESTRICT, result (JSONB, totals only), created_at. Append-only (`trg_election_results_append_only`), RLS (`tenant_isolation`), `lu_app` has SELECT and INSERT only. At most 20 submitted results per election.
- Result shape: `election_id`, `ballots`, `valid`, `spoiled`, `observer_fingerprint`, and per position `{candidates: {candidate_id: votes}, skipped}`.

#### audit_log (d5f9c3b7e1a2)
- id (identity, BIGINT), university_id FK RESTRICT, election_id, actor_id (nullable), action, detail (JSONB, no secrets and no student data), created_at. Index (university_id, id DESC).
- Append-only (`trg_audit_log_append_only`), RLS keyed on `app.university_id`, `lu_app` has SELECT and INSERT only.

#### rate_limit_hits (d4a8b2c6e1f7)
- PK (scope, key_hash, window_start), hits (CHECK >= 1), index on window_start. Fixed-window counters using database time. Old rows are cleaned up opportunistically.

#### trustee_signatures (b3d7a1f5c9e2)
- Stores verified trustee signatures of three kinds: `key` (attests the election key fingerprint, needed before voting), `close` (attests the observer fingerprint at close) and `result` (attests a result digest; two are needed to certify; kind check widened in `c4e8b2a6d0f1`).
- Append-only, with RLS like the other tenant tables. Exact columns and trigger name: see the migration.

### Database Triggers
- `trg_enforce_university_admin_limit` (university_members): 15-admin cap with `pg_advisory_xact_lock`, race-safe; revoked admins free a seat.
- `forbid_vote_change` (b7c1e4a9d2f0, changed in d1e5a9c3b7f4): blocks edits to `ballots` and `voter_participation`. The only DELETE allowed is from inside the seal trigger.
- `trg_elections_seal_ballot_box` (d1e5a9c3b7f4, reapplied in a4f7c1d9e3b6; SECURITY DEFINER, pinned `search_path`): when status leaves `voting` (including straight to `archived`), that election's participation rows and ballots are deleted and written back in random order in the same transaction, so they share one xmin. Guards: it fails loudly if row level security applies to the function owner (`row_security_active`, otherwise the deletes would match nothing and the count checks would pass at 0 = 0); it compares row counts before and after; `forbid_vote_change` allows a DELETE only when `pg_trigger_depth() > 1`, `app.sealing` equals that election's id, and the election is no longer `voting`, so setting the flag by hand does not open a way in. Execute is revoked from PUBLIC.
- `trg_election_keys_lock`: the election key (and the trustee signing keys stored with it) cannot be inserted, changed or deleted once the election is `voting`, `closed`, `certified` or `archived`.
- `trg_elections_lock` (`lock_election_dates`): once an election is in `voting` or later, dates and university cannot change and status cannot go back to draft/nominations/scheduled.
- `trg_positions_lock` and `trg_candidates_lock` (e5b9c3d7f2a8): positions and candidates cannot be inserted, updated or deleted once the election is `scheduled` or later. They take `FOR SHARE` on the election row so a status change and a content write cannot interleave. Moving back to `nominations` unlocks (the state machine allows it from `scheduled`).
- `trg_elections_no_early_stop` (f6a1c4d8b2e9): status cannot leave `voting` before `ends_at` (database time).
- Append-only trigger on `trustee_signatures` (b3d7a1f5c9e2).
- `forbid_append_only_change()` (c4e8b2a6d0f1): shared function behind `trg_election_results_append_only` and `trg_audit_log_append_only` (d5f9c3b7e1a2); it blocks every UPDATE and DELETE.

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
- In production `/students/import` never returns tokens in the response.

**Student elections**
- GET /students/me/elections: the student's own university's elections in `scheduled`, `voting`, `closed` or `certified`, each with `has_voted` and an advisory `can_vote` (status, database time and not yet voted).
- GET /students/me/elections/{id}: ballot view with positions and APPROVED candidates only; 404 for another university's election or one not yet scheduled.
- `has_voted` reads the student's own `voter_participation` row; it never links to a ballot.

**Elections (/elections)**
- POST /elections, GET /elections, GET /elections/{id}, POST /elections/{id}/positions, PATCH /elections/{id}/status (all admin).
- Election key (admin): PUT /elections/{id}/key (upload public key and trustee signing keys), POST /elections/{id}/key/challenge (sealed test message), POST /elections/{id}/key/verify (trustee answer unlocks the key for opening).
- POST /elections/{id}/signatures (founding admin): verifies and stores trustee signatures, kind `key` or `close`. Each signature is checked against the trustee keys on file and tied to the fingerprint it signed.
- GET /elections/{id}/key (public, from `scheduled`): the election public key, its fingerprint, and the trustee signing keys and key signatures, so trustees and observers can compare them with their own files.

**Results and certification (M7)**

| Endpoint | Auth | Purpose |
|---|---|---|
| POST /elections/{id}/results | bearer (founding admin) | submit the tally result (totals only) while the election is `closed`; consistency-checked (same election, same observer fingerprint, ballot count, real positions and approved candidates, totals add up, no skips on required positions); returns `{digest, recorded}`; 422 result_rejected, 409 election_locked |
| GET /elections/{id}/results | public, 30 / min | the result with its trustee `result` signatures, positions with candidate names, ceremony and trustee keys; only once the election is `certified` or `archived` and a signed digest exists, else 404 |

**Audit (M7)**
- GET /audit (admin): this university's audit log, newest first; filters `election_id`, `before_id`, `limit` (1 to 200, default 50); returns `next_before_id` for paging.
- Actions recorded: `election.created`, `election.status_changed`, `election.voting_opened` (candidate snapshot), `position.added`, `candidate.added`, `candidate.status_changed`, `candidate.deleted`, `students.imported`, `key.uploaded`, `key.tested`, `signature.recorded`, `result.submitted`, and (wrap-up patch) `admin.invited`, `admin.revoked`, `student.activation_resent`. Details hold ids, counts, fingerprints and statuses only: no emails, names of students or secrets.
- Candidate snapshot: when an election moves to `voting`, `election.voting_opened` stores every position with its approved candidates (ids, numbers, names) and a sha256 digest of the canonical JSON, in the same transaction as the status change. A refused open leaves nothing.

**Candidates (/candidates)**
- Add, list, transition status and delete (admin, tenant-scoped, only while the election is draft or nominations). `photo_url` must be https.

**Voting**

| Endpoint | Auth | Purpose |
|---|---|---|
| POST /elections/{id}/vote | bearer (student) | cast one encrypted ballot sealed by the SERVER; body `{"choices": {position_id: candidate_id}}`; returns a receipt shown once. 201, or 409 already_voted / voting_not_open / voting_not_ready, 422 invalid_ballot, 404 other university. Works only while `LU_ALLOW_SERVER_SEALING` is true; the production guard forces it false |
| POST /elections/{id}/vote/sealed | bearer (student) | cast a ballot the PHONE has already sealed (format v1, `docs/BALLOT_FORMAT.md`); body `{"ballot": "<base64>"}`. The server checks only that voting is open, the student has not voted and the length is right. Same receipt and error codes; 422 if not base64 |

**Observer (public, rate limited)**

| Endpoint | Purpose | Rate limit (per IP) |
|---|---|---|
| POST /elections/{id}/receipts/check | `{found: true/false}` for a receipt in that election | 10 / min |
| GET /elections/{id}/observer | fingerprint, every ballot hash, ballot and participation counts, key fingerprint, trustee keys and stored signatures; only after `closed`/`certified`, or `archived` once `ends_at` has passed (database time) | 30 / min |

Observer fingerprint algorithm (`lu-observer-v1`): leaf = sha256(ciphertext) hex; sort leaves ascending; fingerprint = sha256("lu-observer-v1\n" + election_id + "\n" + count + "\n" + leaves joined by "\n"). Order-independent, so insertion order cannot leak.

### Startup guard (`app/core/prod_guard.py`, `7d181dc`)
With `LU_ENV=production` the app refuses to boot with `LU_ALLOW_SERVER_SEALING` true (M7), and without valid JWT keys, an ID-hash secret (32+ characters), a Resend key and a real sender address; it also refuses to boot with API docs on, DEBUG on or rate limits off. Any other `LU_ENV` value stops startup.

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
- ->voting requires a TESTED election key, two different trustees' valid signatures on the key fingerprint, and at least one approved candidate in every position (`_require_ready_for_voting`). This closes former limitation 9.
- ->certified requires a submitted result whose digest two trustees have signed (`result_query.signed_digest`); otherwise `ElectionNotReady` (M7).
- Positions and candidates are frozen from `scheduled` onward, in both the app and the database.
- Leaving `voting` is blocked before `ends_at`, in the app and the database.

Candidate status: `pending -> approved | rejected`, `approved -> withdrawn`; rejected and withdrawn are terminal. Mutations only while the election is draft or nominations (`MUTABLE_ELECTION_STATES`), also enforced by DB triggers.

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

**Phone-side sealing (M7, limitation 29; `app/core/ballot_format.py`, `docs/BALLOT_FORMAT.md`)**
- Ballot format v1: every position id as key, chosen candidate id or `null`; canonical JSON (sorted keys, no spaces); padded to `1024 * ceil((4 + 64 + 90 * n_positions) / 1024)` bytes; sealed with the same X25519 + HKDF + AES-256-GCM scheme (`lu-vote-v2`, AAD `ballot:<election_id>`); output length is padded size + 60 (1084 bytes for 2 positions).
- `api/tests/vectors/ballot_v1.json` is a fixed vector (fixed ephemeral key and nonce). The Expo app must reproduce `sealed_b64` exactly. Use audited libraries (`@noble/curves`, `@noble/hashes`, `@noble/ciphers`); never hand-roll the primitives.
- Server effect: with `LU_ALLOW_SERVER_SEALING=false` (forced by the production guard) the server never sees a vote in plaintext. The server can no longer check ballot content, so the tally counts bad content as spoiled. Until the phone app exists, production cannot accept votes.

**Ballots (`app/core/ballot_crypto.py` — NEEDS INDEPENDENT SECURITY REVIEW)**
- Sealed box: ephemeral X25519 + HKDF-SHA256 (info binds the scheme name, ephemeral and recipient public keys) + AES-256-GCM. Output: ephemeral public key (32) | nonce (12) | ciphertext.
- Since 2026-12-04 (`lu-vote-v2`): ballots and key challenges are bound to their election as authenticated data.
- Ballot plaintext: JSON map `position_id -> candidate_id` (null for a skipped optional position), length-prefixed and zero-padded to a multiple of 1024 bytes sized by the number of positions, so ciphertext length does not reveal skips.
- Receipt: `LU-` + 128 random bits (urlsafe). Only its sha256 is stored.
- Vote transaction: election row locked `FOR SHARE` (an admin status change waits for in-flight votes); status AND database time must both say voting is open; key must be tested; every required position needs an approved candidate of that position; participation insert (`ON CONFLICT DO NOTHING ... RETURNING`) and ballot insert happen in one transaction. A failed ballot does not burn the vote.

**Trustee key ceremony, signatures and counting (`33382de`, signatures completed in `d9cff29` — NEEDS INDEPENDENT SECURITY REVIEW)**
- `app/core/key_split.py` (standard library only): 2-of-3 by the pair method. For each trustee pair (1-2, 1-3, 2-3) a fresh random pad is drawn; one trustee gets the pad, the other gets secret XOR pad. Each trustee holds two pieces; any two trustees share exactly one pair and can recover the key; one trustee alone learns nothing. Share format `LU-SHARE-1:<set id>:<pair>:<a|b>:<base64>:<8-hex checksum>`. `combine` refuses shares from different ceremonies, incomplete pairs and disagreeing results (a wrong share is caught when two complete pairs are present).
- `scripts/key_ceremony.py generate`: makes the X25519 key, splits it, self-tests that every pair recovers the same public key and that no single trustee can, writes `trustee-1..3.txt` (mode 0600) and `public.json`, and refuses a non-empty output folder. The private key is never written or printed. Run on an offline machine; hand each trustee only their own file.
- `scripts/export_ballots.py`: exports ciphertexts of a closed, certified or archived election, one base64 line each, using `LU_EXPORT_DATABASE_URL` (owner role; `lu_app` is RLS-scoped and sees nothing). Refuses other statuses; never prints the URL.
- `app/core/tally.py` and `key_ceremony.py tally`: recomputes the `lu-observer-v1` fingerprint from the exported ballots and stops if it differs from the published one; recombines the key from two trustees' files and stops if its public key differs from the election's; opens ballots in random order; prints totals and skip counts per position only. One unreadable ballot stops the count and reports only how many, never which.
- Trustee signatures (`app/core/signing.py`, `key_ceremony.py sign`, `app/services/trustee_signature_service.py`, `app/api/routes/trustee_signatures.py`): each trustee gets an Ed25519 signing key at generate (private line `LU-SIGN-1` in their own file, public keys in `public.json`). Two kinds of signature:
  - **key** (`sign --kind key`): two different trustees sign the election key fingerprint before voting can open. Tied to the fingerprint signed, so a replaced key needs new signatures.
  - **close**: at close two trustees sign `lu-trustee-sign-v1 \n election_id \n fingerprint`. `tally` REQUIRES `--public-json` and `--signatures` and stops unless 2 different trustees' signatures are valid for this election, ceremony and fingerprint (one bad signature stops everything).
- The server verifies, stores (append-only, RLS) and publishes signatures with the observer report and `GET /elections/{id}/key`.
- Results (M7): `tally` now needs `structure.json` (written by `export_ballots.py --structure`: positions, required flags, approved candidates, election public key). A ballot with wrong content (unknown position or candidate, null for a required position) is counted as SPOILED, never for anyone and never identified; only an unreadable ballot still stops the count. `tally` adds the observer fingerprint to the result and prints its digest (`result_digest` = sha256 of canonical JSON); trustees sign it with `key_ceremony.py sign --kind result`, the founding admin submits the result, and two valid trustee signatures allow certification.
- Not built: the combined private key exists in memory on the counting machine; share files are plain text on the trustees' media; the server cannot prove the uploaded trustee keys belong to real trustees (limitation 30).

### Approved Voting Design
- New key per election; 3 outside trustees, any 2 can open; the platform owner holds no key.
- Offline key ceremony; two trustees sign the key fingerprint before voting opens, and trustees check the published key against their own files.
- Encrypted ballots, receipts, observer fingerprints, hard close at `ends_at`.
- Trustees sign the observer fingerprint at close; the count requires two valid signatures.
- Eligibility: own university only, all positions in the election.
- Optional positions may be skipped; required positions may not.

### Test Coverage

**Last CI count: 374 passed** (2026-12-06, M7 and its wrap-up included; 369 before the wrap-up, 331 before M7, 304 before the closing batch). The M7 batch added `test_sealed_vote.py`, `test_ballot_vector.py`, `test_results.py`, `test_audit_log.py`, new cases in `test_tally.py` and `test_elections.py`, and `trustee_signatures` / `election_results` / `audit_log` rows in `test_rls_leaks.py`. Static count of test functions: 287 at `7eddd80`, 315 with M7 (parametrized tests expand it to the CI number).

Files, newest first:
- Closing batch (2026-12-06): tests for the one-time code race, the production guard and https photo URLs (`b2cae45`); trustee signature tests (key attestation, stored and published signatures, public key page) with `d9cff29`.
- `ae1bab2` / `b9eca1a`: student election endpoints and tests, signing key tests, `test_seal_function_current.py` (live function body check), fixed `test_seal_refuses_to_run_if_rls_applies_to_its_owner`.
- `33382de`: `test_key_split.py` (9 test functions: every pair recovers, one trustee cannot, tampering and mixed ceremonies refused), `test_tally.py` (8, including a full ceremony-then-count run), and more cases in `test_ballot_seal.py` (7: close as `lu_app`, other elections untouched, direct delete/update still blocked after close, archive straight from voting, no-votes close, the RLS guard).
- Earlier in M6: `test_voting.py` (16, including a concurrent double-vote test and decrypting a stored ballot), `test_observer.py` (7), `test_rate_limit.py` (3), `test_content_lock.py` (4), `test_rls_leaks.py` (13 tenant tables), `test_security_headers.py`, `test_hardening.py`, plus the election-key and voting-guard tests.
- Earlier files unchanged: test_security, test_auth_edge_cases, test_auth_endpoints, test_student_profile, test_candidates, test_elections, test_otp_lifecycle, test_student_login, test_resend_activation, test_student_import, test_m3_hardening, test_import_emails.

Test-suite notes:
- Rate limiting is switched off by default in tests (`LU_RATE_LIMIT_ENABLED=false`, autouse fixture); the rate-limit tests turn it on.
- Because content is frozen from `scheduled`, test helpers must seed positions and candidates while the election is draft/nominations and then move it forward.
- `pool_pre_ping` is on for the test engine (Neon connections drop sometimes).
- Starlette prints a harmless `httpx` deprecation warning, and a second one for `HTTP_422_UNPROCESSABLE_ENTITY` (use `HTTP_422_UNPROCESSABLE_CONTENT` when convenient).

**Coverage** (one older run at 119 tests): 88%. Re-measure after M6. **Mutation check** (older): 7 of 8 mutations caught.

### End-to-End Verified on Production
`api/scripts/smoke_test_production.py` creates a throwaway university and founding admin, exercises the auth flow, and cleans up. It predates the student and voting flows and does not cover them. A voting smoke test must NOT run against production: votes cannot be cleaned up (append-only triggers, RESTRICT keys). Use a throwaway database.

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
                                 key_split, signing, tally, prod_guard, ballot_format
      models/                    base, election, membership, student_auth, integration, voting
      schemas/                   auth, candidate, election, student, student_elections,
                                 student_profile
      services/                  email, auth, election, candidate, student_auth,
                                 student_import, election_key, ballot, ballot_audit,
                                 rate_limit, trustee_signature, audit_log, result, result_query
      api/
        database.py              get_db
        deps.py                  get_current_member, get_current_student, require_admin
        routes/                  auth, students, student_auth, student_me, elections,
                                 candidates, voting, observer, trustee_signatures, results, audit
      repositories/, security/   empty directories (remove or use)
    migrations/versions/         18 migrations (chain above)
    scripts/                     smoke_test_production.py, schema_fingerprint.py,
                                 key_ceremony.py, export_ballots.py
    tests/                       conftest.py + test files; tests/vectors/ballot_v1.json
    .env (git-ignored), .env.example, alembic.ini, pytest.ini, requirements.txt (pinned)
  database/   SQL / seed assets
  docs/       design notes (BALLOT_FORMAT.md: the sealing format for the phone app)
  mobile/     empty; the apps live in the separate lu-infinit-apps repo, so remove this folder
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
- Policy `tenant_isolation` on `elections` (`b8e3f7a2c5d1`) and 12 more tables (`c9f4a8b3d6e2`); `trustee_signatures` (`b3d7a1f5c9e2`), `election_results` (`c4e8b2a6d0f1`) and `audit_log` (`d5f9c3b7e1a2`) also have RLS.
- SECURITY DEFINER lookups with pinned `search_path`: `tenant_for_slug`, `tenant_for_election`, `tenant_for_session`, `tenant_for_token`, `tenant_for_admin_email`.
- Public routes wired: login (slug), activate (token id, in the service), consume-code (admin email; ambiguous email fails closed), refresh (session id, in the service), receipt check and observer (election id, route dependency).
- Tests: all files pass as `lu_app`; `tests/test_rls_leaks.py` covers all 13 tenant tables (re-check that it covers `trustee_signatures`).
- Test DB password rotated 2026-12-05 after it appeared in a traceback.

**Remaining**
1. At deploy: create `lu_app` on production by hand BEFORE applying `a7d2e5b8c1f4`, then switch `DATABASE_URL` (migrations stay on `neondb_owner`).

### Milestone 2 — Authentication ✅ Complete
Argon2id, RS256 JWT, OTP and refresh tokens, Resend email, 4 auth endpoints, status check on every request. One-time code consumption is race-safe (row lock, `e30140e`).

### Milestone 3 — Student Import + Profiles ✅ Complete
CSV import with savepoints per row, magic-link activation and login, student profile endpoints, admin resend-activation. Limitations 16, 17 and 19 since fixed.

### Milestone 4 — Election Management APIs ✅ Complete
CRUD, backend-validated state machine, UTC storage, routes own the transaction.

### Milestone 5 — Candidate Management ✅ Complete
Add, approve, reject, withdraw, delete; frozen once voting is near. `photo_url` must be https.

### Milestone 6 — Secure Voting Engine 🟩 API side complete, awaiting CI confirmation, review and rehearsal

**Built and pushed**
- Voting tables (election_keys, voter_participation, ballots), election key upload and test challenge, opening guard, date lock.
- Postgres-backed rate limiting on 4 auth routes and 2 observer routes.
- Cast encrypted vote endpoint with race-safe double-vote guard.
- DB freeze triggers for positions and candidates.
- Receipt check and public observer report.
- Ballot box sealing (`d1e5a9c3b7f4`, reapplied with the RLS guard in `a4f7c1d9e3b6`).
- Trustee ceremony, 2-of-3 pair-method splitting, ballot export and counting scripts with tests (`33382de`).
- Student election endpoints (`/students/me/elections`, `ae1bab2`).
- Trustee signatures end to end (`d9cff29`, migration `b3d7a1f5c9e2`): key attestation before voting, close signatures required by the count, signatures stored and published, public key page.
- Hardening: one-time code row lock (`e30140e`), `LU_ENV=production` startup guard (`7d181dc`), https candidate photos (`1858b05`), tests for these (`b2cae45`).

**Remaining**
1. ~~Record CI on the closing batch~~ — done, 331 passed. Still check `alembic heads` and `alembic current` on the test DB.
2. Full ceremony rehearsal on a throwaway database (generate, upload, key signatures, vote, close, export, close signatures, count, compare with the observer report).
3. Independent review of `ballot_crypto.py`, `key_split.py`, `signing.py`, `tally.py` and the sealing trigger (limitations 25, 27).
4. Client-side sealing: server side DONE in M7 (`/vote/sealed`, format v1, test vector, production guard); the phone app side comes with M8.
5. Deploy prep (see "Before deploy").

### Milestone 7 — Results & Auditing ✅ Built and merged (CI 374); live rehearsal and independent review still to do

**Built**
- Phone-side sealing: `POST /elections/{id}/vote/sealed`, ballot format v1 with a fixed test vector, `LU_ALLOW_SERVER_SEALING` (production guard forces it off), tally counts spoiled ballots instead of stopping.
- Results and certification: `export_ballots.py --structure`, `tally` with spoiled counting and result digest, `POST /elections/{id}/results` (founding admin, consistency-checked), `kind='result'` trustee signatures, certification needs two, public `GET /elections/{id}/results`. Migration `c4e8b2a6d0f1` (`election_results`, append-only, RLS).
- Audit log: append-only per university table, `GET /audit`, wired into election, position, candidate, student import, signature and result actions. Migration `d5f9c3b7e1a2`.

**Remaining**
1. ~~Get the patches into `main`~~ — done (`b9ae813`, CI 369). ~~Wrap-up (audit gaps, candidate snapshot)~~ — done (`c42d004`, CI 374). Patch bundles removed from the repo in `e84d694`.
2. Run the rehearsal: `api/scripts/rehearsal.py` (patch `rehearsal.patch`, runbook `docs/REHEARSAL.md`) runs a whole election with the real scripts and app on a throwaway database: ceremony, activation, sealed votes, real wait to `ends_at`, close and sealing, observer, close signatures, export, tally, result, result signatures, certify, public results, audit log, with PASS/FAIL checks. Written, NOT yet run. Needs a separate Neon project with `alembic upgrade head`; the only shortcut is setting the dates by SQL before voting opens.
3. Not audited on purpose: student login and session events (student data; the log keeps no student details). Key upload and test were already audited (`key.uploaded`, `key.tested`).
4. Independent review of the result checks and certification gate (`result_service.py`) together with the crypto files.

### Milestone 8 — Mobile Apps ⬜ Not Started
Expo apps for student and admin, sharing a design system and one API client package. Status 2026-12-07: in progress in the separate repo `lu-infinit-apps` (LU Vote, LU Vote Admin, LU Infinit HQ). `@lu/seal` reproduces `ballot_v1.json` exactly (12 tests) and `@lu/api` is written (12 tests against a fake server). Design tokens are done and the sealing was verified on a phone (test app). Next: the real Expo student screens. Design direction is recorded below. The backend gaps found earlier (a student-facing election list, and a way to see whether the student has voted) are now built: `/students/me/elections`. The app MUST seal ballots on the phone (format v1, `docs/BALLOT_FORMAT.md`, vector `tests/vectors/ballot_v1.json`) using the key and fingerprint from `GET /elections/{id}/key`, and cast with `POST /elections/{id}/vote/sealed`. The server's own sealing is switched off in production, so there is no voting in production without this app.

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
13. **Seal guard test failed in CI on `33382de`.** An applied migration had been edited, so the shared test DB kept the old function. Fixed with `a4f7c1d9e3b6` and a drift test (see "Things to NOT do").
14. **Admin one-time code could be used twice under concurrent requests.** Fixed with a row lock (`e30140e`), tested in `b2cae45`.

The lesson: write tests before declaring a milestone complete, run the FULL suite (the freeze broke tests in files we had not touched), and check `git status` is clean.

---

## Known Limitations (documented, not bugs)

1. **Access token revocation gap:** valid up to 15 min after revocation; mitigated by the status check on every request.
2. **No refresh token rotation:** deferred to M10 (add reuse detection).
3. **No device-trust challenge.** Students: latest login wins (2026-12-04); a replaced session triggers an email (efc1ade). Admins can still hold several sessions.
4. **Audit log (M7, essentially done):** the `audit_log` table covers election, candidate, import, key, signature, result, admin invite and revoke, and activation-resend actions. Student login and session events are not logged (stdout only, by design). The log is only as complete as the code paths that write to it: a new admin action must call `audit_log_service.record`.
5. **Same email at multiple universities (admins):** since 2026-12-05 consume-code resolves the tenant by email (`tenant_for_admin_email`); an admin at 2+ universities now fails closed. Fix: add university_slug to the request.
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
24. **Observer fingerprint trusts the server** (mostly fixed 2026-12-06: the count needs signatures from 2 trustees, and the server verifies, stores and publishes them with the observer report, `b3d7a1f5c9e2`). Still true: trustees must check the published signatures and keys match their own files, and observers should record the fingerprint at close. The tally script checks the ballots against a fingerprint the operator passes in, so observers must record it at close.
25. **`ballot_crypto.py`, `key_split.py`, `signing.py` and `tally.py` have had no independent review.** Non-negotiable before real elections.
26. **Fixed-window rate limits** allow a short burst across a window boundary. Acceptable for now.
27. **Voter-ballot link (confirmed 2026-12-04, test DB):** voter_participation and ballots share xmin while voting is open. Partly fixed by sealing at close (`d1e5a9c3b7f4`, merged, with a guard against RLS silently matching nothing), which also removes insertion order from the live tables (limitation 22). Still exposed: database reads during voting, WAL, backups and point-in-time history, dead row versions until `VACUUM voter_participation, ballots`, and the time between `ends_at` and an admin closing. Needs security review before any real election.
28. **Ceremony weak points:** the private key lives in memory on the counting machine; trustee share files are plain text; the pair method gives each trustee two pieces and has no verifiable secret sharing (a trustee can hand over a wrong piece; it is caught, but not attributed to a trustee).
29. **(Fixed in code by M7, pending CI, review and the phone app.)** Original issue: **the server seals ballots, so it sees each vote in plaintext for a moment.** `cast_vote` receives the choices over TLS and encrypts them with the election key; the server never holds a private key, but a compromised or dishonest server could record vote + voter at that moment. The honest claim is "the database cannot be read", not "the server never sees votes". The fix: seal on the student's phone (M8) with the key and fingerprint from `GET /elections/{id}/key`, the server then storing opaque ciphertext. That needs the tally to count garbage ballots as spoiled instead of stopping, and a ballot format fixed in the app. Remaining: the phone app, and a review of format v1. Until then keep `LU_ALLOW_SERVER_SEALING` true only on test setups.
30. **Trustee keys are only as good as the ceremony.** The founding admin uploads the election key and the trustee signing keys. Two trustees now have to sign the key fingerprint before voting opens, and the keys are public from `scheduled`, so a swapped key is caught only if trustees actually compare the published key and fingerprint with their own files. This is process, not code.
31. **Admins are the root of voter eligibility.** The student import decides who can vote; there is no audit log yet (M7), so a dishonest admin could import fake voters. Publish import counts next to participation counts.
32. **Import cost:** about 2-3 Argon2 hashes per student in one request. High-entropy tokens could use HMAC-SHA256 instead, and the import needs a row cap, before importing thousands of students.

33. **The server cannot check what is in a phone-sealed ballot** (by design). Wrong-content ballots are counted as spoiled at the tally, so a buggy or malicious app can spoil its own user's vote; the app must validate before sealing.
34. **Result checks prove consistency, not correctness.** The server checks the result's totals against ballot count, fingerprint and candidates; only the trustees' signatures say the numbers are right (`result_service.py` needs review).
35. **At most 20 results per election** can be submitted (cap against junk); a wrong result cannot be deleted (append-only), only left unsigned.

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
- One session per student, latest login wins (decided 2026-12-04): access tokens carry the session id, checked on every student request; the old device gets an email. Not a substitute for the double-vote guard.
- Students may edit only `course` and `profile_picture_url`.
- No early stop (decided 2026-12-04): voting runs to `ends_at`; admins cannot close early (app check and trigger). If something serious happens, do not certify and re-conduct the election.
- Key splitting 2-of-3 by the pair method (no new library), working choice; the reviewer may still prefer Shamir secret sharing with a well-vetted tool.
- Rate limiting is Postgres-backed (database time, shared across instances) rather than in-memory.
- Content freeze starts at `scheduled` (option (a)); an admin who needs a fix moves the election back to `nominations`.
- Observer data is public only after the election closes, to avoid leaking turnout during voting. The election key and trustee signatures are public from `scheduled`.
- Phone-side sealing is the production path; the server's own sealing exists for tests and is switched off in production.
- Certification needs a submitted result and two trustee signatures on its digest.
- Two different trustees must sign the key fingerprint before voting opens; two must sign the observer fingerprint at close before a count runs.
- The platform owner can never read ballots, hold election keys, or edit results.

### Security posture
- Secrets in `.env` (git-ignored) and Render env vars; PEM keys and mbox files git-ignored (`51da78c`); LU_ prefix on platform secrets.
- No plaintext secrets logged in production. Test suite refuses to run if TEST_DATABASE_URL == DATABASE_URL. Startup refuses dev settings when `LU_ENV=production`.
- Production DB password rotated 2026-12-04 after an inadvertent terminal exposure; not recorded in any repo file.

---

## Open Decisions (need the owner's answer)

1. ~~Fonts for the apps~~ decided 2026-12-07 (confirm): handwriting font for headings only, a clean font (Inter or system) for ballots, receipts and results.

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
- Commit `acec8e9` committed `backend-m7.mbox` and `voting-final.mbox` (git format-patch bundles; checked 2026-12-06: no private keys or real credentials, only a fake test URL) and `51da78c` ignored `*.mbox` afterwards. Run `git rm --cached backend-m7.mbox voting-final.mbox` once the patches are applied; they stay in history, which is fine since they hold only code.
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
- Apply migrations to production in order: `b7c1e4a9d2f0`, `c2d9f6a1b8e3`, `d4a8b2c6e1f7`, `e5b9c3d7f2a8`, `f6a1c4d8b2e9`, `a7d2e5b8c1f4`, `b8e3f7a2c5d1`, `c9f4a8b3d6e2`, `d1e5a9c3b7f4`, `a4f7c1d9e3b6`, `b3d7a1f5c9e2`, `c4e8b2a6d0f1`, `d5f9c3b7e1a2` (13 migrations). Review each first; re-run `alembic current` after.
- Set `LU_ALLOW_SERVER_SEALING=false` (the guard demands it) and ship the phone app with sealing before any real vote.
- Set `LU_ENV=production` on Render and provide everything the startup guard demands: valid JWT keys, `LU_ID_HASH_SECRET` (32+ characters), Resend key and a real sender address. API docs, DEBUG and disabled rate limits all make it refuse to start.
- Back up `LU_ID_HASH_SECRET` somewhere safe (losing it breaks duplicate detection for imported students).
- Create the `lu_app` role on production by hand with psql (NOSUPERUSER NOBYPASSRLS, password generated locally, never pasted anywhere) BEFORE applying `a7d2e5b8c1f4`, then switch the Render `DATABASE_URL` to `lu_app`. Migrations keep running as `neondb_owner`.
- Run uvicorn with `--proxy-headers` on Render so rate limits see real client IPs.
- Leave `LU_ENABLE_API_DOCS` unset on Render; set `LU_CORS_ORIGINS` to the web app addresses once they exist.
- Keep `LU_RATE_LIMIT_ENABLED` unset or `true` in production.
- After the migrations, run `python scripts/schema_fingerprint.py DATABASE_URL` and the same for `TEST_DATABASE_URL` from `api/`, then `diff` them: the output must be empty. Also compare the `lu_app` grants by hand (the script does not cover roles).
- Run the production smoke test (auth flow only; never a voting test on production).
- Independent security review of `ballot_crypto.py`, `key_split.py`, `signing.py`, `tally.py` and the sealing trigger.
- Run a full ceremony rehearsal offline on a throwaway database: `generate`, upload the public key and trustee signing keys, two trustees sign the key, vote on a test election, close it, `export_ballots.py`, two trustees sign the close fingerprint, `tally` with two trustees' files and `--structure`, sign the result digest (`sign --kind result`), submit the result, certify, and compare the public results page with the observer report. Vote with the phone-sealed endpoint (or the test vector).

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
- Never commit `.env`, `*.pem` or mailbox (mbox) files.
- Never print secret values in the terminal or in a chat.
- Never run tests against production (TEST_DATABASE_URL must differ).
- Never run a voting smoke test against production (votes cannot be cleaned up).
- Never create a new Alembic migration without reviewing it first.
- Never skip the pre-commit git check-ignore on secrets.
- Never change requirements.txt without re-running tests.
- Never paste connection strings with passwords into any chat, log, or document.
- Never apply migrations to production by hand outside the deploy checklist.

---

## NEXT (in order)

**Handoff 2026-12-06**
- `main` is at `c42d004`, CI green at 374 passed. M1 to M7 are built. Nothing deployed to production. On the phone run pytest one file at a time, never while CI runs.
- The CI log prints the throwaway JWT keys and ID-hash secret. Harmless, but mask them before the repo goes public.
- Production voting is impossible until the phone app seals ballots (server sealing is forced off in production).

1. Student app (M8) in the `lu-infinit-apps` repo: the sealing module and API client are done; design tokens done and sealing verified on a phone; next the real Expo screens (login, election list, ballot, receipt).
2. Apply `rehearsal.patch`, create a throwaway Neon database, run `python scripts/rehearsal.py` (see `docs/REHEARSAL.md`) and fix whatever it finds.
3. Independent security review: `ballot_crypto.py`, `ballot_format.py`, `key_split.py`, `signing.py`, `tally.py`, `result_service.py`, limitation 27, the sealing trigger.
4. TOTP 2FA, deploy prep, decide on making the repo public.

## Update 2026-12-07 (end of session): university picker, accidental production upgrade

Built (commit 58d5e29, CI green at 377 passed, 3 new tests):
- Migration e6a0d4b8f2c3 (head, 19 migrations in all): SECURITY DEFINER function public_university_list() returning only name and slug, pinned search_path, execute revoked from PUBLIC and granted to lu_app. Needed because RLS on universities hides every row from a request with no tenant.
- Public route GET /universities (30 per minute per IP): list of {name, slug}, ordered by name. app/api/routes/universities.py, tests/test_universities.py.
- database/kenya_universities.csv: 47 rows (37 public chartered and specialised universities, 10 constituent colleges and institutions) from the owner's list; columns slug, name, category, alt_abbreviation. Slugs are our own lowercase abbreviations (for example ku, uon, jooust, ndu-k), unique, NEVER renamed (login key). Private universities are NOT included yet.
- api/scripts/seed_universities.py: loads slug, name and country with ON CONFLICT (slug) DO NOTHING, as the owner role, needs --yes, reads the URL from SEED_DATABASE_URL (or --env NAME), never prints it. KNOWN BUG: its production guard compares SEED_DATABASE_URL with the session's DATABASE_URL, so it blocks the right target when DATABASE_URL is the throwaway. Fix: read the production URL from .env instead.
- Eligibility is unchanged: the picker only fills the list. Only students imported by an admin (POST /students/import) can get a link, and only ACTIVE ones. Pending students use the activation token first.

INCIDENT 2026-12-07: a plain 'alembic upgrade head' ran against PRODUCTION. The throwaway URL had not loaded (read -s captured nothing), and alembic fell back to DATABASE_URL in api/.env. Production went from 5dbf6ead3d27 to e6a0d4b8f2c3, all 14 migrations applied cleanly. Nothing was deployed and production held no real elections or votes. Schema fingerprint of production vs test afterwards: IDENTICAL.
- STILL OPEN: the fingerprint script does not cover roles. Production probably has NO lu_app role, so the grants in a7d2e5b8c1f4 (wrapped in IF EXISTS) were skipped. Check read-only (does lu_app exist, how many grants), then create lu_app by hand and add the grants with a NEW migration or a reviewed manual GRANT. Never edit an applied migration.
- Deploy checklist: the 'apply migrations' step is now done on production. Creating lu_app, switching DATABASE_URL to lu_app, and the rest are still open.
- Safety: alembic reads the DATABASE_URL environment variable first and falls back to api/.env, which holds PRODUCTION. Before ANY alembic or seed command, print the masked host and confirm it. Hosts to avoid: ep-curly-band (production), ep-mute-pond (CI test). Consider renaming the production line in .env so it cannot be reached by accident.
- Env file pattern: a file with 'export DATABASE_URL=...' (the word export is required), then source it, then the masked-host check, then delete the file.

Throwaway rehearsal database (Neon project lu-rehearsal-2): created empty, lu_app created by hand (password generated locally, saved only to ~/lu_app.pw mode 600, delete after use), alembic upgrade head to e6a0d4b8f2c3, lu_app has 47 grants. Seeding the 47 universities was NOT yet confirmed. An earlier throwaway project held 4 test ballots (append-only, undeletable): discard it.

Next, in order:
1. Check lu_app on production (see INCIDENT) and decide the fix.
2. Seed the throwaway database (47 rows expected), verify with SELECT count(*) FROM public_university_list(). Fix the seed script guard.
3. Start the backend against the throwaway database in dev mode (no Resend key, so import returns activation tokens), as lu_app if possible. Needs docs/REHEARSAL.md and .env.example (not yet read this session).
4. Import one test student, log in from the LU Vote app on the phone.
5. Run api/scripts/rehearsal.py, then independent security review, as listed above.

Working rules learned: inside proot Ubuntu, ~ is /root; use /data/data/com.termux/files/home/lu-connect-voting/api there. The venv works only in Ubuntu. Node and git run in plain Termux. The CI run on 58d5e29 is 377 passed.

## Update 2026-12-07 (late): incident resolved, throwaway backend, first phone login

INCIDENT RESOLVED. Production (ep-curly-band) is at head e6a0d4b8f2c3 (accidental upgrade, see above). Production had NO lu_app role, so the grants skipped by the IF EXISTS guards were never applied. Fixed by hand: created lu_app (NOSUPERUSER NOBYPASSRLS, password generated locally, saved to ~/lu_prod.pw in Ubuntu, mode 600; move it to Render at deploy, then delete the file) and ran api/scripts/grant_lu_app.py --yes (17 tables, 6 functions). The production grants dump matched the throwaway database line for line.
- api/scripts/grant_lu_app.py (commit 40f0a2a): grants only, never creates the role, reads the lists from the migration files plus trustee_signatures, election_results, audit_log and public_university_list(). Modes: --dump (read only), --yes. Prints the masked host first.
- ALSO BY ACCIDENT: the 47 universities were seeded into PRODUCTION (the old seed guard compared against the session DATABASE_URL, which was the throwaway). Production now holds 49 universities: the 47 plus two old test rows, Test Uni A (17 members) and Test Uni B (1 member), from 2026-12-03. Not deleted (RESTRICT keys). They show in the picker.
- seed_universities.py guard now reads the production URL from api/.env (tested: production refused, throwaway allowed).
- DECISION: before deploy, create a FRESH production Neon project and run everything once on purpose (migrations, lu_app role, grant_lu_app.py, seed), instead of cleaning this one.

Throwaway rehearsal database (Neon, ep-aged-waterfall): empty project, lu_app created, migrated to e6a0d4b8f2c3, 47 universities seeded. The earlier throwaway (ep-nameless-shadow) held 4 undeletable test ballots: discard it.
Run the backend on it (Ubuntu, from /data/data/com.termux/files/home/lu-connect-voting/api): source ~/throwaway.env and ~/throwaway-backend.env with set -a, check the masked host, then uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers. ~/throwaway-backend.env holds fresh RS256 keys and an ID-hash secret (made by ~/make-backend-env.py). LU_RESEND_API_KEY must stay empty (dev mode: import returns activation tokens, no email). The server runs as the owner role, not lu_app, so RLS is not yet exercised in the phone test.
Test student: ~/import-test-student.py <email> (run with PYTHONPATH=. from api/) creates a founding admin for slug ku and imports one student, printing the activation token. Founding admins are created by hand until M9.
RESULT: the phone app logged in against it (picker, activation token, Elections screen). Real email is NOT set up: no Resend key, no verified sending domain, LU_STUDENT_LINK_BASE_URL empty (the email then shows the raw token). The email text still says 'LU-Connect Voting'.
docs/REHEARSAL.md and api/scripts/rehearsal.py do NOT exist in the repo: rehearsal.patch was never applied.

Working rules: inside proot Ubuntu ~ is /root, use the full /data/data/com.termux/files/home path. Never run alembic or seed before printing the masked host: an unset DATABASE_URL falls back to api/.env, which is PRODUCTION. Never show a script without the cat > file << 'EOF' line that saves it.

Next, in order:
1. Front end: election list, ballot, receipt screens (see the front-end MILESTONES). Needs an election in 'voting' on the throwaway backend.
2. Find or recreate the rehearsal patch, then run the ceremony rehearsal on the throwaway database.
3. Real email: Resend account, verified domain, key in Render only.
4. Independent security review, TOTP 2FA, deploy on a fresh production project.
