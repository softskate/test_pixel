from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

MAX_AMOUNT = 2**63 - 1
Amount = Annotated[int, Field(strict=True, gt=0, le=MAX_AMOUNT, description="Сумма в дирамах")]


class CreateUser(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00]+$"
        ),
    ]


class Wallet(BaseModel):
    id: UUID
    user_id: UUID
    balance: int


class User(BaseModel):
    id: UUID
    name: str
    wallet: Wallet


class Deposit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: Amount


class Transfer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sender_id: UUID
    recipient_id: UUID
    amount: Amount

    @model_validator(mode="after")
    def different_wallets(self) -> Self:
        if self.sender_id == self.recipient_id:
            raise ValueError("Sender and recipient must be different wallets")
        return self


class Operation(BaseModel):
    id: int
    sender_id: UUID | None
    recipient_id: UUID
    amount: Amount
    created_at: datetime


class HistoryItem(Operation):
    kind: Literal["deposit", "incoming", "outgoing"]


class HistoryPage(BaseModel):
    items: list[HistoryItem]
    next_cursor: int | None


class ErrorCode(StrEnum):
    NOT_FOUND = "wallet_not_found"
    INSUFFICIENT = "insufficient_funds"
    OVERFLOW = "balance_limit_exceeded"
    KEY_CONFLICT = "idempotency_key_conflict"


class ErrorResponse(BaseModel):
    detail: ErrorCode
