from uuid import uuid4

import psycopg
import pytest

from app.schemas import MAX_AMOUNT
from tests.helpers import balance, history, transfer


def test_user_name_validation(client):
    for name in ("", "   ", "x" * 101, "a\0b"):
        assert client.post("/users", json={"name": name}).status_code == 422
    response = client.post("/users", json={"name": "  Алиса "})
    assert response.status_code == 201
    assert response.json()["name"] == "Алиса"


def test_transfer_records_one_operation_for_both_wallets(client, wallet):
    sender, recipient = wallet(100), wallet()
    response = transfer(client, sender, recipient, 100, "full-balance")
    assert response.status_code == 201
    operation = response.json()
    assert operation["amount"] == 100
    assert operation["sender_id"] == sender
    assert operation["recipient_id"] == recipient
    assert balance(client, sender) == 0
    assert balance(client, recipient) == 100
    outgoing, deposit = history(client, sender)["items"]
    assert deposit["kind"] == "deposit"
    assert deposit["sender_id"] is None
    assert outgoing == {**operation, "kind": "outgoing"}
    assert history(client, recipient)["items"] == [{**operation, "kind": "incoming"}]


def test_insufficient_funds_replayed_even_after_deposit(client, wallet):
    sender, recipient = wallet(30), wallet()
    failed = transfer(client, sender, recipient, 50, "insufficient")
    assert failed.status_code == 409
    assert failed.json() == {"detail": "insufficient_funds"}
    assert balance(client, sender) == 30
    assert balance(client, recipient) == 0
    assert history(client, recipient)["items"] == []
    assert client.post(f"/wallets/{sender}/deposits", json={"amount": 20}).status_code == 201
    replay = transfer(client, sender, recipient, 50, "insufficient")
    assert (replay.status_code, replay.json()) == (409, failed.json())
    assert balance(client, sender) == 50
    assert transfer(client, sender, recipient, 50, "new-attempt").status_code == 201


def test_replay_and_conflicting_payload(client, wallet):
    sender, recipient = wallet(100), wallet()
    first = transfer(client, sender, recipient, 30, "retry")
    replay = transfer(client, sender, recipient, 30, "retry")
    assert first.status_code == replay.status_code == 201
    assert first.json() == replay.json()
    for args in [(sender, recipient, 20), (sender, wallet(), 30), (wallet(50), recipient, 30)]:
        conflict = transfer(client, *args, "retry")
        assert conflict.status_code == 409
        assert conflict.json() == {"detail": "idempotency_key_conflict"}
    assert balance(client, sender) == 70
    assert balance(client, recipient) == 30
    assert len(history(client, recipient)["items"]) == 1


def test_cursor_is_stable_when_new_deposit_arrives(client, wallet):
    target = wallet(1)
    for amount in (2, 3, 4, 5):
        client.post(f"/wallets/{target}/deposits", json={"amount": amount})
    first = history(client, target, limit=2)
    client.post(f"/wallets/{target}/deposits", json={"amount": 6})
    second = history(client, target, limit=2, cursor=first["next_cursor"])
    last = history(client, target, limit=2, cursor=second["next_cursor"])
    assert [op["amount"] for page in (first, second, last) for op in page["items"]] == [
        5,
        4,
        3,
        2,
        1,
    ]
    assert last["next_cursor"] is None


@pytest.mark.parametrize("amount", [-1, 0, 1.5, 1.0, "10", True, MAX_AMOUNT + 1])
def test_invalid_amounts(client, wallet, amount):
    sender, recipient = wallet(100), wallet()
    assert transfer(client, sender, recipient, amount, "invalid").status_code == 422
    assert client.post(f"/wallets/{sender}/deposits", json={"amount": amount}).status_code == 422
    assert balance(client, sender) == 100
    assert balance(client, recipient) == 0


def test_self_transfer_and_invalid_key(client, wallet):
    sender, recipient = wallet(10), wallet()
    assert transfer(client, sender, sender, 1, "self").status_code == 422
    body = {"sender_id": sender, "recipient_id": recipient, "amount": 1}
    assert client.post("/transfers", json=body).status_code == 422
    for key in ("", "a b", "x" * 129):
        assert transfer(client, sender, recipient, 1, key).status_code == 422
    assert balance(client, sender) == 10


def test_missing_wallet(client, wallet):
    existing, missing = wallet(10), str(uuid4())
    assert client.get(f"/wallets/{missing}").status_code == 404
    assert client.get(f"/wallets/{missing}/operations").status_code == 404
    assert client.post(f"/wallets/{missing}/deposits", json={"amount": 1}).status_code == 404
    assert transfer(client, existing, missing, 1, "missing-to").status_code == 404
    assert transfer(client, missing, existing, 1, "missing-from").status_code == 404
    assert balance(client, existing) == 10


def test_recipient_overflow_never_debits_sender(client, wallet):
    sender, recipient = wallet(1), wallet(MAX_AMOUNT)
    response = transfer(client, sender, recipient, 1, "overflow")
    assert response.status_code == 409
    assert response.json() == {"detail": "balance_limit_exceeded"}
    assert client.post(f"/wallets/{recipient}/deposits", json={"amount": 1}).status_code == 409
    assert balance(client, sender) == 1
    assert balance(client, recipient) == MAX_AMOUNT


def test_database_failure_rolls_back_balances_history_and_key(client, wallet, database_url):
    sender, recipient = wallet(100), wallet()
    with psycopg.connect(database_url, autocommit=True) as db:
        # Fail the journal INSERT after both balance UPDATEs have run.
        db.execute("ALTER TABLE operations ADD CONSTRAINT fail_test CHECK (amount <> 31) NOT VALID")
        try:
            with pytest.raises(psycopg.errors.CheckViolation):
                transfer(client, sender, recipient, 31, "rollback")
        finally:
            db.execute("ALTER TABLE operations DROP CONSTRAINT fail_test")
    assert balance(client, sender) == 100
    assert balance(client, recipient) == 0
    assert history(client, recipient)["items"] == []
    assert transfer(client, sender, recipient, 31, "rollback").status_code == 201
