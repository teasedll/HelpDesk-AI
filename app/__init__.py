import os
import re
import secrets
import logging
import time
from datetime import timedelta
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.parse import urlparse
from functools import wraps
from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for, send_file
from psycopg import connect, Error as DatabaseError
from psycopg.rows import dict_row
from psycopg.errors import UniqueViolation
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.exceptions import HTTPException
from dotenv import load_dotenv
from .ml import CATEGORY_LABELS, predict_category
from .security import reserve_login_attempt

load_dotenv(Path(__file__).resolve().parents[1] / '.env')

STAFF_ROLES = ('SUPPORT', 'ADMIN')
# Only the 15 accounts created by database/test_database/test_data.sql are reserved.
DEMO_EMAIL = re.compile(r'^hdai-lab-v1-([1-9]|1[0-5])@example[.]test$', re.IGNORECASE)
PRESENTATION_EMAIL = re.compile(
    r'^hdai-demo-v1-(student-(0[1-9]|1[01])|support-0[1-4])@example[.]test$', re.IGNORECASE
)

STATUS_FILTERS = {
    'active': ('NEW', 'IN_PROGRESS', 'WAITING'),
    'resolved': ('RESOLVED', 'CLOSED'),
}

def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.getenv('SECRET_KEY', ''),
        DATABASE_URL=os.getenv('DATABASE_URL', 'postgresql://localhost:5432/helpdesk_ai'),
        DEVELOPER_EMAIL=os.getenv('DEVELOPER_EMAIL') or 'rff4_7-2024@mail.ru',
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        SESSION_COOKIE_SECURE=False,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        SESSION_REFRESH_EACH_REQUEST=False,
        TRUSTED_HOSTS=['localhost', '127.0.0.1', '[::1]'],
        MAX_CONTENT_LENGTH=128 * 1024,
        MAX_FORM_MEMORY_SIZE=64 * 1024,
        MAX_FORM_PARTS=30,
        LOGIN_WINDOW_SECONDS=900,
        LOGIN_ACCOUNT_LIMIT=5,
        LOGIN_IP_LIMIT=20,
        ALLOW_DEMO_ACCOUNTS=False,
        UPLOAD_FOLDER=str(Path(app.instance_path) / 'uploads'),
        LOG_FILE=str(Path(app.instance_path) / 'logs' / 'app.log'),
    )
    app.config.from_prefixed_env(prefix='HELPDESK')
    if test_config:
        app.config.update(test_config)
    if not app.config['TESTING'] and len(app.config['SECRET_KEY']) < 32:
        raise RuntimeError('Задайте постоянный SECRET_KEY от 32 символов в .env.')
    if app.config.get('PRODUCTION'):
        app.config['ALLOW_DEMO_ACCOUNTS'] = False
        if not app.config['SESSION_COOKIE_SECURE']:
            raise RuntimeError('Для HTTPS задайте HELPDESK_SESSION_COOKIE_SECURE=true.')

    if not app.config['TESTING']:
        log_path = Path(app.config['LOG_FILE'])
        log_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        log_path.touch(mode=0o600, exist_ok=True)
        log_path.chmod(0o600)
        handler = RotatingFileHandler(log_path, maxBytes=1_000_000, backupCount=3)
        handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
        app.logger.handlers.clear()
        app.logger.addHandler(handler)
        app.logger.setLevel(logging.INFO)
        app.logger.propagate = False

    dummy_password_hash = generate_password_hash(secrets.token_urlsafe(24))

    def account_allowed(user):
        return (user and user['is_active'] and user['role'] in ('USER', *STAFF_ROLES)
                and (app.config['ALLOW_DEMO_ACCOUNTS'] or not DEMO_EMAIL.fullmatch(user['email']))
                and (not app.config.get('PRODUCTION') or not PRESENTATION_EMAIL.fullmatch(user['email'])))

    @app.after_request
    def response_headers(response):
        response.headers['Content-Security-Policy'] = (
            "default-src 'self'; img-src 'self'; style-src 'self'; script-src 'none'; "
            "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
        )
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'same-origin'
        response.headers['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=()'
        if request.endpoint != 'static':
            response.headers['Cache-Control'] = 'no-store'
        if app.config['SESSION_COOKIE_SECURE'] and request.is_secure:
            response.headers['Strict-Transport-Security'] = 'max-age=31536000'
        return response

    def error_page(code):
        return render_template('error.html', code=code), code

    @app.errorhandler(DatabaseError)
    def database_error(error):
        app.logger.error('database_failure endpoint=%s type=%s',
                         request.endpoint, type(error).__name__)
        return error_page(503)

    @app.errorhandler(500)
    def server_error(error):
        original = getattr(error, 'original_exception', error)
        app.logger.error('server_failure endpoint=%s type=%s',
                         request.endpoint, type(original).__name__)
        return error_page(500)

    @app.errorhandler(Exception)
    def unexpected_error(error):
        if isinstance(error, HTTPException):
            return error_page(error.code)
        app.logger.error('request_failure endpoint=%s type=%s',
                         request.endpoint, type(error).__name__)
        return error_page(500)

    for code in (400, 403, 404, 405, 413, 429):
        app.register_error_handler(code, lambda error, code=code: error_page(code))

    def db():
        return connect(app.config['DATABASE_URL'], row_factory=dict_row, connect_timeout=5)

    def query(sql, params=(), one=False):
        with db() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return cur.fetchone() if one else cur.fetchall()

    def login_required(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            if not g.user:
                return redirect(url_for('login'))
            return fn(*args, **kwargs)
        return wrapped

    def staff_required(fn):
        @wraps(fn)
        @login_required
        def wrapped(*args, **kwargs):
            if g.user['role'] not in STAFF_ROLES:
                abort(403)
            return fn(*args, **kwargs)
        return wrapped

    @app.before_request
    def before():
        g.user = None
        if request.endpoint == 'static':
            return
        if session.get('user_id'):
            lifetime = app.permanent_session_lifetime.total_seconds()
            if time.time() - session.get('signed_in_at', 0) >= lifetime:
                clear_account_session()
        if 'csrf' not in session:
            session['csrf'] = secrets.token_urlsafe(32)
        if request.method == 'POST':
            token = request.form.get('csrf_token', '')
            if not secrets.compare_digest(token.encode(), session['csrf'].encode()):
                abort(400)
        if session.get('user_id'):
            user = query("""
                SELECT u.user_id, u.name, u.email, u.is_active, r.name AS role
                FROM users u JOIN roles r ON r.role_id=u.role_id WHERE u.user_id=%s
            """, (session['user_id'],), True)
            if account_allowed(user):
                g.user = user
            else:
                clear_account_session()

    @app.context_processor
    def context():
        return {
            'csrf_token': lambda: session.get('csrf', ''),
            'selected_dorm': session.get('dorm'),
            'category_labels': CATEGORY_LABELS,
            'status_labels': {
                'NEW': 'Новое', 'IN_PROGRESS': 'В работе', 'WAITING': 'Ожидание',
                'RESOLVED': 'Решено', 'CLOSED': 'Закрыто',
            },
            'priority_labels': {
                'LOW': 'Низкий', 'MEDIUM': 'Средний', 'HIGH': 'Высокий', 'CRITICAL': 'Критический',
            },
        }

    def clear_account_session():
        dorm = session.get('dorm')
        session.clear()
        if dorm:
            session['dorm'] = dorm

    def dormitory_numbers():
        return [row['number'] for row in query(
            'SELECT number FROM dormitories ORDER BY length(number), number'
        )]

    @app.get('/')
    def index():
        return render_template('index.html')

    @app.route('/dormitories', methods=['GET', 'POST'])
    def dormitories():
        dorm_numbers = dormitory_numbers()
        if request.method == 'POST':
            dorm = request.form.get('dorm')
            if dorm not in dorm_numbers:
                flash('Выбери общежитие из списка.', 'error')
            else:
                session['dorm'] = dorm
                return redirect(url_for('contacts'))
        return render_template('dormitories.html', dorm_numbers=dorm_numbers)

    @app.get('/contacts')
    def contacts():
        selected_dorm = session.get('dorm')
        dorm = query(
            'SELECT number, address, vk_url, contact_phone FROM dormitories WHERE number=%s',
            (selected_dorm,), one=True,
        ) if selected_dorm else None
        vk_url = ''
        if dorm and dorm['vk_url']:
            parsed = urlparse(dorm['vk_url'])
            if parsed.scheme == 'https' and parsed.netloc in ('vk.com', 'vk.ru'):
                vk_url = dorm['vk_url']
        phone_url = 'tel:' + re.sub(r'[^0-9+]', '', dorm['contact_phone']) if dorm and dorm.get('contact_phone') else ''
        return render_template('contacts.html', dorm=dorm, vk_url=vk_url, phone_url=phone_url,
                               developer_email=app.config['DEVELOPER_EMAIL'])

    @app.route('/register', methods=['GET', 'POST'])
    def register():
        if request.method == 'POST':
            name = request.form.get('name', '').strip()
            email = request.form.get('email', '').strip().lower()
            password = request.form.get('password', '')
            if (not re.fullmatch(r"[^\W\d_][^\W\d_'-]*(?: +[^\W\d_][^\W\d_'-]*)+", name)
                    or len(name) > 100 or not re.fullmatch(r'[^\s@]+@[^\s@]+[.][^\s@]+', email)
                    or len(email) > 255 or not 8 <= len(password) <= 128):
                flash('Введите имя и фамилию, корректную почту и пароль от 8 до 128 символов.', 'error')
            elif (PRESENTATION_EMAIL.fullmatch(email)
                    or (DEMO_EMAIL.fullmatch(email) and not app.config['ALLOW_DEMO_ACCOUNTS'])):
                flash('Этот адрес зарезервирован для учебного аккаунта. Укажите свою почту.', 'error')
            else:
                try:
                    with db() as conn:
                        with conn.cursor() as cur:
                            cur.execute("INSERT INTO users(name,email,password_hash,role_id) VALUES (%s,%s,%s,(SELECT role_id FROM roles WHERE name='USER')) RETURNING user_id", (name,email,generate_password_hash(password)))
                            user_id=cur.fetchone()['user_id']
                    clear_account_session()
                    session['user_id']=user_id
                    session['signed_in_at'] = time.time()
                    session.permanent = True
                    flash('Регистрация завершена.', 'success')
                    return redirect(url_for('tickets'))
                except UniqueViolation:
                    flash('Такой email уже зарегистрирован.', 'error')
        return render_template('register.html')

    @app.route('/login', methods=['GET', 'POST'])
    def login():
        if request.method == 'POST':
            email = request.form.get('email', '').strip().lower()
            password = request.form.get('password', '')
            if len(email) > 255 or len(password) > 128:
                abort(400)
            with db() as conn:
                retry_after = reserve_login_attempt(
                    conn, app.config['SECRET_KEY'], email, request.remote_addr or '',
                    app.config['LOGIN_WINDOW_SECONDS'], app.config['LOGIN_ACCOUNT_LIMIT'],
                    app.config['LOGIN_IP_LIMIT'],
                )
            if retry_after:
                response = app.make_response(error_page(429))
                response.headers['Retry-After'] = str(retry_after)
                return response
            user = query("""
                SELECT u.user_id, u.password_hash, u.email, u.is_active, r.name AS role
                FROM users u JOIN roles r ON r.role_id=u.role_id WHERE lower(u.email)=%s
            """, (email,), True)
            valid_password = check_password_hash(
                user['password_hash'] if user else dummy_password_hash, password
            )
            if valid_password and account_allowed(user):
                clear_account_session()
                session['user_id'] = user['user_id']
                session['signed_in_at'] = time.time()
                session.permanent = True
                return redirect(url_for('tickets'))
            flash('Неверная почта или пароль либо аккаунт отключён.', 'error')
        return render_template('login.html')

    @app.post('/logout')
    @login_required
    def logout():
        clear_account_session()
        return redirect(url_for('login'))

    @app.get('/tickets')
    @login_required
    def tickets():
        sql="""SELECT t.ticket_id,t.title,t.created_at,t.dorm_number,t.room,c.name AS category,s.name AS status,p.name AS priority,u.name AS author FROM tickets t LEFT JOIN categories c ON c.category_id=t.category_id JOIN statuses s ON s.status_id=t.status_id JOIN priorities p ON p.priority_id=t.priority_id JOIN users u ON u.user_id=t.user_id"""
        filters = []
        params = []
        if g.user['role'] not in STAFF_ROLES:
            filters.append('t.user_id=%s')
            params.append(g.user['user_id'])
        status_filter = request.args.get('status', '')
        if status_filter not in STATUS_FILTERS:
            status_filter = ''
        if status_filter in STATUS_FILTERS:
            filters.append('s.name=ANY(%s)')
            params.append(list(STATUS_FILTERS[status_filter]))
        dorm_numbers = dormitory_numbers()
        dorm_filter = request.args.get('dorm', '')
        if dorm_filter in dorm_numbers:
            filters.append('t.dorm_number=%s')
            params.append(dorm_filter)
        else:
            dorm_filter = ''
        if filters:
            sql += ' WHERE ' + ' AND '.join(filters)
        sql+=' ORDER BY t.created_at DESC, t.ticket_id DESC LIMIT 200'
        return render_template('tickets.html', tickets=query(sql, params),
                               status_filter=status_filter, dorm_filter=dorm_filter,
                               dorm_numbers=dorm_numbers)

    @app.route('/tickets/new', methods=['GET','POST'])
    @login_required
    def new_ticket():
        dorm_numbers = dormitory_numbers()
        priorities=query('SELECT priority_id,name FROM priorities ORDER BY level')
        if request.method=='POST':
            title=request.form.get('title','').strip()
            description=request.form.get('description','').strip()
            dorm = request.form.get('dorm', '')
            room = request.form.get('room', '').strip()
            contact = request.form.get('contact', '').strip()
            phone_digits = re.sub(r'[^0-9]', '', contact)
            valid_phone = re.fullmatch(r'\+?[0-9() -]+', contact) and 10 <= len(phone_digits) <= 15
            valid_contact = valid_phone or re.fullmatch(r'@[A-Za-z0-9_]{5,32}', contact)
            try:
                priority_id=int(request.form.get('priority_id',''))
            except ValueError:
                priority_id=-1
            if not title or len(title)>200 or not description or len(description)>10000 or priority_id not in {p['priority_id'] for p in priorities}:
                flash('Проверьте название, описание и приоритет.', 'error')
            elif dorm not in dorm_numbers or not re.fullmatch(r'[\w/-]{1,20}', room) or len(contact) > 60 or not valid_contact:
                flash('Выбери общежитие, укажи комнату и введи телефон или Telegram в формате @username.', 'error')
            else:
                result=predict_category(title+' '+description)
                with db() as conn:
                    with conn.cursor() as cur:
                        cur.execute("""
                            INSERT INTO tickets (user_id, category_id, priority_id, status_id,
                                                 title, description, dorm_number, room, contact)
                            VALUES (%s, (SELECT category_id FROM categories WHERE name=%s), %s,
                                    (SELECT status_id FROM statuses WHERE name='NEW'), %s, %s, %s, %s, %s)
                            RETURNING ticket_id
                        """, (g.user['user_id'], result['category'], priority_id,
                              title, description, dorm, room, contact))
                        tid=cur.fetchone()['ticket_id']
                        if result['confidence'] is not None:
                            cur.execute('INSERT INTO ml_predictions(ticket_id,predicted_category_id,confidence,model_version) VALUES (%s,(SELECT category_id FROM categories WHERE name=%s),%s,%s)',(tid,result['category'],result['confidence'],result['version']))
                session['dorm'] = dorm
                flash('Заявка создана.', 'success')
                return redirect(url_for('ticket_detail',ticket_id=tid))
        return render_template('new_ticket.html', priorities=priorities, dorm_numbers=dorm_numbers)

    def visible_ticket(ticket_id):
        ticket=query("""SELECT t.*,c.name AS category,s.name AS status,p.name AS priority,u.name AS author FROM tickets t LEFT JOIN categories c ON c.category_id=t.category_id JOIN statuses s ON s.status_id=t.status_id JOIN priorities p ON p.priority_id=t.priority_id JOIN users u ON u.user_id=t.user_id WHERE t.ticket_id=%s""",(ticket_id,),True)
        if not ticket or (g.user['role'] not in STAFF_ROLES and ticket['user_id']!=g.user['user_id']):
            abort(404)
        return ticket

    @app.get('/tickets/<int:ticket_id>')
    @login_required
    def ticket_detail(ticket_id):
        ticket=visible_ticket(ticket_id)
        comments=query('SELECT c.text,c.created_at,u.name FROM comments c JOIN users u ON u.user_id=c.user_id WHERE c.ticket_id=%s ORDER BY c.created_at',(ticket_id,))
        history=query('SELECT h.changed_at,old.name AS old_status,new.name AS new_status,u.name AS author FROM ticket_history h LEFT JOIN statuses old ON old.status_id=h.old_status_id JOIN statuses new ON new.status_id=h.new_status_id JOIN users u ON u.user_id=h.changed_by WHERE h.ticket_id=%s ORDER BY h.changed_at DESC, h.history_id DESC',(ticket_id,))
        statuses=query('SELECT status_id,name FROM statuses ORDER BY status_id') if g.user['role'] in STAFF_ROLES else []
        staff = query("""SELECT u.user_id, u.name FROM users u JOIN roles r ON r.role_id=u.role_id
                WHERE r.name IN ('SUPPORT', 'ADMIN') AND u.is_active
                AND u.email !~* %s
                AND (%s OR u.email !~* %s)
                ORDER BY u.name, u.user_id""", (
                    DEMO_EMAIL.pattern, not app.config.get('PRODUCTION', False), PRESENTATION_EMAIL.pattern,
                )
        ) if g.user['role'] in STAFF_ROLES else []
        attachments = query('SELECT attachment_id, file_name FROM attachments WHERE ticket_id=%s ORDER BY attachment_id',
                            (ticket_id,))
        assignee = query('SELECT name FROM users WHERE user_id=%s', (ticket['assigned_to'],), True) if ticket['assigned_to'] else None
        prediction = query('''SELECT p.confidence, p.model_version, c.name AS category
                FROM ml_predictions p JOIN categories c ON c.category_id=p.predicted_category_id
                WHERE p.ticket_id=%s ORDER BY p.created_at DESC, p.prediction_id DESC LIMIT 1''',
                           (ticket_id,), True)
        return render_template('ticket_detail.html', ticket=ticket, comments=comments,
                               history=history, statuses=statuses, staff=staff,
                               assignee=assignee, attachments=attachments, prediction=prediction,
                               prediction_is_model=bool(prediction and prediction['model_version'].startswith('tfidf-logreg-dorm-v1-')))

    @app.post('/tickets/<int:ticket_id>/comment')
    @login_required
    def add_comment(ticket_id):
        visible_ticket(ticket_id)
        body=request.form.get('text','').strip()
        if not body or len(body)>5000:
            flash('Комментарий должен содержать от 1 до 5000 символов.', 'error')
        else:
            query('INSERT INTO comments(ticket_id,user_id,text) VALUES (%s,%s,%s) RETURNING comment_id',(ticket_id,g.user['user_id'],body),True)
            flash('Комментарий добавлен.', 'success')
        return redirect(url_for('ticket_detail',ticket_id=ticket_id))

    @app.get('/attachments/<int:attachment_id>')
    @login_required
    def download_attachment(attachment_id):
        attachment = query('SELECT * FROM attachments WHERE attachment_id=%s',
                           (attachment_id,), True)
        if not attachment:
            abort(404)
        visible_ticket(attachment['ticket_id'])
        root = Path(app.config['UPLOAD_FOLDER']).resolve()
        target = (root / attachment['file_path']).resolve()
        if not target.is_relative_to(root) or not target.is_file():
            abort(404)
        return send_file(target, as_attachment=True, download_name=attachment['file_name'],
                         mimetype='application/octet-stream')

    @app.post('/tickets/<int:ticket_id>/status')
    @staff_required
    def change_status(ticket_id):
        try:
            new_id = int(request.form.get('status_id', ''))
            if not 1 <= new_id <= 2147483647:
                abort(400)
        except ValueError:
            abort(400)
        with db() as conn:
            with conn.cursor() as cur:
                cur.execute('SELECT status_id FROM tickets WHERE ticket_id=%s FOR UPDATE', (ticket_id,))
                ticket = cur.fetchone()
                if not ticket:
                    abort(404)
                cur.execute('SELECT name FROM statuses WHERE status_id=%s', (new_id,))
                status = cur.fetchone()
                if not status:
                    abort(400)
                if new_id != ticket['status_id']:
                    cur.execute("""
                        UPDATE tickets SET status_id=%s, updated_at=CURRENT_TIMESTAMP,
                        closed_at=CASE WHEN %s THEN CURRENT_TIMESTAMP ELSE NULL END WHERE ticket_id=%s
                    """, (new_id, status['name'] in ('RESOLVED', 'CLOSED'), ticket_id))
                    cur.execute("""
                        INSERT INTO ticket_history(ticket_id,old_status_id,new_status_id,changed_by)
                        VALUES (%s,%s,%s,%s)
                    """, (ticket_id, ticket['status_id'], new_id, g.user['user_id']))
                    cur.execute("""
                        INSERT INTO audit_events(actor_id,ticket_id,action,old_value,new_value)
                        VALUES (%s,%s,'status_changed',%s,%s)
                    """, (g.user['user_id'], ticket_id, ticket['status_id'], new_id))
        return redirect(url_for('ticket_detail', ticket_id=ticket_id))

    @app.post('/tickets/<int:ticket_id>/assign')
    @staff_required
    def assign_ticket(ticket_id):
        value = request.form.get('assigned_to', '').strip()
        try:
            assignee_id = int(value) if value else None
            if assignee_id is not None and not 1 <= assignee_id <= 9223372036854775807:
                abort(400)
        except ValueError:
            abort(400)
        with db() as conn:
            with conn.cursor() as cur:
                cur.execute('SELECT assigned_to FROM tickets WHERE ticket_id=%s FOR UPDATE', (ticket_id,))
                ticket = cur.fetchone()
                if not ticket:
                    abort(404)
                if assignee_id is not None:
                    cur.execute("""
                        SELECT u.user_id FROM users u JOIN roles r ON r.role_id=u.role_id
                        WHERE u.user_id=%s AND u.is_active AND r.name IN ('SUPPORT','ADMIN')
                        AND u.email !~* %s AND (%s OR u.email !~* %s) FOR SHARE OF u, r
                    """, (assignee_id, DEMO_EMAIL.pattern,
                          not app.config.get('PRODUCTION', False), PRESENTATION_EMAIL.pattern))
                    if not cur.fetchone():
                        abort(400)
                if assignee_id != ticket['assigned_to']:
                    cur.execute('UPDATE tickets SET assigned_to=%s, updated_at=CURRENT_TIMESTAMP WHERE ticket_id=%s',
                                (assignee_id, ticket_id))
                    cur.execute("""
                        INSERT INTO audit_events(actor_id,ticket_id,action,old_value,new_value)
                        VALUES (%s,%s,'assignee_changed',%s,%s)
                    """, (g.user['user_id'], ticket_id, ticket['assigned_to'], assignee_id))
        return redirect(url_for('ticket_detail', ticket_id=ticket_id))

    @app.get('/stats')
    @staff_required
    def stats():
        rows=query('SELECT s.name,COUNT(t.ticket_id) AS count FROM statuses s LEFT JOIN tickets t ON t.status_id=s.status_id GROUP BY s.status_id,s.name ORDER BY s.status_id')
        return render_template('stats.html',rows=rows)

    return app
