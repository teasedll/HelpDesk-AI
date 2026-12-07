"""Prepare private demonstration logins and reproducible SQL; never connects to a DB."""
import argparse
import json
import os
import secrets
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash

ROOT = Path(__file__).resolve().parents[1]
PEOPLE = [
    ('Анна Лебедева', 'USER'), ('Илья Орлов', 'USER'), ('Мария Белова', 'USER'),
    ('Денис Крылов', 'USER'), ('Софья Власова', 'USER'), ('Павел Ершов', 'USER'),
    ('Алина Волкова', 'USER'), ('Кирилл Лапин', 'USER'), ('Елена Морозова', 'USER'),
    ('Никита Соколов', 'USER'), ('Вера Котова', 'USER'),
    ('Олег Миронов', 'SUPPORT'), ('Дарья Макарова', 'SUPPORT'),
    ('Артём Громов', 'SUPPORT'), ('Юлия Савина', 'SUPPORT'),
]
DEMO_FILES = {
    'network-check.txt': 'Учебное вложение. Wi-Fi виден, но страницы не открываются. Проверено на двух устройствах.\n',
    'tap-description.txt': 'Учебное вложение. После закрытия крана продолжает капать вода.\n',
    'lamp-description.txt': 'Учебное вложение. Лампа у рабочего стола не включается.\n',
}


def private_write(target, content):
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(target, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        stream.write(content)
    target.chmod(0o600)


def expected_email(index, role):
    kind, number = ('student', index + 1) if role == 'USER' else ('support', index - 10)
    return f'hdai-demo-v1-{kind}-{number:02d}@example.test'


def load_accounts(target):
    if target.exists():
        accounts = json.loads(target.read_text(encoding='utf-8'))
        if not isinstance(accounts, list) or len(accounts) != len(PEOPLE):
            raise ValueError('Неверный формат локального списка аккаунтов. Файл не изменён.')
        for index, (account, (name, role)) in enumerate(zip(accounts, PEOPLE)):
            if (account.get('name') != name or account.get('role') != role
                    or account.get('email') != expected_email(index, role)
                    or not check_password_hash(account['password_hash'], account['password'])):
                raise ValueError('Локальные данные аккаунтов не прошли проверку. Файл не изменён.')
        return accounts
    accounts = []
    for index, (name, role) in enumerate(PEOPLE):
        password = secrets.token_urlsafe(15)
        accounts.append(dict(name=name, role=role, email=expected_email(index, role),
                             password=password, password_hash=generate_password_hash(password)))
    private_write(target, json.dumps(accounts, ensure_ascii=False, indent=2) + '\n')
    return accounts


def sql_text(value):
    return "'" + value.replace("'", "''") + "'"


def prepare_accounts(root=ROOT):
    private = root / 'instance' / 'demo'
    state = private / 'accounts.private.json'
    output = root / 'database' / 'demo_data.sql'
    if output.exists() and not state.exists():
        raise ValueError('SQL уже существует, а локальных паролей нет. Получите файл паролей у команды; новые пароли не созданы.')
    accounts = load_accounts(state)
    values = ',\n'.join('        (' + ', '.join(map(sql_text, (
        item['name'], item['email'], item['role'], item['password_hash']
    ))) + ')' for item in accounts)
    template = (root / 'database' / 'demo_template.sql').read_text(encoding='utf-8')
    ready = '-- Готовый демонстрационный набор HelpDesk AI. Выполните этот файл целиком.\n'
    ready += template.split('\n', 2)[2].replace('-- ACCOUNT_VALUES', values)
    output.write_text(ready, encoding='utf-8')
    lines = [
        'HelpDesk AI — аккаунты для локальной демонстрации',
        '11 студентов и 4 сотрудника. Все имена и адреса вымышленные.',
        'Откройте http://127.0.0.1:8000/login после импорта database/demo_data.sql.',
        'Пароли различаются и чувствительны к регистру. Пробелы в начале и конце не копировать.',
        'Не публикуйте этот файл в GitHub. Передавайте только участникам команды.',
        'При HELPDESK_PRODUCTION=true вход этих аккаунтов отключён.',
        'Лимит: 5 попыток на аккаунт и 20 на IP за 15 минут, включая успешные.',
        '',
    ]
    for index, item in enumerate(accounts, 1):
        lines += [f"{index}. {item['name']} — {'студент' if item['role'] == 'USER' else 'сотрудник'}",
                  f"Почта: {item['email']}", f"Пароль: {item['password']}", '']
    private_write(private / 'demo-passwords.txt', '\n'.join(lines))
    return accounts


def install_files(root=ROOT):
    folder = root / 'instance' / 'uploads' / 'demo-v1'
    for name, content in DEMO_FILES.items():
        target = folder / name
        if target.exists() and target.read_text(encoding='utf-8') != content:
            raise ValueError(f'Вложение {name} уже существует с другим содержимым; оно не изменено.')
    for name, content in DEMO_FILES.items():
        target = folder / name
        if not target.exists():
            private_write(target, content)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--generate', action='store_true', help='Подготовить SQL и приватные пароли (для автора набора).')
    args = parser.parse_args()
    if args.generate:
        prepare_accounts()
        print('SQL подготовлен. Пароли: instance/demo/demo-passwords.txt (не для Git).')
    install_files()
    print('Учебные вложения готовы в instance/uploads/demo-v1. База не изменялась.')


if __name__ == '__main__':
    main()
