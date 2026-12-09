"""Read-only inference and validation of one completed product/specification."""
import json
import math
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODEL = json.loads((HERE / 'model.json').read_text(encoding='utf-8'))


def text(value):
    return '' if value is None else str(value).strip()


def number(value):
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (ValueError, TypeError):
        return None


def mm(value):
    m = re.fullmatch(r'(\d+(?:[.,]\d+)?)\s*(мм|см)', text(value), re.I)
    return float(m[1].replace(',', '.')) * (10 if m[2].lower() == 'см' else 1) if m else None


def field(value, label):
    m = re.search(rf'(?:^|[,;]\s*){label}\s*:?\s*([^,;]+)', text(value), re.I)
    return m[1].strip() if m else ''


def tokens(value):
    s = text(value).lower().replace('ё', 'е')
    s = re.sub(r'(вельвет[\s-]*люкс|велюр\s+люкс)', 'вельветлюкс', s)
    return {MODEL['fabric_aliases'].get(t, t) for t in re.findall(r'[a-zа-я]+', s)
            if t not in MODEL['fabric_stopwords']}


def seats(value):
    s = text(value).lower().replace('ё', 'е')
    m = re.search(r'(?<!\d)([2-9])\s*-?\s*(?:х\s*)?[- ]*местн', s)
    if m:
        return int(m[1])
    for word, count in [('двухместн', 2), ('трехместн', 3), ('четырехместн', 4)]:
        if word in s:
            return count
    return None


def predict(features):
    result = MODEL['intercept']
    warnings = []
    for item in MODEL['numeric']:
        v = number(features.get(item['name']))
        if v is None or v <= 0:
            raise ValueError('Некорректный размер: ' + item['name'])
        result += (v - item['mean']) / item['scale'] * item['coefficient']
        limits = MODEL['ranges'][item['name']]
        if not limits['min'] <= v <= limits['max']:
            warnings.append('Размер вне диапазона обучения: ' + item['name'])
    if features.get('Уровень') not in ['Комфорт', 'Премиум']:
        raise ValueError('Уровень должен быть Комфорт или Премиум')
    for item in MODEL['categorical']:
        value = text(features.get(item['name']))
        if not value:
            raise ValueError('Не заполнено: ' + item['name'])
        if value not in item['weights']:
            warnings.append('Новое значение: ' + value)
        result += item['weights'].get(value, 0)
    if not math.isfinite(result) or result <= 0:
        raise ValueError('Модель вернула неположительный прогноз')
    return result, warnings


def normalize(rows):
    """One product may have several upholstery lines; don't silently select one."""
    if len(rows) != 1:
        raise ValueError('Несколько строк обивки в спецификации')
    r = rows[0]
    name = text(r.get('product_name'))
    if not (re.match(r'^Диван\s', name, re.I) or r.get('product_name') in MODEL['legacy_sofa_names']):
        raise ValueError('Не подтверждён прямой диван')
    if re.search(r'угл|образ|оттоман|эркер|стандарт|пуф|кресло|каркас|подуш|подлок', name, re.I):
        raise ValueError('Изделие вне области модели')
    if r.get('model_family_raw') and r['model_family_raw'] != 'Француз':
        raise ValueError('Другая линейка')
    if re.search(r'угл|образ|оттоман|эркер', text(r.get('model_variant_raw')), re.I):
        raise ValueError('Непрямая конструкция')
    count = seats(name)
    if count is None or (seats(r.get('model_variant_raw')) and seats(r['model_variant_raw']) != count):
        raise ValueError('Не определено или конфликтует количество мест')
    features = {'КоличествоМест': count}
    for col, label, dest in [('width', '(?:ш|ширина)', 'Ширина_мм'),
                              ('depth', '(?:г|глубина)', 'Глубина_мм'),
                              ('height', '(?:в|высота)', 'Высота_мм')]:
        explicit = mm(r.get(col + '_raw'))
        fallback = mm(field(r.get('characteristic'), label))
        if explicit and fallback and explicit != fallback:
            raise ValueError('Конфликт размеров')
        features[dest] = explicit or fallback
        if not features[dest]:
            raise ValueError('Неполные размеры с единицами')
    comfort = re.search(r'\b(комфорт|премиум)\b', name, re.I)
    if not comfort:
        raise ValueError('Нет уровня комфортности')
    features['Уровень'] = comfort[1].capitalize()
    if r.get('comfort_raw') and text(r['comfort_raw']).capitalize() != features['Уровень']:
        raise ValueError('Конфликт уровня комфортности')
    fabric = r.get('fabric_raw') or field(r.get('characteristic'), 'Ткань')
    color = r.get('color_raw') or field(r.get('characteristic'), 'Цвет')
    material = text(r.get('material_name'))
    if not r.get('material_code') or not material:
        raise ValueError('Нет подходящей обивочной ткани')
    if re.search(r'оксфорд|oxford|спанбонд|антислик', material, re.I):
        raise ValueError('Техническая ткань')
    if not tokens(fabric).intersection(tokens(material)):
        raise ValueError('Семейство обивки не сопоставлено')
    nums = {str(int(n)) for n in re.findall(r'\d+', text(color))}
    if nums:
        color_ok = nums.issubset({str(int(n)) for n in re.findall(r'\d+', material)})
    else:
        words = re.findall(r'[a-zа-я]+', text(color).lower())
        color_ok = bool(words) and all(re.search(r'(?<!\w)' + re.escape(w) + r'(?!\w)', material.lower()) for w in words)
    if not color_ok:
        raise ValueError('Цвет обивки не сопоставлен')
    if r.get('specification_is_template') or r.get('specification_inactive'):
        raise ValueError('Шаблонная или недействующая спецификация')
    if r.get('material_unit') != 'п/м' or number(r.get('output_quantity_basis')) != 1 or number(r.get('specification_output_quantity')) != 1:
        raise ValueError('Спецификация не в погонных метрах на одно изделие')
    if text(r.get('quantity_formula')):
        raise ValueError('Норматив задан формулой')
    actual = number(r.get('material_quantity'))
    if actual is None or actual <= 0 or (features['Ширина_мм'] >= 1000 and actual <= 2):
        raise ValueError('Нет корректного норматива ткани')
    features['СемействоТкани'] = ' '.join(sorted(tokens(fabric)))
    prediction, warnings = predict(features)
    return {'features': features, 'norm': actual, 'prediction': prediction, 'warnings': warnings}


def purchase_price(rows):
    """Weighted price of all same-material lines at the latest purchase time.
    Currency and unit are checked; no hidden FX or roll conversion.
    """
    if not rows:
        return None
    latest = max(str(r['purchase_date']) for r in rows)
    rows = [r for r in rows if str(r['purchase_date']) == latest]
    qty = net = gross = 0.0
    for r in rows:
        if text(r.get('unit')).lower() not in ['п/м', 'п.м.', 'пог. м', 'пог.м', 'м'] or text(r.get('currency')).lower() not in ['руб.', 'руб', 'rub', '643']:
            return None
        q, amount, vat = (number(r.get(k)) for k in ['quantity', 'amount', 'vat'])
        if q is None or q <= 0 or amount is None or amount <= 0 or vat is None or vat < 0:
            return None
        qty += q
        net += amount - vat if r.get('includes_vat') else amount
        gross += amount if r.get('includes_vat') else amount + vat
    if net <= 0 or gross < net:
        return None
    return {'net': net / qty, 'gross': gross / qty, 'purchase_date': latest,
            'documents': sorted({text(r['document_number']) for r in rows}), 'currency': 'RUB'}
