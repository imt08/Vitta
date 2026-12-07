"""The Transactions page (app/services/transactions.py).

GET    /v1/transactions          a month (or a search across months), grouped by day
GET    /v1/transactions/{id}     one transaction with its original sources
POST   /v1/transactions          a manual entry (cash by default)
PATCH  /v1/transactions/{id}     rename, recategorise (optionally for the merchant), note,
                                 exclude or include; amount and date for manual entries
DELETE /v1/transactions/{id}     manual entries only
"""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db_session
from app.api.errors import APIError
from app.db.models import User
from app.domain.clock import now_ist, today_ist
from app.services.transactions import (
    Direction,
    ListQuery,
    NewTransaction,
    NotAllowed,
    TransactionDetail,
    TransactionEdit,
    TransactionList,
    TransactionNotFound,
    add_transaction,
    delete_transaction,
    edit_transaction,
    list_transactions,
    transaction_detail,
)

router = APIRouter(tags=["transactions"])

Session = Annotated[AsyncSession, Depends(get_db_session)]
CurrentUser = Annotated[User, Depends(get_current_user)]


def _not_found() -> APIError:
    return APIError(404, "transaction_not_found", "Transaction not found.")


@router.get("/transactions", response_model=TransactionList)
async def transactions(
    session: Session,
    user: CurrentUser,
    month: Annotated[date | None, Query(description="Any day in the month")] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    category: str | None = None,
    account_id: uuid.UUID | None = None,
    direction: Direction | None = None,
) -> TransactionList:
    query = ListQuery(
        month=month, q=q, category=category, account_id=account_id, direction=direction
    )
    return await list_transactions(user.id, query, session, today=today_ist())


@router.get("/transactions/{transaction_id}", response_model=TransactionDetail)
async def transaction(
    transaction_id: uuid.UUID, session: Session, user: CurrentUser
) -> TransactionDetail:
    try:
        return await transaction_detail(user.id, transaction_id, session)
    except TransactionNotFound as exc:
        raise _not_found() from exc


@router.post("/transactions", response_model=TransactionDetail, status_code=201)
async def add(entry: NewTransaction, session: Session, user: CurrentUser) -> TransactionDetail:
    try:
        result = await add_transaction(user.id, entry, session, now=now_ist())
    except TransactionNotFound as exc:
        raise APIError(404, "account_not_found", "Account not found.") from exc
    await session.commit()
    return result


@router.patch("/transactions/{transaction_id}", response_model=TransactionDetail)
async def edit(
    transaction_id: uuid.UUID, edit: TransactionEdit, session: Session, user: CurrentUser
) -> TransactionDetail:
    try:
        result = await edit_transaction(user.id, transaction_id, edit, session, now=now_ist())
    except TransactionNotFound as exc:
        raise _not_found() from exc
    except NotAllowed as exc:
        raise APIError(409, "not_allowed", str(exc)) from exc
    await session.commit()
    return result


@router.delete("/transactions/{transaction_id}", status_code=204)
async def remove(transaction_id: uuid.UUID, session: Session, user: CurrentUser) -> Response:
    try:
        await delete_transaction(user.id, transaction_id, session)
    except TransactionNotFound as exc:
        raise _not_found() from exc
    except NotAllowed as exc:
        raise APIError(409, "not_allowed", str(exc)) from exc
    await session.commit()
    return Response(status_code=204)
