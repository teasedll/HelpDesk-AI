"""Build fictional Russian requests; keep all variants of an issue in one split."""
import csv
import json
import random
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ['text', 'category', 'group_id', 'source']


def build_dataset(root=ROOT):
    scenarios = json.loads((root / 'data/scenarios.json').read_text(encoding='utf-8'))
    splits = {name: [] for name in ('train', 'validation', 'test')}
    for category, issues in scenarios.items():
        if len(issues) != 30 or any(len(issue) != 2 for issue in issues):
            raise ValueError('Ожидалось 30 ситуаций и две формулировки на каждую категорию.')
        order = list(range(len(issues)))
        random.Random('helpdesk-ai-v1:' + category).shuffle(order)
        assignment = {index: 'train' if rank < 20 else 'validation' if rank < 25 else 'test'
                      for rank, index in enumerate(order)}
        for index, (first, second) in enumerate(issues):
            group = f'{category.lower()}-{index + 1:02d}'
            texts = [first, second, f'Здравствуйте. {first} Помогите, пожалуйста.',
                     f'{second} Проблема в нашем общежитии.']
            for text in texts:
                splits[assignment[index]].append(dict(
                    text=text, category=category, group_id=group, source='synthetic-authored-v1'))
    all_texts = [row['text'].casefold().strip() for rows in splits.values() for row in rows]
    if len(all_texts) != len(set(all_texts)):
        raise ValueError('Найдены повторяющиеся тексты.')
    for name, rows in splits.items():
        random.Random('helpdesk-ai-order-v1:' + name).shuffle(rows)
        with (root / f'data/tickets_{name}.csv').open('w', encoding='utf-8', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        print(name, len(rows), dict(Counter(row['category'] for row in rows)))
    return splits


if __name__ == '__main__':
    build_dataset()
