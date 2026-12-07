"""Access-control regressions. All data and SQL calls are simulated in memory."""
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
import time

import pytest
from psycopg import OperationalError
from werkzeug.security import generate_password_hash

from app import create_app


class Database:
    def __init__(self):
        self.users = {
            1: dict(user_id=1, name='Анна Иванова', email='anna@example.org', role='USER', is_active=True),
            2: dict(user_id=2, name='Иван Петров', email='ivan@example.org', role='USER', is_active=True),
            3: dict(user_id=3, name='Олег Орлов', email='oleg@example.org', role='SUPPORT', is_active=True),
            4: dict(user_id=4, name='Учебный Аккаунт', email='hdai-lab-v1-1@example.test', role='USER', is_active=True),
            5: dict(user_id=5, name='Неизвестная Роль', email='role@example.org', role='UNKNOWN', is_active=True),
        }
        digest = generate_password_hash('test-password-123')
        for user in self.users.values():
            user['password_hash'] = digest
        self.ticket = dict(ticket_id=10, user_id=1, status_id=1, status='NEW', assigned_to=None,
                           title='<script>alert(1)</script>', description='<img src=x onerror=alert(1)>',
                           created_at=datetime.now(), category=None, dorm_number='4', room='12',
                           contact='@test_contact', priority='MEDIUM', author='Анна Иванова')
        self.sql = []
        self.result = []
        self.events = []
        self.attempts = {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def cursor(self):
        return self

    def execute(self, sql, params=()):
        sql = ' '.join(sql.split())
        self.sql.append((sql, params))
        self.result = []
        if 'FROM users u JOIN roles' in sql:
            if 'lower(u.email)' in sql:
                self.result = [u for u in self.users.values() if u['email'] == params[0]]
            elif 'WHERE u.user_id=%s' in sql:
                self.result = [self.users[params[0]]] if params[0] in self.users else []
                if "r.name IN ('SUPPORT','ADMIN')" in sql:
                    self.result = [u for u in self.result if u['role'] in ('SUPPORT', 'ADMIN') and u['is_active']]
            else:
                self.result = [self.users[3]]
        elif sql.startswith('INSERT INTO users'):
            self.result = [dict(user_id=99)]
        elif sql.startswith('SELECT number'):
            self.result = [dict(number='4', address='Адрес общежития', vk_url='https://vk.com/album-1_2')]
        elif sql.startswith('SELECT priority_id'):
            self.result = [dict(priority_id=1, name='MEDIUM')]
        elif sql.startswith('SELECT attachment_id'):
            self.result = [dict(attachment_id=20, file_name='test.txt')]
        elif sql.startswith('SELECT * FROM attachments'):
            self.result = [dict(attachment_id=20, ticket_id=10, file_name='test.txt', file_path='test.txt')]
        elif 'SELECT t.*' in sql:
            self.result = [self.ticket] if params[0] == 10 else []
        elif 'FROM tickets t' in sql:
            self.result = [self.ticket] if not params or params[0] == 1 else []
        elif sql.startswith('SELECT status_id FROM tickets'):
            self.result = [self.ticket] if params[0] == 10 else []
        elif sql.startswith('SELECT assigned_to FROM tickets'):
            self.result = [self.ticket] if params[0] == 10 else []
        elif sql.startswith('SELECT name FROM statuses'):
            self.result = [dict(name='RESOLVED')] if params[0] == 2 else []
        elif sql.startswith('UPDATE tickets SET status_id'):
            self.ticket['status_id'] = params[0]
        elif sql.startswith('UPDATE tickets SET assigned_to'):
            self.ticket['assigned_to'] = params[0]
        elif sql.startswith('INSERT INTO audit_events'):
            self.events.append((sql, params))
        elif sql.startswith('SELECT status_id,name'):
            self.result = [dict(status_id=1, name='NEW'), dict(status_id=2, name='RESOLVED')]

    def fetchone(self):
        return dict(self.result[0]) if self.result else None

    def fetchall(self):
        return list(self.result)


@pytest.fixture
def site(tmp_path):
    database = Database()
    uploads = tmp_path / 'uploads'
    uploads.mkdir()
    (uploads / 'test.txt').write_text('private attachment')
    app = create_app({'TESTING': True, 'SECRET_KEY': 's' * 64, 'UPLOAD_FOLDER': str(uploads)})
    with patch('app.connect', return_value=database):
        yield app, database


def signed_in(app, user_id):
    client = app.test_client()
    with client.session_transaction() as state:
        state.update(user_id=user_id, signed_in_at=time.time(), csrf='test-token')
        state.permanent = True
    return client


def test_student_cannot_read_or_change_another_students_ticket(site):
    app, database = site
    client = signed_in(app, 2)
    assert 'alert(1)' not in client.get('/tickets').text
    assert client.get('/tickets/10').status_code == 404
    assert client.get('/attachments/20').status_code == 404
    assert client.post('/tickets/10/comment', data={'csrf_token': 'test-token', 'text': 'test'}).status_code == 404
    assert client.post('/tickets/10/status', data={'csrf_token': 'test-token', 'status_id': '2'}).status_code == 403
    assert client.post('/tickets/10/assign', data={'csrf_token': 'test-token', 'assigned_to': '3'}).status_code == 403
    assert not any(sql.startswith(('UPDATE', 'INSERT')) for sql, _ in database.sql)


def test_owner_can_download_and_xss_is_escaped(site):
    app, _ = site
    client = signed_in(app, 1)
    page = client.get('/tickets/10')
    assert page.status_code == 200
    assert '&lt;script&gt;' in page.text and '<script>' not in page.text
    assert 'onerror=alert(1)&gt;' in page.text and '<img src=x' not in page.text
    file = client.get('/attachments/20')
    assert file.status_code == 200
    assert file.data == b'private attachment'
    assert file.headers['Content-Disposition'].startswith('attachment;')


def test_attachment_cannot_escape_storage(site):
    app, database = site
    original = database.execute

    def unsafe_attachment(sql, params=()):
        original(sql, params)
        if sql.startswith('SELECT * FROM attachments'):
            database.result[0]['file_path'] = '../secret.txt'

    with patch.object(database, 'execute', side_effect=unsafe_attachment):
        assert signed_in(app, 1).get('/attachments/20').status_code == 404


def test_csrf_required_for_staff_and_anonymous_forms(site):
    app, database = site
    assert signed_in(app, 3).post('/tickets/10/status', data={'status_id': '2'}).status_code == 400
    assert app.test_client().post('/login', data={'email': 'anna@example.org'}).status_code == 400
    assert signed_in(app, 3).post('/tickets/10/status', data={'csrf_token': 'неверный', 'status_id': '2'}).status_code == 400
    assert not database.events


def test_staff_status_and_assignment_are_audited(site):
    app, database = site
    client = signed_in(app, 3)
    assert client.post('/tickets/10/status', data={'csrf_token': 'test-token', 'status_id': '2'}).status_code == 302
    assert database.ticket['status_id'] == 2
    assert client.post('/tickets/10/assign', data={'csrf_token': 'test-token', 'assigned_to': '3'}).status_code == 302
    assert database.ticket['assigned_to'] == 3
    assert len(database.events) == 2
    assert database.events[0][1] == (3, 10, 1, 2)
    assert database.events[1][1] == (3, 10, None, 3)


def test_expired_disabled_demo_and_unknown_roles_lose_access(site):
    app, database = site
    for user_id in (4, 5):
        assert signed_in(app, user_id).get('/tickets/10').status_code == 302
    database.users[1]['is_active'] = False
    assert signed_in(app, 1).get('/tickets/10').status_code == 302
    client = signed_in(app, 3)
    with client.session_transaction() as state:
        state['signed_in_at'] = 1
    assert client.get('/tickets/10').status_code == 302


def test_login_is_limited_across_clients_and_secret_values_are_parameters(site):
    app, database = site
    attempts = {}

    def reserve(conn, secret, email, ip, window, account_limit, ip_limit):
        attempts[email] = attempts.get(email, 0) + 1
        return 600 if attempts[email] > account_limit else 0

    with patch('app.reserve_login_attempt', side_effect=reserve):
        for _ in range(5):
            client = app.test_client()
            client.get('/login')
            with client.session_transaction() as state:
                token = state['csrf']
            assert client.post('/login', data={'csrf_token': token, 'email': "' OR 1=1 --", 'password': 'wrong'}).status_code == 200
        response = client.post('/login', data={'csrf_token': token, 'email': "' OR 1=1 --", 'password': 'wrong'})
        assert response.status_code == 429 and response.headers['Retry-After'] == '600'
    assert all("' OR 1=1 --" not in sql for sql, _ in database.sql)


@pytest.mark.parametrize('user_id,email', [
    (1, 'anna@example.org'),
    (2, 'hdai-lab-v1-322@example.test'),
])
def test_login_rotates_csrf_and_sets_session_cookie(site, user_id, email):
    app, database = site
    database.users[user_id]['email'] = email
    client = app.test_client()
    client.get('/login')
    with client.session_transaction() as state:
        token = state['csrf']
    with patch('app.reserve_login_attempt', return_value=0):
        response = client.post('/login', data={'csrf_token': token, 'email': email, 'password': 'test-password-123'})
    assert response.status_code == 302
    cookie = response.headers['Set-Cookie']
    assert 'HttpOnly' in cookie and 'SameSite=Lax' in cookie and 'Expires=' in cookie
    assert client.get('/tickets').status_code == 200
    with client.session_transaction() as state:
        assert state['csrf'] != token and state['user_id'] == user_id


@pytest.mark.parametrize('number', [1, 15])
def test_original_demo_accounts_cannot_log_in_even_when_active(site, number):
    app, database = site
    email = f'hdai-lab-v1-{number}@example.test'
    database.users[4]['email'] = email
    client = app.test_client()
    client.get('/login')
    with client.session_transaction() as state:
        token = state['csrf']
    with patch('app.reserve_login_attempt', return_value=0):
        response = client.post('/login', data={
            'csrf_token': token, 'email': email, 'password': 'test-password-123',
        })
    assert response.status_code == 200
    assert 'аккаунт отключён' in response.text
    with client.session_transaction() as state:
        assert 'user_id' not in state


@pytest.mark.parametrize('number,allowed', [(15, False), (322, True)])
def test_registration_reserves_only_original_demo_addresses(site, number, allowed):
    app, database = site
    client = app.test_client()
    client.get('/register')
    with client.session_transaction() as state:
        token = state['csrf']
    response = client.post('/register', data={
        'csrf_token': token, 'name': 'Анна Иванова',
        'email': f'hdai-lab-v1-{number}@example.test', 'password': 'test-password-123',
    })
    inserts = [sql for sql, _ in database.sql if sql.startswith('INSERT INTO users')]
    assert len(inserts) == int(allowed)
    if allowed:
        assert response.status_code == 302
    else:
        assert 'адрес зарезервирован для учебного аккаунта' in response.text


def test_secure_cookie_config_and_error_privacy(site, caplog):
    app, database = site
    app.config['SESSION_COOKIE_SECURE'] = True
    client = app.test_client()
    response = client.get('/login', base_url='https://localhost')
    assert 'Secure;' in response.headers['Set-Cookie']
    assert 'max-age' in response.headers['Strict-Transport-Security']
    assert "frame-ancestors 'none'" in response.headers['Content-Security-Policy']
    with patch('app.connect', side_effect=OperationalError('private-phone-token')):
        response = client.get('/dormitories')
    assert response.status_code == 503
    assert 'private-phone-token' not in response.text + caplog.text
    assert 'OperationalError' in caplog.text


def test_registration_needs_first_and_last_name(site):
    app, database = site
    client = app.test_client()
    client.get('/register')
    with client.session_transaction() as state:
        token = state['csrf']
    response = client.post('/register', data={'csrf_token': token, 'name': 'Анна',
                                             'email': 'anna@example.org', 'password': 'long-password'})
    assert 'Введите имя и фамилию' in response.text
    assert not any(sql.startswith('INSERT INTO users') for sql, _ in database.sql)


def test_unknown_contact_urls_do_not_become_links(site):
    app, database = site
    original = database.execute

    def bad_url(sql, params=()):
        original(sql, params)
        if sql.startswith('SELECT number, address'):
            database.result[0]['vk_url'] = 'javascript:alert(1)'

    with patch.object(database, 'execute', side_effect=bad_url):
        client = app.test_client()
        with client.session_transaction() as state:
            state['dorm'] = '4'
        page = client.get('/contacts').text
    assert 'javascript:' not in page
    assert 'Комендант' not in page and 'Дежурный' not in page
    assert 'rff4_7-2024@mail.ru' in page

def test_registration_cannot_assign_staff_role(site):
    app, database = site
    client = app.test_client()
    client.get('/register')
    with client.session_transaction() as state:
        token = state['csrf']
    response = client.post('/register', data={
        'csrf_token': token, 'name': 'Анна Иванова', 'email': 'new@example.org',
        'password': 'long-password', 'role': 'ADMIN', 'role_id': '3',
    })
    assert response.status_code == 302
    inserts = [(sql, params) for sql, params in database.sql if sql.startswith('INSERT INTO users')]
    assert len(inserts) == 1 and "WHERE name='USER'" in inserts[0][0]
    assert 'ADMIN' not in inserts[0][1] and 'long-password' not in inserts[0][1]


def test_staff_cannot_assign_student_or_invalid_status(site):
    app, database = site
    client = signed_in(app, 3)
    assert client.post('/tickets/10/assign', data={'csrf_token': 'test-token', 'assigned_to': '1'}).status_code == 400
    assert client.post('/tickets/10/status', data={'csrf_token': 'test-token', 'status_id': 'invalid'}).status_code == 400
    assert not database.events


def test_login_rate_limit_has_no_raw_email_or_ip():
    from app.security import reserve_login_attempt
    from datetime import timezone
    from unittest.mock import MagicMock
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = dict(attempts=6, window_started=datetime.now(timezone.utc))
    retry = reserve_login_attempt(conn, 'secret', 'private@example.org', '127.0.0.9', 900, 5, 20)
    assert 0 < retry <= 901
    calls = str(cursor.execute.call_args_list)
    assert 'private@example.org' not in calls and '127.0.0.9' not in calls


def test_vk_ru_and_dorm_phone_are_shown(site):
    app, database = site
    original = database.execute

    def dorm_contacts(sql, params=()):
        original(sql, params)
        if sql.startswith('SELECT number, address'):
            database.result[0].update(vk_url='https://vk.ru/8obsh', contact_phone='+7 (831) 465-47-96')

    with patch.object(database, 'execute', side_effect=dorm_contacts):
        client = app.test_client()
        with client.session_transaction() as state:
            state['dorm'] = '8'
        page = client.get('/contacts').text
    assert 'href="https://vk.ru/8obsh"' in page
    assert 'href="tel:+78314654796"' in page
    assert '+7 (831) 465-47-96' in page
