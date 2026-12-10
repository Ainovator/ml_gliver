"""Strict drawing dataset: explicit product dimensions and audited cloth allocations."""
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data/yandex_drawings/verified/dataset.json'
MODEL_REPORT = ROOT / 'outputs/drawing_model/report.json'
STUDY_REPORT = ROOT / 'outputs/drawing_study/report.json'
STUDY_AUDIT = ROOT / 'outputs/drawing_study/audit.json'
ONE_C_REPORT = ROOT / 'outputs/drawing_1c_evaluation/report.json'
PAIR = re.compile(r'(?<!\d)(\d{2,4}(?:[.,]\d+)?)\s*[xх×*]\s*(\d{2,4}(?:[.,]\d+)?)(?!\d)', re.I)


def product_dimensions(label):
    # Bottom, cloth, cushion and frame dimensions must never become product dimensions.
    title = re.split(r'\b(?:дно|полл?отно|расход|ст[её]жка|подушк\w*|каркас\w*)\b', label, maxsplit=1, flags=re.I)[0]
    m = PAIR.search(title)
    if not m:
        return None
    a, b = (float(v.replace(',', '.')) for v in m.groups())
    if min(a, b) < 500 <= max(a, b):
        return None
    scale = 10 if max(a, b) < 500 else 1
    return a*scale, b*scale


def classify_form(record):
    label = record.get('label', '').lower().replace('ё', 'е')
    patterns = [('ottoman', 'Оттоманка', r'оттоман|\bотт\.'),
                ('u', 'П-образный модуль', r'\bп\s*[-– ]\s*образ'),
                ('corner', 'Угловой модуль', r'углов|\bугол\b'),
                ('pouf', 'Пуф', r'пуф'), ('chair', 'Кресло', r'кресл'),
                ('bay', 'Эркерный', r'эркер'), ('curved', 'Полукруглый', r'полукруг|круглый'),
                ('arc', 'Дугообразный', r'дугообраз|\bарка\b'), ('straight', 'Прямой модуль', r'прямой')]
    for code, name, pattern in patterns:
        if re.search(pattern, label):
            return dict(code=code, label=name, basis='Подпись изделия в чертеже' if record.get('evidence_type')!='filename' else 'Имя файла; форма предварительная')
    context = (record.get('source_name', '')+' '+record.get('source_path', '')).lower().replace('ё', 'е')
    for code, name, pattern in patterns[:-1]:
        if re.search(pattern, context):
            return dict(code=code, label=name, basis='Название файла / тематической папки')
    if (record.get('construction_type') == 'прямой' or
            re.search(r'/(?:одноместные|двухместный|трехместный|четырех - пятиместный)/', context)):
        dims = product_dimensions(record.get('label', ''))
        if dims and dims[1] > 1300:
            return dict(code='elongated_unknown', label='Удлинённый модуль · форма не установлена',
                        basis='Глубина больше 1300 мм; папка не подтверждает форму. Порог ограничивает эксперимент, а не определяет оттоманку.')
        return dict(code='straight', label='Прямой по каталогу · форма не подтверждена',
                    basis='Папка прямых модулей; явного названия формы в подписи нет')
    return dict(code='unknown', label='Форма не установлена', basis='Недостаточно однозначных указаний')


def catalog():
    if not DATA.exists():
        return dict(ready=False, rows=[], model=None)
    result = json.loads(DATA.read_text(encoding='utf-8'))
    result['ready'] = True
    result['model'] = None
    result['study'] = None
    result['one_c'] = None
    if MODEL_REPORT.exists():
        model = json.loads(MODEL_REPORT.read_text(encoding='utf-8'))
        if model.get('dataset_hash') == result['dataset_hash']:
            result['model'] = model
    if STUDY_REPORT.exists() and STUDY_AUDIT.exists():
        study = json.loads(STUDY_REPORT.read_text(encoding='utf-8'))
        audit = json.loads(STUDY_AUDIT.read_text(encoding='utf-8'))
        if study.get('source_dataset_hash') == audit.get('source_dataset_hash') == result['dataset_hash']:
            result['study'] = dict(report=study, audit=audit)
    if result['study'] and ONE_C_REPORT.exists():
        comparison = json.loads(ONE_C_REPORT.read_text(encoding='utf-8'))
        plan = comparison.get('plan', {})
        if (plan.get('drawing_dataset_hash') == result['dataset_hash'] and
                plan.get('training_report_sha256') == hashlib.sha256(STUDY_REPORT.read_bytes()).hexdigest()):
            result['one_c'] = {key: comparison[key] for key in
                               ('evaluated_at', 'total_rows', 'within_range', 'outside_range')}
    return result


def reviewed_forms(con, rows):
    """Apply provenance-bound classification without changing extraction payloads."""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='drawing_form_reviews' AND type='table'").fetchone():
        return rows
    reviews = {r[0]:(r[1],json.loads(r[2])) for r in con.execute('SELECT record_id,source_sha256,evidence_json FROM drawing_form_reviews')}
    for row in rows:
        found = reviews.get(row['id'])
        if found and found[0]==row['source_sha256'] and found[1]['label']==row['label']:
            row['reviewed_form'] = found[1]['form']
    return rows
