"""Each public function runs inside the caller's database transaction."""

from uuid import UUID

from psycopg import Connection
from psycopg.rows import DictRow

from app.schemas import (
    MAX_AMOUNT,
    ErrorCode,
    HistoryItem,
    HistoryPage,
    Operation,
    Transfer,
    User,
    Wallet,
)

type DB = Connection[DictRow]


def create_user(db: DB, name: str) -> User:
    user = db.execute("INSERT INTO users (name) VALUES (%s) RETURNING id, name", (name,)).fetchone()
    wallet = db.execute(
        "INSERT INTO wallets (user_id) VALUES (%s) RETURNING id, user_id, balance",
        (user["id"],),
    ).fetchone()
    return User(**user, wallet=wallet)


def get_wallet(db: DB, wallet_id: UUID) -> Wallet | ErrorCode:
    row = db.execute(
        "SELECT id, user_id, balance FROM wallets WHERE id = %s", (wallet_id,)
    ).fetchone()
    return Wallet(**row) if row else ErrorCode.NOT_FOUND


def _move_money(
    db: DB, sender_id: UUID | None, recipient_id: UUID, amount: int
) -> Operation | ErrorCode:
    wallet_ids = [recipient_id] if sender_id is None else [sender_id, recipient_id]
    # All writers lock the same rows in the same order, including reverse transfers.
    rows = db.execute(
        "SELECT id, balance FROM wallets WHERE id = ANY(%s) ORDER BY id FOR UPDATE",
        (wallet_ids,),
    )
    balances = {row["id"]: row["balance"] for row in rows}
    if len(balances) != len(wallet_ids):
        return ErrorCode.NOT_FOUND
    if sender_id is not None and balances[sender_id] < amount:
        return ErrorCode.INSUFFICIENT
    if balances[recipient_id] > MAX_AMOUNT - amount:
        return ErrorCode.OVERFLOW

    if sender_id is not None:
        db.execute("UPDATE wallets SET balance = balance - %s WHERE id = %s", (amount, sender_id))
    db.execute("UPDATE wallets SET balance = balance + %s WHERE id = %s", (amount, recipient_id))
    row = db.execute(
        """
        INSERT INTO operations (sender_id, recipient_id, amount)
        VALUES (%s, %s, %s) RETURNING *
        """,
        (sender_id, recipient_id, amount),
    ).fetchone()
    return Operation(**row)


def deposit(db: DB, wallet_id: UUID, amount: int) -> Operation | ErrorCode:
    return _move_money(db, None, wallet_id, amount)


def transfer(db: DB, key: str, data: Transfer) -> Operation | ErrorCode:
    payload = (data.sender_id, data.recipient_id, data.amount)
    # A concurrent duplicate waits for the owning transaction to commit or roll back.
    claimed = db.execute(
        """
        INSERT INTO transfer_requests (key, sender_id, recipient_id, amount)
        VALUES (%s, %s, %s, %s) ON CONFLICT (key) DO NOTHING RETURNING key
        """,
        (key, *payload),
    ).fetchone()
    if not claimed:
        # A new statement gets a fresh snapshot under READ COMMITTED.
        previous = db.execute("SELECT * FROM transfer_requests WHERE key = %s", (key,)).fetchone()
        if (previous["sender_id"], previous["recipient_id"], previous["amount"]) != payload:
            return ErrorCode.KEY_CONFLICT
        if previous["error_code"]:
            return ErrorCode(previous["error_code"])
        row = db.execute(
            "SELECT * FROM operations WHERE id = %s", (previous["operation_id"],)
        ).fetchone()
        return Operation(**row)

    result = _move_money(db, *payload)
    if isinstance(result, ErrorCode):
        db.execute("UPDATE transfer_requests SET error_code = %s WHERE key = %s", (result, key))
    else:
        db.execute(
            "UPDATE transfer_requests SET operation_id = %s WHERE key = %s", (result.id, key)
        )
    return result


def history(db: DB, wallet_id: UUID, limit: int, cursor: int | None) -> HistoryPage | ErrorCode:
    if get_wallet(db, wallet_id) == ErrorCode.NOT_FOUND:
        return ErrorCode.NOT_FOUND

    rows = db.execute(
        """
        SELECT *, CASE WHEN sender_id IS NULL THEN 'deposit' ELSE 'incoming' END AS kind
        FROM operations WHERE recipient_id = %(wallet)s AND id <= %(upper)s
        UNION ALL
        SELECT *, 'outgoing' AS kind
        FROM operations WHERE sender_id = %(wallet)s AND id <= %(upper)s
        ORDER BY id DESC LIMIT %(count)s
        """,
        {"wallet": wallet_id, "upper": cursor - 1 if cursor else MAX_AMOUNT, "count": limit + 1},
    ).fetchall()
    items = [HistoryItem(**row) for row in rows[:limit]]
    return HistoryPage(items=items, next_cursor=items[-1].id if len(rows) > limit else None)
