"""Full election rehearsal against a THROWAWAY database.

Runs one whole election the way a real one would run, with the real
scripts and the real app, and checks the outcome at every step:

  ceremony (key_ceremony.py generate) -> election, positions, candidates ->
  key upload, challenge, two trustee key signatures -> voting opens ->
  four students vote (three real ballots sealed on the "phone", one garbage
  ballot) -> real wait until ends_at -> close (sealing trigger) ->
  observer report -> two trustee close signatures -> export_ballots.py ->
  key_ceremony.py tally (two trustees) -> submit result -> two trustee
  result signatures -> certify -> public results page -> audit log.

Nothing is mocked. The ONLY shortcut: right before voting opens the script
sets starts_at/ends_at by SQL, because a real window is days long and this
one is seconds (the API has no endpoint to edit dates).

SAFETY: votes cannot be deleted (append-only), so use a database you can
throw away: a new Neon project or branch with `alembic upgrade head`
applied. It refuses the production endpoint named in MILESTONES.md.

Usage (from api/, venv active):

    export LU_REHEARSAL_DATABASE_URL='postgresql+psycopg://...throwaway...'
    python scripts/rehearsal.py            # asks you to confirm the host
    python scripts/rehearsal.py --window 90 --yes

The URL is never printed. Exit code 0 means every check passed.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

API_DIR = Path(__file__).resolve().parents[1]
FORBIDDEN_HOSTS = ("ep-curly-band",)      # production (MILESTONES.md)

CHECKS: list[tuple[bool, str]] = []


def say(msg: str) -> None:
    print(msg, flush=True)


def check(ok: bool, label: str) -> None:
    CHECKS.append((bool(ok), label))
    say(("  PASS  " if ok else "  FAIL  ") + label)


def must(r, *codes: int):
    """Stop the rehearsal if a call did not return an expected status."""
    if r.status_code not in codes:
        say(f"\nSTOP: {r.request.method} {r.request.url.path} returned "
            f"{r.status_code}: {r.text[:400]}")
        sys.exit(2)
    return r


def run_script(name: str, *args: str, env_extra: dict | None = None):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(API_DIR)
    env.update(env_extra or {})
    p = subprocess.run([sys.executable, str(API_DIR / "scripts" / name), *args],
                       capture_output=True, text=True, env=env, cwd=API_DIR)
    return p


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", type=int, default=90,
                    help="seconds the voting window stays open (default 90)")
    ap.add_argument("--yes", action="store_true", help="skip the host question")
    args = ap.parse_args()

    url = os.environ.get("LU_REHEARSAL_DATABASE_URL", "")
    if not url.startswith("postgresql+psycopg://"):
        say("Set LU_REHEARSAL_DATABASE_URL (postgresql+psycopg://...) first.")
        return 2
    host = urlparse(url.replace("postgresql+psycopg", "postgresql", 1)).hostname or ""
    if any(h in host for h in FORBIDDEN_HOSTS):
        say("REFUSING: that is the production database.")
        return 2
    say(f"Database host: {host}")
    if not args.yes and input("Throwaway database? Type 'yes' to run: ") != "yes":
        return 2

    # The app reads its settings at import time: point it at the rehearsal DB
    # (environment variables beat .env) and switch the per-IP limits off.
    os.environ["DATABASE_URL"] = url
    os.environ["LU_EXPORT_DATABASE_URL"] = url
    os.environ["LU_RATE_LIMIT_ENABLED"] = "false"
    os.environ["LU_ENV"] = "development"
    sys.path.insert(0, str(API_DIR))

    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session

    from app.core import ballot_crypto, ballot_format, key_split, security, tally
    from app.main import app
    from app.services import student_auth_service

    engine = create_engine(url, pool_pre_ping=True)
    client = TestClient(app)
    work = Path(tempfile.mkdtemp(prefix="lu-rehearsal-"))
    say(f"Working folder: {work}\n")

    # ---------------------------------------------------------------- 1
    say("1. Key ceremony (real script)")
    cer = work / "ceremony"
    p = run_script("key_ceremony.py", "generate", "--out", str(cer))
    check(p.returncode == 0, "key_ceremony.py generate")
    if p.returncode:
        say(p.stderr)
        return 2
    public = json.loads((cer / "public.json").read_text())
    fingerprint = public["fingerprint"]

    # ---------------------------------------------------------------- 2
    say("\n2. University, founding admin, students")
    uni, admin = uuid.uuid4(), uuid.uuid4()
    with engine.begin() as db:
        db.execute(text("INSERT INTO universities (id, name, slug, country) "
                        "VALUES (:i, 'Rehearsal University', :s, 'KE')"),
                   {"i": uni, "s": f"rehearsal-{uni.hex[:8]}"})
        db.execute(text(
            "INSERT INTO university_members (id, university_id, email, full_name, "
            "role, status, is_founding_admin) VALUES (:i, :u, :e, "
            "'Founding Admin', 'admin', 'active', true)"),
            {"i": admin, "u": uni, "e": f"admin-{admin.hex[:8]}@example.org"})
    students = [uuid.uuid4() for _ in range(4)]
    with engine.begin() as db:
        for n, sid in enumerate(students):
            db.execute(text(
                "INSERT INTO university_members (id, university_id, email, "
                "full_name, role, status, is_founding_admin, admission_number, "
                "course) VALUES (:i, :u, :e, :n, 'student', 'pending', false, "
                ":a, 'Math')"),
                {"i": sid, "u": uni, "e": f"s{n}-{sid.hex[:8]}@example.org",
                 "n": f"Student {n}", "a": f"R{sid.hex[:6]}"})
    admin_h = {"Authorization": "Bearer " + security.sign_access_token(
        member_id=str(admin), university_id=str(uni), role="admin",
        is_founding_admin=True)}
    student_h = []
    for sid in students:                       # the real activation path
        with Session(engine) as db:
            token = student_auth_service.issue_activation_token(db, member_id=sid)
            db.commit()
        r = must(client.post("/auth/student/activate", json={"token": token}), 200)
        student_h.append({"Authorization": "Bearer " + r.json()["access_token"]})
    check(len(student_h) == 4, "four students activated through /auth/student/activate")

    # ---------------------------------------------------------------- 3
    say("\n3. Election, positions, candidates")
    future = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 86400))
    later = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 2 * 86400))
    r = must(client.post("/elections", headers=admin_h, json={
        "name": "Rehearsal election", "starts_at": future, "ends_at": later}), 201)
    eid = r.json()["id"]
    pos = {}
    for key, title, order, required in (("p1", "President", 1, True),
                                        ("p2", "Treasurer", 2, False)):
        r = must(client.post(f"/elections/{eid}/positions", headers=admin_h, json={
            "title": title, "display_order": order, "is_required": required}), 201)
        pos[key] = r.json()["id"]
    cand = {}
    for key, pkey, num, name in (("c1", "p1", 1, "Alice Mwangi"),
                                 ("c1b", "p1", 2, "Brian Otieno"),
                                 ("c2", "p2", 1, "Carol Wanjiru")):
        r = must(client.post(f"/candidates/elections/{eid}/positions/{pos[pkey]}",
                             headers=admin_h,
                             json={"candidate_number": num, "full_name": name}), 201)
        cand[key] = r.json()["id"]
        must(client.patch(
            f"/candidates/elections/{eid}/positions/{pos[pkey]}/{cand[key]}/status",
            headers=admin_h, json={"status": "approved"}), 200)
    for st in ("nominations", "scheduled"):
        must(client.patch(f"/elections/{eid}/status", headers=admin_h,
                          json={"status": st}), 200)
    check(True, "election created, 2 positions, 3 approved candidates, scheduled")

    # ---------------------------------------------------------------- 4
    say("\n4. Election key: upload, challenge, two trustee signatures")
    url_e = f"/elections/{eid}"
    must(client.put(url_e + "/key", headers=admin_h, json={
        "public_key": public["public_key"], "ceremony": public["ceremony"],
        "trustee_signing_keys": public["trustee_signing_keys"]}), 200)
    sealed = must(client.post(url_e + "/key/challenge", headers=admin_h), 200
                  ).json()["challenge"]

    def read_shares(*trustees: int) -> list[str]:
        lines: list[str] = []
        for t in trustees:
            lines += [ln.strip() for ln in
                      (cer / f"trustee-{t}.txt").read_text().splitlines()
                      if ln.startswith(key_split.PREFIX)]
        return lines

    # Two trustees together recover the key and answer the challenge.
    priv = X25519PrivateKey.from_private_bytes(key_split.combine(read_shares(1, 2)))
    answer = ballot_crypto.open_sealed(
        priv, base64.b64decode(sealed),
        ballot_crypto.context("challenge", eid)).decode()
    r = must(client.post(url_e + "/key/verify", headers=admin_h,
                         json={"answer": answer}), 200)
    check(r.json().get("tested") is True, "two trustees opened the key challenge")

    def sign(trustee: int, kind: str, subject: str) -> str:
        out = work / f"sig-{kind}-{trustee}.txt"
        p = run_script("key_ceremony.py", "sign",
                       "--trustee-file", str(cer / f"trustee-{trustee}.txt"),
                       "--election-id", eid, "--fingerprint", subject,
                       "--kind", kind, "--out", str(out))
        if p.returncode:
            say(f"STOP: sign failed: {p.stderr}")
            sys.exit(2)
        return out.read_text().strip()

    for t in (1, 2):
        must(client.post(url_e + "/signatures", headers=admin_h, json={
            "kind": "key", "signature": sign(t, "key", fingerprint)}), 200)
    check(True, "trustees 1 and 2 signed the key fingerprint (real script)")
    pub = must(client.get(url_e + "/key"), 200).json()
    check(pub["fingerprint"] == fingerprint and len(pub["key_attestations"]) == 2,
          "public key page shows the fingerprint and two attestations")

    # ---------------------------------------------------------------- 5
    say(f"\n5. Open voting (window {args.window} s) and vote")
    with engine.begin() as db:                  # the one shortcut, see docstring
        db.execute(text(
            "UPDATE elections SET starts_at = now() - interval '5 seconds', "
            f"ends_at = now() + interval '{int(args.window)} seconds' "
            "WHERE id = :e"), {"e": eid})
    must(client.patch(url_e + "/status", headers=admin_h,
                      json={"status": "voting"}), 200)
    pub_raw = base64.b64decode(pub["public_key"])
    n_pos = 2

    def seal(ballot: dict) -> str:
        plain = ballot_format.pad(ballot_format.canonical(ballot), n_pos)
        blob = ballot_crypto.seal(pub_raw, plain, ballot_crypto.context("ballot", eid))
        return base64.b64encode(blob).decode()

    ballots = [
        {pos["p1"]: cand["c1"], pos["p2"]: cand["c2"]},
        {pos["p1"]: cand["c1b"], pos["p2"]: None},
        {pos["p1"]: cand["c1"], pos["p2"]: None},
    ]
    receipts = []
    for h, b in zip(student_h, ballots):
        r = must(client.post(url_e + "/vote/sealed", headers=h,
                             json={"ballot": seal(b)}), 201)
        receipts.append(r.json()["receipt"])
    garbage = base64.b64encode(os.urandom(ballot_format.sealed_size(n_pos))).decode()
    must(client.post(url_e + "/vote/sealed", headers=student_h[3],
                     json={"ballot": garbage}), 201)
    check(all(x.startswith("LU-") for x in receipts), "four ballots accepted, receipts issued")
    r = client.post(url_e + "/vote/sealed", headers=student_h[0],
                    json={"ballot": seal(ballots[0])})
    check(r.status_code == 409, "a second vote by the same student is refused (409)")
    r = client.post(url_e + "/receipts/check", json={"receipt": receipts[0]})
    check(r.status_code == 200 and r.json().get("found") is True,
          "receipt check finds a real receipt")
    check(client.get(url_e + "/observer").status_code == 409,
          "observer report is closed to the public while voting runs")
    r = client.patch(url_e + "/status", headers=admin_h, json={"status": "closed"})
    check(r.status_code == 409, "closing before ends_at is refused")

    # ---------------------------------------------------------------- 6
    say("\n6. Wait for ends_at, close, seal")
    while True:
        with engine.connect() as db:
            over = db.execute(text("SELECT now() >= ends_at FROM elections "
                                   "WHERE id = :e"), {"e": eid}).scalar_one()
        if over:
            break
        say("  ... voting still open")
        time.sleep(10)
    must(client.patch(url_e + "/status", headers=admin_h,
                      json={"status": "closed"}), 200)
    with engine.connect() as db:
        n_b = db.execute(text("SELECT count(*) FROM ballots WHERE election_id=:e"),
                         {"e": eid}).scalar_one()
        n_p = db.execute(text("SELECT count(*) FROM voter_participation "
                              "WHERE election_id=:e"), {"e": eid}).scalar_one()
        xmins = db.execute(text(
            "SELECT count(DISTINCT x) FROM (SELECT xmin::text AS x FROM ballots "
            "WHERE election_id=:e UNION ALL SELECT xmin::text FROM "
            "voter_participation WHERE election_id=:e) t"), {"e": eid}).scalar_one()
    check((n_b, n_p) == (4, 4), "after close: 4 ballots and 4 participation rows kept")
    check(xmins == 1, "sealed: ballots and participation share one transaction id")

    # ---------------------------------------------------------------- 7
    say("\n7. Observer report, close signatures, export")
    obs = must(client.get(url_e + "/observer"), 200).json()
    obs_fp = obs["fingerprint"]
    check(obs.get("ballot_count") == 4 and obs.get("participation_count") == 4,
          "observer report is public: 4 ballots, 4 participation rows")
    sig_files = []
    for t in (1, 3):
        line = sign(t, "close", obs_fp)
        must(client.post(url_e + "/signatures", headers=admin_h,
                         json={"kind": "close", "signature": line}), 200)
        sig_files.append(work / f"sig-close-{t}.txt")
    check(True, "trustees 1 and 3 signed the observer fingerprint")
    ballots_file, structure = work / "ballots.txt", work / "structure.json"
    p = run_script("export_ballots.py", eid, "--out", str(ballots_file),
                   "--structure", str(structure),
                   env_extra={"LU_EXPORT_DATABASE_URL": url})
    check(p.returncode == 0 and ballots_file.exists(), "export_ballots.py (real script)")
    if p.returncode:
        say(p.stderr)
        return 2
    check(len(ballots_file.read_text().split()) == 4, "export holds 4 ciphertext lines")

    # ---------------------------------------------------------------- 8
    say("\n8. Count with two trustees (real script)")
    p = run_script("key_ceremony.py", "tally",
                   "--ballots", str(ballots_file), "--election-id", eid,
                   "--observer-fingerprint", obs_fp,
                   "--public-key", public["public_key"],
                   "--public-json", str(cer / "public.json"),
                   "--structure", str(structure),
                   "--signatures", *map(str, sig_files),
                   "--shares", str(cer / "trustee-1.txt"), str(cer / "trustee-3.txt"))
    check(p.returncode == 0, "tally ran: fingerprint, signatures and key all matched")
    if p.returncode:
        say(p.stderr)
        return 2
    result = json.loads(p.stdout)
    check((result["ballots"], result["valid"], result["spoiled"]) == (4, 3, 1),
          "4 ballots: 3 valid, 1 spoiled")
    p1c = result["positions"][pos["p1"]]
    p2c = result["positions"][pos["p2"]]
    check(p1c["candidates"] == {cand["c1"]: 2, cand["c1b"]: 1},
          "President: Alice 2, Brian 1")
    check(p2c["candidates"] == {cand["c2"]: 1} and p2c["skipped"] == 2,
          "Treasurer: Carol 1, skipped 2")

    # ---------------------------------------------------------------- 9
    say("\n9. Submit result, trustee result signatures, certify, public page")
    digest = tally.result_digest(result)
    r = must(client.post(url_e + "/results", headers=admin_h,
                         json={"result": result}), 200)
    check(r.json()["digest"] == digest and r.json()["recorded"] is True,
          "server accepted the result and its digest matches the script's")
    check(client.get(url_e + "/results").status_code == 404,
          "results are not public before certification")
    r = client.patch(url_e + "/status", headers=admin_h, json={"status": "certified"})
    check(r.status_code == 409, "certifying without signatures is refused")
    for t in (1, 2):
        must(client.post(url_e + "/signatures", headers=admin_h, json={
            "kind": "result", "signature": sign(t, "result", digest),
            "subject": digest}), 200)
    must(client.patch(url_e + "/status", headers=admin_h,
                      json={"status": "certified"}), 200)
    page = must(client.get(url_e + "/results"), 200).json()
    check(page["digest"] == digest and page["result"] == result,
          "public results page matches the counted result")
    check(sorted(s["trustee"] for s in page["signatures"]) == [1, 2],
          "public results page carries two trustee signatures")

    # --------------------------------------------------------------- 10
    say("\n10. Audit log")
    log = must(client.get("/audit", headers=admin_h, params={"limit": 200}), 200).json()
    actions = {e["action"] for e in log["entries"]}
    for a in ("election.created", "election.voting_opened", "key.uploaded",
              "key.tested", "signature.recorded", "result.submitted",
              "election.status_changed"):
        check(a in actions, f"audit log has {a}")
    snap = next((e for e in log["entries"] if e["action"] == "election.voting_opened"), None)
    names = [c["full_name"] for p in (snap or {"detail": {"positions": []}})["detail"]["positions"]
             for c in p["candidates"]]
    check(sorted(names) == ["Alice Mwangi", "Brian Otieno", "Carol Wanjiru"],
          "candidate snapshot lists the three approved candidates")

    bad = [label for ok, label in CHECKS if not ok]
    say(f"\n{len(CHECKS) - len(bad)} of {len(CHECKS)} checks passed.")
    if bad:
        say("FAILED:\n  " + "\n  ".join(bad))
        return 1
    say("REHEARSAL PASSED. The trustee files are in the working folder above; "
        "delete it when you are done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
