"""Run against the local HTTP service. Each run creates two new wallets."""

import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4


def call(path, body=None, key=None, expected=200):
    request = Request(
        f"http://127.0.0.1:8000{path}",
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
    )
    if key:
        request.add_header("Idempotency-Key", key)
    try:
        response = urlopen(request, timeout=10)
    except HTTPError as error:
        response = error
    with response:
        data = json.load(response)
        print(f"{request.get_method()} {path} → {response.status}", data)
        if response.status != expected:
            raise RuntimeError(f"Expected status {expected}, got {response.status}")
        return data


def main():
    alice = call("/users", {"name": "Alice"}, expected=201)["wallet"]["id"]
    bob = call("/users", {"name": "Bob"}, expected=201)["wallet"]["id"]
    call(f"/wallets/{alice}/deposits", {"amount": 100}, expected=201)
    payment = {"sender_id": alice, "recipient_id": bob, "amount": 80}
    key = str(uuid4())
    print(f"\nIdempotency-Key: {key}")
    original = call("/transfers", payment, key, 201)
    retry = call("/transfers", payment, key, 201)
    assert original == retry
    declined = call("/transfers", payment, str(uuid4()), 409)
    assert declined["detail"] == "insufficient_funds"
    balances = [call(f"/wallets/{wallet}")["balance"] for wallet in (alice, bob)]
    assert balances == [20, 80]
    page = call(f"/wallets/{alice}/operations?limit=1")
    last = call(f"/wallets/{alice}/operations?limit=1&cursor={page['next_cursor']}")
    assert page["items"][0]["id"] == original["id"]
    assert last["items"][0]["kind"] == "deposit" and last["next_cursor"] is None
    print("\nOK: 100 → 20 + 80, one transfer recorded.")


if __name__ == "__main__":
    main()
