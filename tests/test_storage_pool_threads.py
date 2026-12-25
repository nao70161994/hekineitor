from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import sleep
from unittest.mock import Mock, patch

import pytest

import storage

psycopg2 = pytest.importorskip('psycopg2')


def test_concurrent_first_borrowers_share_one_threadsafe_pool_and_return_to_it():
    start = Barrier(4)
    all_borrowed = Barrier(4)

    def fake_connect(*_args, **_kwargs):
        # A connection handshake yields the GIL; no real database is accessed.
        sleep(0.01)
        conn = Mock(closed=False)
        conn.info.transaction_status = psycopg2.extensions.TRANSACTION_STATUS_IDLE
        return conn

    def borrow(_):
        start.wait(timeout=5)
        conn = storage.get_conn()
        try:
            all_borrowed.wait(timeout=5)
            return id(storage.get_pool()), id(conn)
        finally:
            storage.put_conn(conn)

    with (
        patch.object(storage, '_conn_pool', None),
        patch.object(storage, 'DATABASE_URL', 'postgres://unit-test/fixture'),
        patch.object(psycopg2, 'connect', side_effect=fake_connect) as connect,
        ThreadPoolExecutor(max_workers=4) as executor,
    ):
        results = list(executor.map(borrow, range(4)))
        pool = storage.get_pool()
        assert isinstance(pool, psycopg2.pool.ThreadedConnectionPool)
        assert {pool_id for pool_id, _ in results} == {id(pool)}
        assert len({conn_id for _, conn_id in results}) == 4
        assert connect.call_count == 4
        for call in connect.call_args_list:
            assert call.args == ('postgresql://unit-test/fixture',)
            assert call.kwargs == {'sslmode': 'require'}
