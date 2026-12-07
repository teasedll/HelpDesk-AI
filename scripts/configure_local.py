"""Create persistent local settings. Run before starting Flask."""
import os
import re
import secrets
from pathlib import Path

root = Path(__file__).resolve().parents[1]
env_file = root / '.env'
text = env_file.read_text() if env_file.exists() else ''
if not re.search(r'^SECRET_KEY=\S+', text, re.MULTILINE):
    text = re.sub(r'^SECRET_KEY=.*\n?', '', text, flags=re.MULTILINE)
    text = text.rstrip() + '\nSECRET_KEY=' + secrets.token_hex(32) + '\n'
if not re.search(r'^DATABASE_URL=', text, re.MULTILINE):
    text += 'DATABASE_URL=postgresql://localhost:5432/helpdesk_ai\n'
if not re.search(r'^DEVELOPER_EMAIL=', text, re.MULTILINE):
    text += 'DEVELOPER_EMAIL=rff4_7-2024@mail.ru\n'
fd = os.open(env_file, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
with os.fdopen(fd, 'w') as stream:
    stream.write(text.lstrip())
env_file.chmod(0o600)
print('Локальные настройки записаны в .env с правами 600.')
