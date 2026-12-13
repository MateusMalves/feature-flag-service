"""Real PostgreSQL check, gated on TEST_DATABASE_URL (CI provides it)."""

import os

import pytest
from sqlalchemy import create_engine, inspect

pytestmark = pytest.mark.postgres


@pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set"
)
def test_schema_applies_on_postgres():
    import app.models  # noqa: F401
    from app.db import Base

    engine = create_engine(os.environ["TEST_DATABASE_URL"])
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    tables = set(inspect(engine).get_table_names())
    assert {"flags", "rules", "overrides", "audit_log"} <= tables
