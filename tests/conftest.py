"""Pin tests to temp SQLite with auth disabled.

Even if the shell has DATABASE_URL / API_KEY / JWT_SECRET exported
(e.g. pointing at Supabase), the test suite must never run against
that database or behind the auth gate. Auth tests re-enable the gate
per-test with monkeypatch; Postgres SQL translation is covered by
unit tests in test_postgres_auth.py.
"""
import os

for _var in ("DATABASE_URL", "API_KEY", "JWT_SECRET",
             "JWT_AUDIENCE", "JWT_ISSUER"):
    os.environ.pop(_var, None)
