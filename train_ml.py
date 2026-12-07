"""Train on fictional requests, select on validation, evaluate on a held-out test."""
import argparse
import csv
import hashlib
import json
import os
import platform
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import joblib
import sklearn
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
from sklearn.pipeline import FeatureUnion, Pipeline

ROOT = Path(__file__).resolve().parent
LABELS = ['Account', 'Hardware', 'Network', 'Other', 'Software']


def read_splits(folder):
    result = {}
    texts, groups = set(), set()
    for split in ('train', 'validation', 'test'):
        with (folder / f'tickets_{split}.csv').open(encoding='utf-8-sig', newline='') as stream:
            rows = list(csv.DictReader(stream))
        if not rows or any(not row.get('text', '').strip() or not row.get('group_id')
                           or row.get('category') not in LABELS for row in rows):
            raise ValueError(f'Некорректные данные в {split}.')
        if {row['category'] for row in rows} != set(LABELS):
            raise ValueError(f'В {split} должны присутствовать все пять категорий.')
        current_texts = [row['text'].casefold().strip() for row in rows]
        current_groups = {row['group_id'] for row in rows}
        if len(current_texts) != len(set(current_texts)) or texts.intersection(current_texts):
            raise ValueError('Тексты повторяются внутри выборки или между выборками.')
        if groups.intersection(current_groups):
            raise ValueError('Варианты одной ситуации попали в разные выборки.')
        texts.update(current_texts)
        groups.update(current_groups)
        result[split] = rows
    return result


def make_model(with_characters, c):
    word = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, max_features=18000)
    features = FeatureUnion([
        ('words', word),
        ('characters', TfidfVectorizer(analyzer='char_wb', ngram_range=(3, 5),
                                     sublinear_tf=True, max_features=25000)),
    ]) if with_characters else word
    return Pipeline([
        ('features', features),
        ('classifier', LogisticRegression(C=c, max_iter=2000, class_weight='balanced', random_state=42)),
    ])


def scores(model, rows):
    expected = [r['category'] for r in rows]
    predicted = model.predict([r['text'] for r in rows])
    return {'accuracy': float(accuracy_score(expected, predicted)),
            'macro_f1': float(f1_score(expected, predicted, labels=LABELS, average='macro', zero_division=0))}


def train(data_dir=ROOT / 'data', output_dir=ROOT / 'models'):
    splits = read_splits(data_dir)
    candidates = [
        ('word-lr-c4', False, 4), ('word-char-lr-c4', True, 4), ('word-char-lr-c12', True, 12),
    ]
    trained = []
    selection = []
    for name, characters, c in candidates:
        model = make_model(characters, c)
        model.fit([r['text'] for r in splits['train']], [r['category'] for r in splits['train']])
        validation = scores(model, splits['validation'])
        selection.append({'name': name, 'validation': validation})
        trained.append(model)
        print(f"{name}: validation macro-F1={validation['macro_f1']:.3f}, accuracy={validation['accuracy']:.3f}")
    best_index = max(range(len(selection)), key=lambda i: (
        selection[i]['validation']['macro_f1'], selection[i]['validation']['accuracy'], -i))
    model = trained[best_index]
    test = splits['test']  # Used only after selecting the configuration on validation.
    expected = [r['category'] for r in test]
    predicted = model.predict([r['text'] for r in test])
    probabilities = model.predict_proba([r['text'] for r in test])
    dataset_hash = hashlib.sha256(b''.join(
        (data_dir / f'tickets_{split}.csv').read_bytes() for split in ('train', 'validation', 'test')
    )).hexdigest()
    version = 'tfidf-logreg-dorm-v1-' + dataset_hash[:8]
    model.hdai_version_ = version
    model.hdai_source_ = 'synthetic-authored-v1'
    model.hdai_sklearn_version_ = sklearn.__version__
    model.hdai_dataset_sha256_ = dataset_hash
    report = {
        'version': version, 'source': model.hdai_source_, 'dataset_sha256': dataset_hash,
        'created_at_utc': datetime.now(timezone.utc).isoformat(),
        'python': platform.python_version(), 'scikit_learn': sklearn.__version__, 'joblib': joblib.__version__,
        'labels': LABELS, 'selected_configuration': selection[best_index]['name'], 'selection': selection,
        'split_sizes': {name: len(rows) for name, rows in splits.items()},
        'split_groups': {name: len({r['group_id'] for r in rows}) for name, rows in splits.items()},
        'class_counts': {name: dict(Counter(r['category'] for r in rows)) for name, rows in splits.items()},
        'train': scores(model, splits['train']), 'validation': selection[best_index]['validation'],
        'test': {'accuracy': float(accuracy_score(expected, predicted)),
                 'macro_f1': float(f1_score(expected, predicted, average='macro', zero_division=0)),
                 'classification_report': classification_report(expected, predicted, labels=LABELS,
                                                                output_dict=True, zero_division=0),
                 'confusion_matrix': confusion_matrix(expected, predicted, labels=LABELS).tolist()},
        'limitations': [
            'All samples are fictional, not an independent collection of real requests.',
            'Variants of an issue stay within one split; splits share no group IDs or exact texts.',
            'Validation selects configuration; test is not used for fitting or selection.',
            'Model probability is not calibrated and is not measured accuracy on real requests.',
            'The classifier assigns a category, not an employee or a priority.',
        ],
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    pending = output_dir / '.ticket_classifier.pending'
    joblib.dump(model, pending, compress=3)
    os.replace(pending, output_dir / 'ticket_classifier.joblib')
    report['model_sha256'] = hashlib.sha256((output_dir / 'ticket_classifier.joblib').read_bytes()).hexdigest()
    (output_dir / 'evaluation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    with (output_dir / 'test_predictions.csv').open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=['group_id', 'text', 'expected', 'predicted', 'score', 'correct'])
        writer.writeheader()
        for row, actual, probability in zip(test, predicted, probabilities):
            writer.writerow(dict(group_id=row['group_id'], text=row['text'], expected=row['category'],
                                 predicted=actual, score=round(float(max(probability)), 4),
                                 correct=row['category'] == actual))
    print(f"Test accuracy={report['test']['accuracy']:.3f}; macro-F1={report['test']['macro_f1']:.3f}")
    print('Модель:', output_dir / 'ticket_classifier.joblib')
    print('Учебные данные синтетические; эти метрики не доказывают качество на реальных обращениях.')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=ROOT / 'data')
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'models')
    args = parser.parse_args()
    train(args.data_dir, args.output_dir)
