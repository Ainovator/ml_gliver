"""Read-only predictions for manually entered sofas; never writes test records."""
import hashlib
import json
import threading
from pathlib import Path

from domain import MODEL, number, predict

ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = ROOT / 'outputs/catboost_training'
REPORT = json.loads((MODEL_DIR / 'experiment.json').read_text(encoding='utf-8'))
CAT_VERSION = 'catboost-' + hashlib.sha256((MODEL_DIR / 'model.cbm').read_bytes()).hexdigest()[:12]
_cat = None
_lock = threading.Lock()


def metadata():
    return {'families': sorted(MODEL['fabric_families']), 'ranges': MODEL['ranges'],
            'models': [{'name': 'Ridge', 'version': MODEL['version']},
                       {'name': 'CatBoost', 'version': CAT_VERSION}]}


def calculate(data):
    global _cat
    if not isinstance(data, dict):
        raise ValueError('Ожидаются параметры изделия')
    features = {}
    for key, column in [('width', 'Ширина_мм'), ('depth', 'Глубина_мм'), ('height', 'Высота_мм')]:
        value = number(data.get(key))
        if isinstance(data.get(key), bool) or value is None or not 1 <= value <= 10000:
            raise ValueError('Укажите размер от 1 до 10 000 мм: ' + column)
        features[column] = value
    features['Уровень'] = data.get('comfort')
    family = data.get('family')
    if not isinstance(family, str) or family not in MODEL['fabric_families']:
        raise ValueError('Выберите семейство ткани из списка')
    features['СемействоТкани'] = family
    ridge, warnings = predict(features)
    # This deployed candidate does not use seats; fail explicitly if replaced
    # with a different schema instead of silently inventing an input value.
    if set(REPORT['features']) != set(features):
        raise ValueError('Состав признаков модели изменился; обновите форму калькулятора')
    with _lock:
        if _cat is None:
            from catboost import CatBoostRegressor
            loaded = CatBoostRegressor()
            loaded.load_model(str(MODEL_DIR / 'model.cbm'))
            _cat = loaded
        cat = float(_cat.predict([[features[c] for c in REPORT['features']]], thread_count=1)[0])
    if number(cat) is None or cat <= 0:
        raise ValueError('CatBoost не смог рассчитать положительный расход для этих параметров')
    if features['Высота_мм'] != 850:
        warnings.append('Для высот, отличных от 850 мм, данных мало; точность отдельно не подтверждена.')
    return {'features': features, 'unit': 'пог. м', 'warnings': warnings,
            'predictions': [{'name': 'Ridge', 'version': MODEL['version'], 'value': ridge},
                            {'name': 'CatBoost', 'version': CAT_VERSION, 'value': cat}],
            'difference': abs(cat - ridge)}
