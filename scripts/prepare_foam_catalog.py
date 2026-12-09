"""Build an auditable inspection snapshot; do not make a training dataset."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'monitor'))
from domain import number, mm

OUT = ROOT / 'data/foam_two_years'
ATTRIBUTES = {
    'class1': 'Классификатор — уровень 1', 'class2': 'Классификатор — уровень 2',
    'model_family_raw': 'Классификатор — уровень 3', 'model_variant_raw': 'Классификатор — уровень 4',
    'comfort_raw': 'Конфигурация', 'top_layer': 'Верхний слой', 'cover': 'Чехол',
    'piping': 'Кант', 'corner': 'Расположение угла',
}
GEOMETRY = {
    'width_raw': 'Ширина всего изделия', 'depth_raw': 'Глубина всего изделия',
    'height_raw': 'Высота изделия', 'seat_height_raw': 'Высота посадки',
    'back_height_raw': 'Высота спинки', 'seat_depth_raw': 'Глубина посадки',
    'back_thickness': 'Толщина спинки', 'seat_width': 'Ширина посадочного места',
    'back_thickness_width': 'Толщина спинки по ширине', 'back_thickness_depth': 'Толщина спинки по глубине',
    'back_height_depth': 'Высота спинки по глубине', 'full_back_height': 'Высота цельной спинки от пола',
    'short_back_length': 'Длина короткой спинки', 'short_back_height': 'Высота короткой спинки',
    'short_back_thickness': 'Толщина короткой спинки',
    'armrest_left_thickness': 'Толщина левого подлокотника', 'armrest_right_thickness': 'Толщина правого подлокотника',
    'armrest_left_height': 'Высота левого подлокотника', 'armrest_right_height': 'Высота правого подлокотника',
    'size_text': 'Размер (текст)',
}


def clean(value):
    return re.sub(r'\s+', ' ', str(value or '')).strip()


def family(row):
    if re.search(r'квадро', clean(row.get('product_name')), re.I) or clean(row.get('model_family_raw')).lower() == 'квадро':
        return None, 'Квадро исключён'
    mapping = {'драм': 'Драм', 'фри': 'Фри'}
    raw = clean(row.get('model_family_raw')).lower()
    if raw in mapping:
        return mapping[raw], 'Классификатор 1С'
    found = set(re.findall(r'(?<![а-яa-z])(драм|фри)(?![а-яa-z])', clean(row.get('product_name')).lower()))
    if len(found) == 1:
        return mapping[found.pop()], 'Название изделия'
    cover = clean(row.get('cover')).lower()
    if not found and cover in mapping:
        return mapping[cover], 'Поле «Чехол»'
    return None, 'Линейка не определена однозначно'


def build():
    source = json.loads((OUT / 'source/export.json').read_text(encoding='utf-8'))
    grouped = defaultdict(list)
    for row in source['rows']:
        assert source['start'] <= row['closed_at'][:10] < source['end_exclusive']
        grouped['|'.join(str(row[k]) for k in ['order_date', 'order_number', 'product_line'])].append(row)
    products, excluded = [], []
    for key, rows in grouped.items():
        row = rows[0]
        for other in rows:
            for col in ['product_name', 'specification_code', *ATTRIBUTES, *GEOMETRY]:
                assert other.get(col) == row.get(col), f'Conflicting attributes: {key}: {col}'
        fam, origin = family(row)
        if not fam:
            excluded.append({'id': key, 'name': row['product_name'], 'reason': origin})
            continue
        attrs = {k: clean(row.get(k)) for k in ATTRIBUTES}
        if attrs['class2'].lower() == 'чехлы':
            attrs['class2'] = 'Чехлы'
        materials, seen = [], set()
        for r in rows:
            if not r.get('material_code'):
                continue
            material = {k: r.get(k) for k in ['component_line', 'material_code', 'material_name', 'material_quantity',
                                           'material_unit', 'output_quantity_basis', 'quantity_formula']}
            stamp = json.dumps(material, sort_keys=True, ensure_ascii=False)
            if stamp in seen:
                continue
            seen.add(stamp)
            materials.append(material)
        if not materials:
            status = 'missing'
        elif len(materials) > 1:
            status = 'multiple'
        else:
            m = materials[0]
            if (m['material_unit'] != 'п/м' or number(m['output_quantity_basis']) != 1
                    or number(row['specification_output_quantity']) != 1 or clean(m['quantity_formula'])
                    or row['specification_is_template'] or row['specification_inactive']
                    or number(m['material_quantity']) is None or number(m['material_quantity']) <= 0):
                status = 'basis'
            else:
                status = 'one' if number(m['material_quantity']) == 1 else 'other'
        products.append({'id': key, 'order': row['order_number'], 'line': row['product_line'], 'closed': row['closed_at'],
            'name': row['product_name'], 'code': row['product_code'], 'family': fam, 'family_source': origin,
            'characteristic': row['characteristic'], 'quantity': row['product_quantity'],
            'specification': row['specification_code'], 'attrs': attrs,
            'path': [attrs[k] or 'Не заполнено' for k in ['class1', 'class2', 'model_family_raw', 'model_variant_raw']],
            'geometry': {k: clean(row.get(k)) for k in GEOMETRY},
            'fabric_expected': clean(row['fabric_raw']), 'color_expected': clean(row['color_raw']),
            'materials': materials, 'status': status})
    products.sort(key=lambda r: (r['closed'], r['order'], r['line']), reverse=True)
    counts = dict(Counter(r['status'] for r in products))
    assert len({r['id'] for r in products}) == len(products)
    assert len(products) + len(excluded) == len(grouped)
    result = {'period': {'start': source['start'], 'end': '2026-11-30'}, 'fetched_at': source['fetched_at'],
        'built_at': datetime.now(timezone.utc).isoformat(), 'products': products,
        'attribute_labels': ATTRIBUTES, 'geometry_labels': GEOMETRY,
        'summary': {'products': len(products), 'raw_products': len(grouped), 'excluded': len(excluded),
                    'families': dict(Counter(r['family'] for r in products)), 'statuses': counts,
                    'paths': len({tuple(r['path']) for r in products})},
        'notes': ['Строка — изделие в завершённом заказе; количество штук может быть больше одного.',
                  'Числа — текущие спецификации, не фактические списания и не гарантированный исторический расход.',
                  'Строки технических тканей Oxford, Оксфорд, Спанбонд и Антислик исключены запросом.',
                  'Оставшиеся ткани показаны по отдельности; сопоставление с основной обивкой ещё не подтверждено.',
                  'Норматив 1 м сохранён для проверки. Изделия не удалены и не переданы в обучение.',
                  'Дерево повторяет четыре уровня 1С. Линейка по названию не подставляется в пустой классификатор.']}
    (OUT / 'catalog.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    (OUT / 'excluded.json').write_text(json.dumps(excluded, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result['summary'], ensure_ascii=True))
    return result


if __name__ == '__main__':
    build()
