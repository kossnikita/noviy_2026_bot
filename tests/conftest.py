import pytest
from core.db import create_db
from core.models import Base


@pytest.fixture()
def db():
    # In-memory DB for fast, isolated tests.
    db = create_db(
        database_url="sqlite+pysqlite:///:memory:", db_path=":memory:"
    )
    Base.metadata.create_all(db.engine)
    return db
