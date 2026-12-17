from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep

import psycopg
import pytest

from tests.helpers import balance, history, transfer


def run_concurrently(client, database_url, locked_wallet, first, second):
    """Hold a row until PostgreSQL confirms both HTTP requests are waiting on locks."""
    with ThreadPoolExecutor(max_workers=2) as executor:
        with psycopg.connect(database_url) as blocker:
            blocker.execute("SELECT id FROM wallets WHERE id = %s FOR UPDATE", (locked_wallet,))
            futures = [executor.submit(transfer, client, *args) for args in (first, second)]
            with psycopg.connect(database_url, autocommit=True) as observer:
                deadline = monotonic() + 10
                while monotonic() < deadline:
                    waiting = observer.execute("""
                        SELECT count(*) FROM pg_stat_activity
                        WHERE application_name = current_setting('application_name')
                          AND cardinality(pg_blocking_pids(pid)) > 0
                    """).fetchone()[0]
                    if waiting == 2:
                        break
                    sleep(0.01)
                else:
                    pytest.fail("Both requests did not reach the database lock in time")
        # The blocker has committed. Both application transactions can now finish.
        return [future.result(timeout=10) for future in futures]


def test_concurrent_overspend(client, wallet, database_url):
    sender, a, b = wallet(100), wallet(), wallet()
    responses = run_concurrently(
        client, database_url, sender, (sender, a, 80, "to-a"), (sender, b, 80, "to-b")
    )
    success, failure = sorted(responses, key=lambda response: response.status_code)
    assert success.status_code == 201
    assert failure.status_code == 409
    assert failure.json() == {"detail": "insufficient_funds"}
    assert balance(client, sender) == 20
    assert sorted([balance(client, a), balance(client, b)]) == [0, 80]
    assert len(history(client, sender)["items"]) == 2  # deposit and exactly one transfer


def test_concurrent_same_key(client, wallet, database_url):
    sender, recipient = wallet(100), wallet()
    payment = (sender, recipient, 30, "concurrent-retry")
    first, second = run_concurrently(client, database_url, sender, payment, payment)
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    assert balance(client, sender) == 70
    assert balance(client, recipient) == 30
    assert len(history(client, recipient)["items"]) == 1


def test_opposite_transfers(client, wallet, database_url):
    a, b = wallet(100), wallet(100)
    first, second = run_concurrently(
        client, database_url, min(a, b), (a, b, 70, "forward"), (b, a, 40, "reverse")
    )
    assert first.status_code == second.status_code == 201
    assert balance(client, a) == 70
    assert balance(client, b) == 130
