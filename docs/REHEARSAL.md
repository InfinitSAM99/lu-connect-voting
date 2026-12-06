# Election rehearsal

One command runs a whole election (ceremony, vote, close, count, certify) with
the real scripts against a **throwaway** database and checks every step.
Votes cannot be deleted, so never point it at production or at a database you
need to keep.

## One-time setup (Termux, Ubuntu, venv active)

1. In Neon create a NEW project (or branch) just for rehearsals. Copy its
   connection string; it must start `postgresql+psycopg://`.
2. Apply the schema to it (from `api/`):

   ```
   export LU_REHEARSAL_DATABASE_URL='postgresql+psycopg://...'
   DATABASE_URL="$LU_REHEARSAL_DATABASE_URL" alembic upgrade head
   DATABASE_URL="$LU_REHEARSAL_DATABASE_URL" alembic current
   ```

   `alembic current` must show `d5f9c3b7e1a2`. Never paste the URL into a chat.

## Run

```
cd api
export LU_REHEARSAL_DATABASE_URL='postgresql+psycopg://...'
python scripts/rehearsal.py            # shows the host, asks you to type yes
python scripts/rehearsal.py --window 120 --yes   # longer voting window
```

It takes about 2 to 4 minutes (the voting window is real time). Every step
prints PASS or FAIL; exit code 0 means every check passed. If it stops with
`STOP:`, send the message (not the URL).

## What it proves

Real `key_ceremony.py generate`, `sign` and `tally`, real `export_ballots.py`,
the real app and database triggers (early close refused, sealing at close),
phone-style sealed votes, student activation, double-vote refusal, receipt
check, observer report, trustee signatures at three points, result
consistency checks, certification gate, public results page, audit log and
the candidate snapshot.

The one shortcut: the script sets the election dates by SQL right before
voting opens (the API has no date edit), so the window lasts seconds.

## What it does not prove

Offline handling of trustee files by real people, the phone app's sealing
code (use `api/tests/vectors/ballot_v1.json` for that), production
role setup (`lu_app`, RLS: the script runs as the database owner), and an
independent security review.
