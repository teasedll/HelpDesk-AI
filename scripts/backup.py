"""Private PostgreSQL + upload backups, and restoration into a new empty database."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from dotenv import dotenv_values
from psycopg import connect, sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

ROOT = Path(__file__).resolve().parents[1]
CONFIG = {**dotenv_values(ROOT / '.env'), **os.environ}


def database_environment(url):
    options = conninfo_to_dict(url)
    env = os.environ.copy()
    for option, variable in {
        'host': 'PGHOST', 'port': 'PGPORT', 'dbname': 'PGDATABASE',
        'user': 'PGUSER', 'password': 'PGPASSWORD', 'sslmode': 'PGSSLMODE',
        'service': 'PGSERVICE', 'passfile': 'PGPASSFILE', 'options': 'PGOPTIONS',
    }.items():
        if option in options:
            env[variable] = options[option]
    env['PGCONNECT_TIMEOUT'] = '10'
    return env


def run_postgres(tool, args, url):
    binary = shutil.which(tool)
    if not binary:
        binary = f'/Applications/Postgres.app/Contents/Versions/latest/bin/{tool}'
    result = subprocess.run([binary, *args], env=database_environment(url),
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if result.returncode:
        # PostgreSQL errors may contain private values. Keep them out of terminal logs.
        raise RuntimeError(f'{tool} завершился с кодом {result.returncode}.')


def checksum(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def create_backup(destination, uploads):
    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    destination.chmod(0o700)
    bundle = Path(tempfile.mkdtemp(prefix='.pending-', dir=destination))
    try:
        # Freeze the file inventory before dumping DB. Immutable uploads already present
        # can then be restored together. Stop future upload writes during a full backup.
        with tarfile.open(bundle / 'uploads.tar', 'w') as archive:
            if uploads.exists():
                for path in sorted(uploads.rglob('*')):
                    if path.is_symlink():
                        raise ValueError('Каталог вложений содержит символическую ссылку.')
                    if path.is_file():
                        archive.add(path, arcname=str(path.relative_to(uploads)), recursive=False)
        source_url = CONFIG.get('DATABASE_URL', 'postgresql://localhost:5432/helpdesk_ai')
        with connect(source_url, connect_timeout=10) as conn:
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            snapshot = conn.execute('SELECT pg_export_snapshot()').fetchone()[0]
            tables = conn.execute("""
                SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename
            """
).fetchall()
            counts = {name: conn.execute(
                sql.SQL('SELECT count(*) FROM public.{}').format(sql.Identifier(name))
            ).fetchone()[0] for (name,) in tables}
            run_postgres('pg_dump', ['--format=custom', '--no-owner', '--no-acl',
                                    '--snapshot', snapshot, '--file', str(bundle / 'database.dump')],
                         source_url)
        manifest = {
            'table_counts': counts,
            'created_at': datetime.now(timezone.utc).isoformat(),
            'files': {name: checksum(bundle / name) for name in ('database.dump', 'uploads.tar')},
        }
        (bundle / 'manifest.json').write_text(json.dumps(manifest, indent=2))
        for path in bundle.iterdir():
            path.chmod(0o600)
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        final = destination / stamp
        bundle.rename(final)
        print(f'Резервная копия сохранена: {final}')
    except Exception:
        shutil.rmtree(bundle)
        raise


def verify_backup(bundle):
    manifest = json.loads((bundle / 'manifest.json').read_text())
    for name in ('database.dump', 'uploads.tar'):
        if checksum(bundle / name) != manifest['files'][name]:
            raise ValueError(f'Контрольная сумма {name} не совпадает.')
    with tarfile.open(bundle / 'uploads.tar') as archive:
        for member in archive:
            path = Path(member.name)
            if path.is_absolute() or '..' in path.parts or not member.isfile():
                raise ValueError('Недопустимый путь или тип файла в архиве.')
    return manifest


def restore_backup(bundle, target_database, uploads):
    verify_backup(bundle)
    source = conninfo_to_dict(CONFIG.get('DATABASE_URL', 'postgresql://localhost:5432/helpdesk_ai'))
    target = conninfo_to_dict(target_database)
    # A distinct database name avoids accidentally restoring over the working database.
    if not target.get('dbname') or target['dbname'] == source.get('dbname', 'helpdesk_ai'):
        raise ValueError('Укажи отдельную пустую базу с другим именем.')
    with connect(target_database, connect_timeout=10) as conn:
        has_objects = conn.execute("""
            select exists (
                select 1 from pg_class c join pg_namespace n on n.oid=c.relnamespace
                where n.nspname not in ('pg_catalog', 'information_schema')
                  and n.nspname not like 'pg_toast%'
                  and n.nspname not like 'pg_temp_%'
            )
        """).fetchone()[0]
        if has_objects:
            raise ValueError('Целевая база содержит объекты. Нужна пустая база.')
    if uploads.exists():
        raise ValueError('Выбери новый каталог для восстановленных вложений.')
    uploads.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    staging = Path(tempfile.mkdtemp(prefix='.restore-', dir=uploads.parent))
    restored = False
    try:
        with tarfile.open(bundle / 'uploads.tar') as archive:
            archive.extractall(staging, filter='data')
        for path in staging.rglob('*'):
            path.chmod(0o700 if path.is_dir() else 0o600)
        run_postgres('pg_restore', ['--no-owner', '--no-acl', '--exit-on-error',
                                   '--single-transaction', '--dbname', target['dbname'],
                                   str(bundle / 'database.dump')], target_database)
        restored = True
        with connect(target_database, connect_timeout=10) as conn:
            expected_counts = verify_backup(bundle).get('table_counts', {})
            for name, count in expected_counts.items():
                actual = conn.execute(sql.SQL('SELECT count(*) FROM public.{}').format(
                    sql.Identifier(name))).fetchone()[0]
                if actual != count:
                    raise RuntimeError('Количество записей после восстановления не совпало.')
        staging.rename(uploads)
    except Exception as error:
        if restored:
            raise RuntimeError('Восстановление требует проверки количества записей или каталога вложений. '
                               f'Файлы находятся в {staging}.') from error
        shutil.rmtree(staging)
        raise
    print('Восстановлены отдельная база и каталог вложений.')



def check_restore(bundle):
    """Restore a backup into a new independent database and compare row counts."""
    source_url = CONFIG.get('DATABASE_URL', 'postgresql://localhost:5432/helpdesk_ai')
    name = 'helpdesk_restore_check_' + datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')
    with connect(source_url, autocommit=True, connect_timeout=10) as conn:
        conn.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
    options = conninfo_to_dict(source_url)
    options['dbname'] = name
    target_url = make_conninfo(**options)
    uploads = ROOT / 'instance' / 'restore-checks' / name
    restore_backup(bundle, target_url, uploads)
    print(f'Проверена резервная копия. Отдельная база: {name}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    backup = commands.add_parser('create')
    backup.add_argument('--destination', type=Path, default=ROOT / 'instance' / 'backups')
    backup.add_argument('--uploads', type=Path,
                        default=Path(CONFIG.get('HELPDESK_UPLOAD_FOLDER', ROOT / 'instance' / 'uploads')))
    verify = commands.add_parser('verify')
    verify.add_argument('bundle', type=Path)
    check = commands.add_parser('check')
    check.add_argument('bundle', type=Path)
    restore = commands.add_parser('restore')
    restore.add_argument('bundle', type=Path)
    restore.add_argument('--database', required=True, help='URL отдельной пустой базы')
    restore.add_argument('--uploads', required=True, type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.command == 'create':
            create_backup(args.destination, args.uploads)
        elif args.command == 'verify':
            verify_backup(args.bundle)
            print('Контрольные суммы и пути вложений проверены.')
        elif args.command == 'check':
            check_restore(args.bundle)
        else:
            restore_backup(args.bundle, args.database, args.uploads)
    except Exception as error:
        print(f'Ошибка резервного копирования: {type(error).__name__}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
