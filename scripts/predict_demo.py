"""Show actual local model predictions without connecting to PostgreSQL."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.ml import CATEGORY_LABELS, predict_category

EXAMPLES = [
    'В комнате постоянно пропадает вайфай. Сеть подключена, но сайты не грузятся.',
    'Смеситель в душевой не перекрывает воду. Под ним лужа.',
    'После обновления Windows текстовый редактор зависает при открытии файла.',
    'Забыла пароль от университетской почты. Помогите восстановить доступ.',
    'В соседней комнате ночью громкая музыка. Просим напомнить о правилах тишины.',
]


if __name__ == '__main__':
    for text in EXAMPLES:
        result = predict_category(text)
        score = f"{result['confidence']:.0%}" if result['confidence'] is not None else 'нет прогноза'
        print(text)
        print(f"→ {CATEGORY_LABELS[result['category']]} | оценка модели: {score} | {result['version']}\n")
    print('Это примеры для показа. Оценка модели не является измеренной точностью на реальных обращениях.')
