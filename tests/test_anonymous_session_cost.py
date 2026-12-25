import uuid
from unittest.mock import patch

from flask import Flask, session

from services import server_session


def make_app():
    app = Flask(__name__)
    app.config['TESTING'] = True
    app.session_interface = server_session.ServerSessionInterface()

    @app.get('/')
    def read_only():
        return str(session.get('answers', 0))

    @app.post('/answer')
    def answer():
        session['answers'] = session.get('answers', 0) + 1
        return str(session['answers'])

    return app


def test_anonymous_read_never_takes_a_lock_or_persists_an_empty_session():
    client = make_app().test_client()
    with (
        patch.object(server_session, '_use_db', return_value=True),
        patch.object(server_session, '_acquire_request_lock') as lock,
        patch.object(server_session, 'session_load') as load,
        patch.object(server_session, 'session_save') as save,
    ):
        response = client.get('/')
    assert response.data == b'0'
    assert 'Set-Cookie' not in response.headers
    assert client.get_cookie('heki_sid') is None
    lock.assert_not_called()
    load.assert_not_called()
    save.assert_not_called()


def test_new_session_is_written_before_cookie_and_existing_requests_still_lock(tmp_path):
    client = make_app().test_client()
    with (
        patch.object(server_session, '_use_db', return_value=False),
        patch.object(server_session, '_SESSION_LOCK_DIR', str(tmp_path)),
        patch.object(server_session, 'LOCAL_SESSIONS', {}),
        patch.object(server_session, '_acquire_request_lock', wraps=server_session._acquire_request_lock) as lock,
        patch.object(server_session, 'session_save', wraps=server_session.session_save) as save,
    ):
        assert client.post('/answer').data == b'1'
        sid = client.get_cookie('heki_sid').value
        assert server_session.LOCAL_SESSIONS[sid][0] == {'answers': 1}
        lock.assert_not_called()
        assert client.get('/').data == b'1'
        assert client.post('/answer').data == b'2'
        assert client.get_cookie('heki_sid').value == sid
        assert save.call_count == 2
        assert [call.args[0] for call in lock.call_args_list] == [sid, sid]


def test_unknown_existing_sid_is_not_adopted_on_first_write(tmp_path):
    client = make_app().test_client()
    unknown_sid = str(uuid.uuid4())
    client.set_cookie('heki_sid', unknown_sid)
    with (
        patch.object(server_session, '_use_db', return_value=False),
        patch.object(server_session, '_SESSION_LOCK_DIR', str(tmp_path)),
        patch.object(server_session, 'LOCAL_SESSIONS', {}),
    ):
        assert client.post('/answer').data == b'1'
        issued = client.get_cookie('heki_sid').value
        assert issued != unknown_sid
        assert set(server_session.LOCAL_SESSIONS) == {issued}
