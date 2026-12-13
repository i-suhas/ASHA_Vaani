"""supabase/rls.sql: a non-privileged role (like Supabase anon/authenticated) can read or write nothing,
even when it has been granted table privileges; the owner (API) keeps access. Runs inside a rolled-back transaction."""
import pathlib
import uuid

import pytest
from sqlalchemy import text

from app.db import engine

SQL = (pathlib.Path(__file__).resolve().parents[2] / "supabase/rls.sql").read_text()


def test_deny_all_for_non_owner_roles(world):
    role = "rls_probe_" + uuid.uuid4().hex[:8]
    with engine().connect() as c:
        tx = c.begin()
        try:
            c.execute(text(f"CREATE ROLE {role} NOLOGIN NOSUPERUSER NOBYPASSRLS"))
            c.execute(text(f"GRANT USAGE ON SCHEMA public TO {role}"))
            c.execute(text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role}"))  # worst case: someone granted everything
            owner_before = c.execute(text("SELECT count(*) FROM patients")).scalar()
            c.connection.driver_connection.execute(SQL)  # raw psycopg: the SQL uses format(%I)
            assert owner_before > 0
            assert c.execute(text("SELECT count(*) FROM patients")).scalar() == owner_before  # owner/API unaffected
            c.execute(text(f"SET LOCAL ROLE {role}"))
            for t in ("patients", "visits", "users", "households", "voice_commands", "action_plans", "alerts"):
                assert c.execute(text(f"SELECT count(*) FROM {t}")).scalar() == 0, t
            assert c.execute(text("UPDATE users SET role = 'admin'")).rowcount == 0  # RLS: no visible rows to update
            assert c.execute(text("DELETE FROM patients")).rowcount == 0
            with pytest.raises(Exception, match="row-level security"):
                with c.begin_nested():
                    c.execute(text("INSERT INTO villages (id, name, district, state) VALUES (gen_random_uuid(), 'x', 'x', 'x')"))
        finally:
            tx.rollback()
