"""Local text classifier. Missing/incompatible models never prevent ticket creation."""
import logging
import math
import os
import warnings
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATEGORY_LABELS = {
    'Network': 'Сеть и интернет', 'Hardware': 'Оборудование и ремонт',
    'Software': 'Программы и сервисы', 'Account': 'Учётные записи', 'Other': 'Прочее',
}
logger = logging.getLogger(__name__)


def fallback():
    return {'category': 'Other', 'confidence': None, 'version': 'untrained'}


@lru_cache(maxsize=2)
def load_model(path, modified, size):
    try:
        import joblib
        import sklearn
        from sklearn.exceptions import InconsistentVersionWarning
        with warnings.catch_warnings():
            warnings.simplefilter('error', InconsistentVersionWarning)
            model = joblib.load(path)  # Only load trusted local project artifacts.
        if (set(model.classes_) != set(CATEGORY_LABELS)
                or not getattr(model, 'hdai_version_', '').startswith('tfidf-logreg-dorm-v1-')
                or getattr(model, 'hdai_sklearn_version_', '') != sklearn.__version__):
            raise ValueError('Incompatible model metadata')
        return model
    except Exception as error:
        logger.warning('ml_model_unavailable type=%s', type(error).__name__)
        return None


def predict_category(text):
    if not isinstance(text, str) or not text.strip():
        return fallback()
    path = Path(os.getenv('ML_MODEL_PATH') or 'models/ticket_classifier.joblib')
    if not path.is_absolute():
        path = ROOT / path
    try:
        state = path.stat()
        model = load_model(str(path), state.st_mtime_ns, state.st_size)
        if model is None:
            return fallback()
        features = model.named_steps['features'].transform([text])
        if features.nnz == 0:
            return fallback()
        probabilities = model.named_steps['classifier'].predict_proba(features)[0]
        index = int(probabilities.argmax())
        label = str(model.classes_[index])
        confidence = float(probabilities[index])
        if label not in CATEGORY_LABELS or not math.isfinite(confidence) or not 0 <= confidence <= 1:
            raise ValueError('Invalid prediction')
        return {'category': label, 'confidence': round(confidence, 4), 'version': model.hdai_version_}
    except FileNotFoundError:
        return fallback()
    except Exception as error:
        logger.warning('ml_prediction_unavailable type=%s', type(error).__name__)
        return fallback()
