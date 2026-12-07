"""Excluded transactions are hidden from every query, in one place.

A person can exclude an imported transaction (a duplicate, a transfer between their own
accounts, a refund pair) instead of deleting it. Rather than adding a filter to every query in
the tools, metrics and services, this hook adds it to every ORM SELECT that touches
`Transaction`, including sums, joins and subqueries. The Transactions page, which shows
excluded rows so they can be included again, opts out with
`.execution_options(include_excluded=True)`.
"""

from sqlalchemy import event
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

from app.db.models import Transaction

INCLUDE_EXCLUDED = "include_excluded"


@event.listens_for(Session, "do_orm_execute")
def _hide_excluded(state: ORMExecuteState) -> None:
    if not state.is_select or state.execution_options.get(INCLUDE_EXCLUDED, False):
        return
    state.statement = state.statement.options(
        with_loader_criteria(
            Transaction, lambda cls: cls.excluded_at.is_(None), include_aliases=True
        )
    )
