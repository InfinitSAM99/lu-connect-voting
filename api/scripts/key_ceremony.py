"""
Trustee key ceremony and counting. NEEDS INDEPENDENT SECURITY REVIEW.

Run from api/ on an offline machine with only `cryptography` installed:

  PYTHONPATH=. python scripts/key_ceremony.py generate --out ceremony-out
  # upload ceremony-out/public.json with PUT /elections/{id}/key, test the key,
  # then two trustees sign the key fingerprint (voting cannot open without it):
  PYTHONPATH=. python scripts/key_ceremony.py sign --kind key \
      --trustee-file trustee-1.txt --election-id ID --fingerprint KEYFP \
      --out key-sig-1.txt
  # at close, two trustees each sign the published observer fingerprint:
  PYTHONPATH=. python scripts/key_ceremony.py sign --trustee-file trustee-1.txt \
      --election-id ID --observer-fingerprint HEX --out sig-1.txt
  PYTHONPATH=. python scripts/key_ceremony.py tally --ballots ballots.txt \
      --election-id ID --observer-fingerprint HEX --public-key B64 \
      --public-json ceremony-out/public.json --signatures sig-1.txt sig-3.txt \
      --shares trustee-1.txt trustee-3.txt

The private key is never written to disk and never printed. generate
prints the public key and its fingerprint (upload the public key with
PUT /elections/{id}/key), and writes one file per trustee.
"""
import argparse
import base64
import hashlib
import json
import os
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from app.core import key_split, signing, tally


def _public(priv: X25519PrivateKey) -> bytes:
    return priv.public_key().public_bytes_raw()


def _write_private(path: Path, text: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(text)


def generate(out: Path) -> int:
    if out.exists() and any(out.iterdir()):
        print("Refusing: output folder is not empty.", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    priv = X25519PrivateKey.generate()
    pub = _public(priv)
    secret = priv.private_bytes_raw()
    set_id, shares = key_split.split(secret)
    fingerprint = hashlib.sha256(pub).hexdigest()

    # Self-test: every pair of trustees must recover this exact key.
    for a, b in ((1, 2), (1, 3), (2, 3)):
        got = X25519PrivateKey.from_private_bytes(
            key_split.combine(shares[a] + shares[b]))
        assert _public(got) == pub, "split self-test failed"
    for t in (1, 2, 3):
        try:
            key_split.combine(shares[t])
            raise AssertionError("one trustee could open the key")
        except key_split.ShareError:
            pass

    sign_keys = {t: signing.new_keypair() for t in (1, 2, 3)}

    for t, lines in shares.items():
        header = (f"# LU trustee {t} of 3 - ceremony {set_id}\n"
                  f"# Key fingerprint {fingerprint}\n"
                  "# Keep offline. Any two trustees together can open the "
                  "ballots. Never share, photograph or back up to the cloud.\n")
        sign_line = signing.encode_private(set_id, t, sign_keys[t][0])
        _write_private(out / f"trustee-{t}.txt",
                       header + "\n".join(lines) + "\n" + sign_line + "\n")
    (out / "public.json").write_text(json.dumps({
        "ceremony": set_id,
        "public_key": base64.b64encode(pub).decode(),
        "fingerprint": fingerprint,
        "trustee_signing_keys": {
            str(t): base64.b64encode(sign_keys[t][1]).decode() for t in (1, 2, 3)
        },
    }, indent=2) + "\n")
    print(f"ceremony    {set_id}")
    print(f"public_key  {base64.b64encode(pub).decode()}")
    print(f"fingerprint {fingerprint}")
    print(f"Wrote trustee-1..3.txt and public.json to {out}. "
          "Hand each trustee only their own file.")
    return 0


def _read_shares(paths: list[Path]) -> list[str]:
    lines = []
    for p in paths:
        lines += [ln.strip() for ln in p.read_text().splitlines()
                  if ln.startswith(key_split.PREFIX)]
    return lines


def run_sign(args) -> int:
    try:
        lines = [ln.strip() for ln in args.trustee_file.read_text().splitlines()
                 if ln.startswith(signing.KEY_PREFIX)]
        if len(lines) != 1:
            print("STOP: the trustee file has no signing key.", file=sys.stderr)
            return 3
        line = signing.sign(lines[0], args.election_id,
                            args.observer_fingerprint, args.kind)
    except (signing.SignatureError, OSError) as exc:
        print(f"STOP: {exc}", file=sys.stderr)
        return 3
    if args.out:
        args.out.write_text(line + "\n")
    else:
        print(line)
    return 0


def _read_signatures(paths: list[Path]) -> list[str]:
    lines = []
    for p in paths:
        lines += [ln.strip() for ln in p.read_text().splitlines()
                  if ln.startswith(signing.SIG_PREFIX)]
    return lines


def run_tally(args) -> int:
    try:
        ciphertexts = tally.read_ballots(args.ballots.read_text().splitlines())
        got = tally.observer_fingerprint(args.election_id, ciphertexts)
        if got != args.observer_fingerprint:
            print("STOP: these ballots do not match the published observer "
                  "fingerprint.", file=sys.stderr)
            return 3
        public = json.loads(args.public_json.read_text())
        signed = signing.verify(
            _read_signatures(args.signatures),
            public.get("trustee_signing_keys", {}),
            public.get("ceremony", ""), args.election_id,
            args.observer_fingerprint)
        print(f"Fingerprint signed by trustees {', '.join(signed)}.",
              file=sys.stderr)
        priv = X25519PrivateKey.from_private_bytes(
            key_split.combine(_read_shares(args.shares)))
        if base64.b64encode(_public(priv)).decode() != args.public_key:
            print("STOP: recovered key does not match the election's public "
                  "key.", file=sys.stderr)
            return 3
        structure = json.loads(args.structure.read_text())
        result = tally.tally(args.election_id, priv, ciphertexts, structure)
        result["observer_fingerprint"] = args.observer_fingerprint
        print("Result digest (trustees sign this with --kind result): "
              + tally.result_digest(result), file=sys.stderr)
    except (key_split.ShareError, signing.SignatureError, tally.TallyError,
            ValueError, OSError) as exc:
        print(f"STOP: {exc}", file=sys.stderr)
        return 3
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate")
    g.add_argument("--out", type=Path, required=True)
    t = sub.add_parser("tally")
    t.add_argument("--ballots", type=Path, required=True)
    t.add_argument("--election-id", required=True)
    t.add_argument("--observer-fingerprint", required=True)
    t.add_argument("--public-key", required=True)
    t.add_argument("--public-json", type=Path, required=True)
    t.add_argument("--structure", type=Path, required=True)
    t.add_argument("--signatures", type=Path, nargs="+", required=True)
    t.add_argument("--shares", type=Path, nargs="+", required=True)
    sg = sub.add_parser("sign")
    sg.add_argument("--trustee-file", type=Path, required=True)
    sg.add_argument("--election-id", required=True)
    sg.add_argument("--observer-fingerprint", "--fingerprint",
                    dest="observer_fingerprint", required=True)
    sg.add_argument("--kind", choices=("close", "key", "result"), default="close")
    sg.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    if args.cmd == "generate":
        return generate(args.out)
    return run_sign(args) if args.cmd == "sign" else run_tally(args)


if __name__ == "__main__":
    sys.exit(main())
