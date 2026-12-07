"""Demonstration credentials, repeat runs and production isolation."""
import importlib.util
import shutil
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from werkzeug.security import check_password_hash

from tests.test_security import Database
from app import create_app

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('prepare_demo', ROOT / 'scripts' / 'prepare_demo.py')
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)


@pytest.fixture(scope='module')
def prepared(tmp_path_factory):
    root = tmp_path_factory.mktemp('demo')
    (root / 'database').mkdir()
    shutil.copyfile(ROOT / 'database' / 'demo_template.sql', root / 'database' / 'demo_template.sql')
    accounts = demo.prepare_accounts(root)
    return root, accounts


def test_unique_passwords_survive_repeat_generation_and_never_appear_in_sql(prepared):
    root, accounts = prepared
    original = (root / 'database' / 'demo_data.sql').read_bytes()
    repeated = demo.prepare_accounts(root)
    assert accounts == repeated
    assert (root / 'database' / 'demo_data.sql').read_bytes() == original
    assert len({a['password'] for a in accounts}) == 15
    assert sum(a['role'] == 'USER' for a in accounts) == 11
    assert sum(a['role'] == 'SUPPORT' for a in accounts) == 4
    for account in accounts:
        assert check_password_hash(account['password_hash'], account['password'])
        assert account['password'].encode() not in original
        assert account['password_hash'].encode() in original
    assert (root / 'instance' / 'demo' / 'demo-passwords.txt').stat().st_mode & 0o777 == 0o600


def test_missing_private_state_cannot_replace_existing_demo_passwords(tmp_path):
    (tmp_path / 'database').mkdir()
    output = tmp_path / 'database' / 'demo_data.sql'
    output.write_text('existing SQL', encoding='utf-8')
    with pytest.raises(ValueError, match='локальных паролей нет'):
        demo.prepare_accounts(tmp_path)
    assert output.read_text() == 'existing SQL'


def test_demo_attachment_install_is_repeatable_and_preserves_existing_files(tmp_path):
    demo.install_files(tmp_path)
    demo.install_files(tmp_path)
    folder = tmp_path / 'instance' / 'uploads' / 'demo-v1'
    assert len(list(folder.iterdir())) == 3
    target = folder / 'network-check.txt'
    target.write_text('user data', encoding='utf-8')
    with pytest.raises(ValueError, match='не изменено'):
        demo.install_files(tmp_path)
    assert target.read_text() == 'user data'


def test_all_15_generated_credentials_can_log_in_and_keep_their_role(prepared, tmp_path):
    _, accounts = prepared
    database = Database()
    app = create_app({'TESTING': True, 'SECRET_KEY': 's' * 64,
                      'UPLOAD_FOLDER': str(tmp_path), 'PRODUCTION': False})
    database.users = {i: dict(account, user_id=i, is_active=True) for i, account in enumerate(accounts, 1)}
    with patch('app.connect', return_value=database), patch('app.reserve_login_attempt', return_value=0):
        for user_id, account in database.users.items():
            client = app.test_client()
            client.get('/login')
            with client.session_transaction() as state:
                token = state['csrf']
            response = client.post('/login', data={
                'csrf_token': token, 'email': account['email'], 'password': account['password'],
            })
            assert response.status_code == 302, account['email']
            page = client.get('/tickets')
            assert page.status_code == 200
            assert ('Все обращения' in page.text) == (account['role'] == 'SUPPORT')
            with client.session_transaction() as state:
                assert state['user_id'] == user_id


@pytest.mark.parametrize('index', [0, 11])
def test_presentation_logins_and_sessions_are_blocked_in_production(prepared, tmp_path, index):
    _, accounts = prepared
    database = Database()
    database.users = {1: dict(accounts[index], user_id=1, is_active=True)}
    app = create_app({'TESTING': True, 'SECRET_KEY': 's' * 64, 'UPLOAD_FOLDER': str(tmp_path),
                      'PRODUCTION': True, 'SESSION_COOKIE_SECURE': True})
    with patch('app.connect', return_value=database), patch('app.reserve_login_attempt', return_value=0):
        client = app.test_client()
        client.get('/login', base_url='https://localhost')
        with client.session_transaction(base_url='https://localhost') as state:
            token = state['csrf']
        response = client.post('/login', base_url='https://localhost', data={
            'csrf_token': token, 'email': accounts[index]['email'], 'password': accounts[index]['password'],
        })
        assert response.status_code == 200
        with client.session_transaction(base_url='https://localhost') as state:
            assert 'user_id' not in state
            state.update(user_id=1, signed_in_at=time.time())
        assert client.get('/tickets', base_url='https://localhost').status_code == 302
