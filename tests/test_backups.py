import importlib.util
import json
import tarfile
from pathlib import Path
from unittest.mock import patch

import pytest

spec = importlib.util.spec_from_file_location('backup', Path(__file__).resolve().parents[1] / 'scripts' / 'backup.py')
backup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup)


def bundle(tmp_path):
    root = tmp_path / 'bundle'
    root.mkdir()
    (root / 'database.dump').write_bytes(b'test dump')
    with tarfile.open(root / 'uploads.tar', 'w'):
        pass
    (root / 'manifest.json').write_text(json.dumps({
        'files': {name: backup.checksum(root / name) for name in ('database.dump', 'uploads.tar')}
    }))
    return root


def test_corrupt_backup_stops_before_database_access(tmp_path):
    root = bundle(tmp_path)
    (root / 'database.dump').write_bytes(b'changed dump')
    with patch.object(backup, 'connect') as connect:
        with pytest.raises(ValueError):
            backup.restore_backup(root, 'postgresql:///helpdesk_restore_test', tmp_path / 'uploads')
    connect.assert_not_called()


def test_restore_rejects_symlink_before_database_access(tmp_path):
    root = bundle(tmp_path)
    with tarfile.open(root / 'uploads.tar', 'w') as archive:
        item = tarfile.TarInfo('file')
        item.type = tarfile.SYMTYPE
        item.linkname = '/private/secret'
        archive.addfile(item)
    manifest = json.loads((root / 'manifest.json').read_text())
    manifest['files']['uploads.tar'] = backup.checksum(root / 'uploads.tar')
    (root / 'manifest.json').write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        backup.verify_backup(root)
