import csv
import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app import create_app
from app.ml import CATEGORY_LABELS, predict_category
from train_ml import read_splits
from tests.test_security import Database, signed_in

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('text,expected', [
    ('В комнате постоянно пропадает вайфай. Сеть подключена, но сайты не грузятся.', 'Network'),
    ('Смеситель в душевой не перекрывает воду. Под ним лужа.', 'Hardware'),
    ('После обновления Windows текстовый редактор зависает при открытии файла.', 'Software'),
    ('Забыла пароль от университетской почты. Помогите восстановить доступ.', 'Account'),
    ('В соседней комнате ночью громкая музыка. Просим напомнить о правилах тишины.', 'Other'),
])
def test_real_model_presentation_examples(monkeypatch, text, expected):
    monkeypatch.delenv('ML_MODEL_PATH', raising=False)
    result = predict_category(text)
    assert result['category'] == expected
    assert 0 < result['confidence'] <= 1
    assert result['version'].startswith('tfidf-logreg-dorm-v1-')


def test_dataset_split_and_report_have_no_overlapping_scenarios():
    splits = read_splits(ROOT / 'data')
    assert {name: len(rows) for name, rows in splits.items()} == {'train': 400, 'validation': 100, 'test': 100}
    assert len({r['group_id'] for rows in splits.values() for r in rows}) == 150
    report = json.loads((ROOT / 'models/evaluation.json').read_text())
    with (ROOT / 'models/test_predictions.csv').open(newline='', encoding='utf-8') as stream:
        rows = list(csv.DictReader(stream))
    correct = sum(row['expected'] == row['predicted'] for row in rows)
    assert len(rows) == 100
    assert report['test']['accuracy'] == correct / len(rows)


def test_training_rejects_scenario_leakage(tmp_path):
    for name in ('train', 'validation', 'test'):
        shutil.copyfile(ROOT / f'data/tickets_{name}.csv', tmp_path / f'tickets_{name}.csv')
    with (tmp_path / 'tickets_validation.csv').open(newline='', encoding='utf-8') as stream:
        rows = list(csv.DictReader(stream))
    train_group = read_splits(ROOT / 'data')['train'][0]['group_id']
    rows[0]['group_id'] = train_group
    with (tmp_path / 'tickets_validation.csv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    with pytest.raises(ValueError, match='разные выборки'):
        read_splits(tmp_path)


def test_corrupt_and_incompatible_models_fall_back_without_private_logs(monkeypatch, tmp_path, caplog):
    target = tmp_path / 'broken.joblib'
    target.write_bytes(b'corrupt')
    monkeypatch.setenv('ML_MODEL_PATH', str(target))
    with patch('joblib.load', side_effect=ValueError('private request text')):
        assert predict_category('private request text')['confidence'] is None
    assert 'private request text' not in caplog.text
    other = tmp_path / 'incompatible.joblib'
    other.write_bytes(b'other')
    monkeypatch.setenv('ML_MODEL_PATH', str(other))
    bad = SimpleNamespace(classes_=list(CATEGORY_LABELS), hdai_version_='tfidf-logreg-dorm-v1-test',
                          hdai_sklearn_version_='0.0')
    with patch('joblib.load', return_value=bad):
        assert predict_category('Не работает интернет')['confidence'] is None


def test_model_path_is_independent_of_current_directory(monkeypatch, tmp_path):
    monkeypatch.delenv('ML_MODEL_PATH', raising=False)
    monkeypatch.chdir(tmp_path)
    assert predict_category('Не работает Wi-Fi, отсутствует интернет')['category'] == 'Network'
    assert predict_category('1234567890')['confidence'] is None
    assert predict_category('')['confidence'] is None


class ModelDatabase(Database):
    def __init__(self):
        super().__init__()
        self.prediction = None

    def execute(self, sql, params=()):
        super().execute(sql, params)
        normalized = ' '.join(sql.split())
        if normalized.startswith('INSERT INTO tickets'):
            self.ticket.update(user_id=params[0], category=params[1], title=params[3], description=params[4])
            self.result = [dict(ticket_id=10)]
        elif normalized.startswith('INSERT INTO ml_predictions'):
            self.prediction = dict(category=params[1], confidence=params[2], model_version=params[3])
        elif normalized.startswith('SELECT p.confidence'):
            self.result = [self.prediction] if self.prediction else []


def test_create_ticket_saves_real_prediction_and_displays_only_to_owner(monkeypatch):
    monkeypatch.delenv('ML_MODEL_PATH', raising=False)
    database = ModelDatabase()
    app = create_app({'TESTING': True, 'SECRET_KEY': 's' * 64})
    with patch('app.connect', return_value=database):
        client = signed_in(app, 1)
        response = client.post('/tickets/new', data={
            'csrf_token': 'test-token', 'dorm': '4', 'room': '512', 'contact': '@student_demo',
            'title': 'Не работает Wi-Fi', 'description': 'Телефон подключается, но интернета нет.',
            'priority_id': '1',
        })
        assert response.status_code == 302
        assert database.ticket['category'] == 'Network'
        assert database.prediction['model_version'].startswith('tfidf-logreg-dorm-v1-')
        assert 0 < database.prediction['confidence'] <= 1
        page = client.get('/tickets/10')
        assert page.status_code == 200 and 'ИИ определил категорию' in page.text
        assert 'Сеть и интернет' in page.text
        assert 'не означает точность на реальных заявках' in page.text
        assert database.prediction['model_version'] not in page.text
        assert signed_in(app, 2).get('/tickets/10').status_code == 404


def test_missing_model_still_creates_ticket_without_fabricated_prediction(monkeypatch):
    monkeypatch.setenv('ML_MODEL_PATH', 'models/does-not-exist.joblib')
    database = ModelDatabase()
    app = create_app({'TESTING': True, 'SECRET_KEY': 's' * 64})
    with patch('app.connect', return_value=database):
        response = signed_in(app, 1).post('/tickets/new', data={
            'csrf_token': 'test-token', 'dorm': '4', 'room': '12', 'contact': '@student_demo',
            'title': 'Нет интернета', 'description': 'Проверили на двух устройствах.', 'priority_id': '1',
        })
    assert response.status_code == 302
    assert database.ticket['category'] == 'Other' and database.prediction is None
