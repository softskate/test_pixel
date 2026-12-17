import os
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

from fastapi import FastAPI, Header, HTTPException, Query, Request
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app import service
from app.schemas import (
    MAX_AMOUNT,
    CreateUser,
    Deposit,
    ErrorCode,
    ErrorResponse,
    HistoryPage,
    Operation,
    Transfer,
    User,
    Wallet,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    with ConnectionPool(
        os.environ["DATABASE_URL"],
        kwargs={"row_factory": dict_row},
        min_size=1,
        max_size=12,
        open=False,
    ) as pool:
        pool.wait()
        app.state.pool = pool
        yield


app = FastAPI(title="Wallet API", version="1.0.0", lifespan=lifespan)
NOT_FOUND = {404: {"model": ErrorResponse, "description": "Wallet not found"}}
MONEY_ERRORS = {**NOT_FOUND, 409: {"model": ErrorResponse, "description": "Operation rejected"}}


def unwrap[T](result: T | ErrorCode) -> T:
    # Business rejections are replayable. Raise only after committing their record.
    if isinstance(result, ErrorCode):
        status = 404 if result == ErrorCode.NOT_FOUND else 409
        raise HTTPException(status_code=status, detail=result.value)
    return result


@app.post("/users", status_code=201)
def create_user(data: CreateUser, request: Request) -> User:
    with request.app.state.pool.connection() as db:
        return service.create_user(db, data.name)


@app.get("/wallets/{wallet_id}", responses=NOT_FOUND)
def get_wallet(wallet_id: UUID, request: Request) -> Wallet:
    with request.app.state.pool.connection() as db:
        result = service.get_wallet(db, wallet_id)
    return unwrap(result)


@app.post("/wallets/{wallet_id}/deposits", status_code=201, responses=MONEY_ERRORS)
def deposit(wallet_id: UUID, data: Deposit, request: Request) -> Operation:
    with request.app.state.pool.connection() as db:
        result = service.deposit(db, wallet_id, data.amount)
    return unwrap(result)


@app.post("/transfers", status_code=201, responses=MONEY_ERRORS)
def transfer(
    data: Transfer,
    request: Request,
    idempotency_key: Annotated[
        str, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[!-~]+$")
    ],
) -> Operation:
    with request.app.state.pool.connection() as db:
        result = service.transfer(db, idempotency_key, data)
    return unwrap(result)


@app.get("/wallets/{wallet_id}/operations", responses=NOT_FOUND)
def history(
    wallet_id: UUID,
    request: Request,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[int | None, Query(gt=0, le=MAX_AMOUNT)] = None,
) -> HistoryPage:
    with request.app.state.pool.connection() as db:
        result = service.history(db, wallet_id, limit, cursor)
    return unwrap(result)
