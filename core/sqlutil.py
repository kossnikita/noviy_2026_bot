from __future__ import annotations

from typing import Any, Optional, Sequence

from sqlalchemy import Table
from sqlalchemy.orm import Session


def insert_on_conflict_do_nothing(
    s: Session,
    model: Any,
    values: dict[str, Any],
    *,
    index_elements: Optional[Sequence[str]] = None,
    returning: Any = None,
):
    """Dialect-aware INSERT ... ON CONFLICT DO NOTHING.

    Returns the SQLAlchemy Result, or for convenience use
    ``insert_and_return_scalar`` when a single RETURNING column is needed.
    """
    dialect = s.get_bind().dialect.name
    table: Table = model.__table__ if hasattr(model, "__table__") else model
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as dialect_insert
    elif dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert as dialect_insert
    else:  # pragma: no cover - fallback for other dialects
        from sqlalchemy import insert as dialect_insert

    stmt: Any = dialect_insert(table).values(**values)
    if hasattr(stmt, "on_conflict_do_nothing"):
        if index_elements:
            stmt = stmt.on_conflict_do_nothing(index_elements=list(index_elements))
        else:
            stmt = stmt.on_conflict_do_nothing()
    if returning is not None:
        stmt = stmt.returning(returning)
    return s.execute(stmt)


def insert_and_return_scalar(
    s: Session,
    model: Any,
    values: dict[str, Any],
    *,
    column: Any,
    index_elements: Optional[Sequence[str]] = None,
):
    res = insert_on_conflict_do_nothing(
        s, model, values, index_elements=index_elements, returning=column
    )
    return res.scalar_one_or_none()
