def transfer(client, sender, recipient, amount, key):
    return client.post(
        "/transfers",
        json={"sender_id": sender, "recipient_id": recipient, "amount": amount},
        headers={"Idempotency-Key": key},
    )


def balance(client, wallet_id):
    response = client.get(f"/wallets/{wallet_id}")
    assert response.status_code == 200
    return response.json()["balance"]


def history(client, wallet_id, **params):
    response = client.get(f"/wallets/{wallet_id}/operations", params=params)
    assert response.status_code == 200
    return response.json()
