"""Build November production dashboard from an auditable 1C snapshot."""
from collections import Counter, defaultdict
import argparse
import hashlib
import json
import math
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'data/production_time/2026-11'
WORK_CODES = {'cut': '00-00010979', 'glue': '00-00001803'}
DIMENSIONS = {'width_mm': 'Ширина всего изделия', 'depth_mm': 'Глубина всего изделия', 'height_mm': 'Высота изделия'}
FRENCH_NAME = re.compile(r'\b(?:де[\s-]*франс|француз)[а-яё]*\b', re.I)


def dimension(value):
    # User confirmed that unitless dimension values in this 1C database are mm.
    m = re.fullmatch(r'\s*(\d+(?:[.,]\d+)?)\s*(мм|см|м)?\s*', str(value or ''), re.I)
    if not m:
        return None
    number = float(m[1].replace(',', '.')) * {'мм': 1, 'см': 10, 'м': 1000, None: 1}[m[2].lower() if m[2] else None]
    return number if math.isfinite(number) and number > 0 else None


def document_key(row):
    return row['document_date'], row['document_number'], row['document_line']


def product_key(row):
    return (row['row_order_date'] if row['row_order_number'] else row['header_order_date'],
            row['row_order_number'] or row['header_order_number'], row['product_key'],
            row['product_code'], row['characteristic_code'])


def work_product_key(row):
    return tuple(row[k] for k in ('order_date', 'order_number', 'product_key', 'product_code', 'characteristic_code'))


def time_value(work, quantity, full_quantity):
    if not work:
        return dict(total_minutes=None, per_unit_minutes=None, status='Нет записи', records=[])
    records = sorted({r['record_code'] for r in work})
    error = None
    if quantity <= 0 or quantity != full_quantity:
        error = 'Неполный выпуск партии'
    elif any(not r['done'] or not r['entered'] or not r['processed'] or r['pending'] for r in work):
        error = 'Выработка не подтверждена'
    elif any(not isinstance(r['duration'], (int, float)) or not math.isfinite(r['duration']) or r['duration'] < 0 for r in work):
        error = 'Некорректное время'
    record_qty = {r['record_code']: r['quantity'] for r in work}
    if not error and any(q > 0 for q in record_qty.values()) and sum(record_qty.values()) != quantity:
        error = 'Количество выработки не совпадает с выпуском'
    if error:
        return dict(total_minutes=None, per_unit_minutes=None, status=error, records=records)
    total = sum(r['duration'] for r in work)
    return dict(total_minutes=total, per_unit_minutes=total/quantity, status='Учтено', records=records,
                work_rows=len(work), quantity_source='Документ производства')


def comfort_group(value):
    matches = {name for name in ('Стандарт', 'Комфорт', 'Премиум', 'Эконом') if re.search(r'\b'+name+r'\b', value, re.I)}
    return next(iter(matches)) if len(matches) == 1 else ('Не указана' if not matches else 'Неоднозначная')


def product_type(name):
    for label, pattern in [('Чехол', r'чехол|чехлы'), ('Подиум', r'подиум'), ('Подлокотник', r'подлокотник'),
                           ('Подушка', r'подушк'), ('Пуф', r'пуф'), ('П-образный', r'\bп[\s\-–—]*образн'), ('Угловой', r'углов'),
                           ('Оттоманка', r'оттоман'), ('Кресло', r'кресл'), ('Прямой диван', r'диван|[23]-?х?\s*местн')]:
        if re.search(pattern, name, re.I):
            return label
    return 'Не определён'


def build(source, french_only=False, include_standard=False):
    attrs = defaultdict(lambda: defaultdict(set))
    for a in source['attributes']:
        if a['value'] is not None and str(a['value']).strip():
            attrs[document_key(a)][a['title']].add(str(a['value']).strip())
    products = defaultdict(list)
    for row in source['products']:
        if not source['start'] <= row['document_date'][:10] < source['end_exclusive']:
            raise ValueError('Production outside requested period')
        products[product_key(row)].append(row)
    full_quantities = defaultdict(float)
    for row in source['production_history']:
        full_quantities[product_key(row)] += row['quantity']
    work = defaultdict(list)
    identities = set()
    for row in source['work']:
        identity = row['record_code'], row['line']
        if identity in identities:
            raise ValueError('Duplicate work row')
        identities.add(identity)
        work[(work_product_key(row), row['work_code'])].append(row)
    rows, excluded = [], []
    for key, batch in products.items():
        first = batch[0]
        quantity = sum(p['quantity'] for p in batch)
        if quantity <= 0:
            raise ValueError('Nonpositive production quantity')
        values = defaultdict(set)
        for p in batch:
            for title, raw in attrs[document_key(p)].items():
                values[title].update(raw)
        configurations = sorted(values['Конфигурация'])
        comfort_source = 'Конфигурация' if configurations else 'Название изделия'
        comfort = ' / '.join(configurations) if configurations else first['product']
        if not include_standard and re.search(r'\bстандарт\b', comfort, re.I):
            excluded.append(dict(product=first['product'], quantity=quantity, comfort=comfort,
                                 comfort_source=comfort_source, reason='Комфортность Стандарт',
                                 documents=[dict(number=p['document_number'], date=p['document_date'], line=p['document_line']) for p in batch]))
            continue
        dimensions, raw_dimensions, dimension_status = {}, {}, {}
        for field, title in DIMENSIONS.items():
            raw = values[title]
            parsed = {dimension(v) for v in raw}
            dimensions[field] = next(iter(parsed)) if len(parsed) == 1 and None not in parsed else None
            raw_dimensions[field] = ' / '.join(sorted(raw))
            dimension_status[field] = 'Учтено' if dimensions[field] is not None else ('Неоднозначный размер' if raw else 'Не заполнено')
        family = sorted(values['Классификатор - Уровень 3'])
        classified_family = family[0] if len(family) == 1 else 'Без классификатора'
        resolved_family = 'Француз' if FRENCH_NAME.search(first['product']) else classified_family
        if french_only and resolved_family != 'Француз':
            excluded.append(dict(product=first['product'], quantity=quantity, comfort=comfort,
                                 comfort_source=comfort_source, reason='Другая линейка',
                                 documents=[dict(number=p['document_number'], date=p['document_date'], line=p['document_line']) for p in batch]))
            continue
        row = dict(id=hashlib.sha256(json.dumps(key, ensure_ascii=False).encode()).hexdigest()[:20],
                   product=first['product'], product_code=first['product_code'], order=key[1],
                   order_date=key[0], product_key=key[2], characteristic=first['characteristic'],
                   characteristic_code=first['characteristic_code'], quantity=quantity,
                   comfort=comfort, comfort_source=comfort_source,
                   comfort_group=comfort_group(comfort), product_type=product_type(first['product']),
                   family=resolved_family, family_raw=family,
                   family_source='Название изделия' if resolved_family != classified_family else 'Классификатор 1С',
                   produced_at=max(p['document_date'] for p in batch),
                   documents=[dict(number=p['document_number'], date=p['document_date'], line=p['document_line'], quantity=p['quantity']) for p in batch],
                   raw_dimensions=raw_dimensions, dimension_status=dimension_status, **dimensions)
        for kind, code in WORK_CODES.items():
            row[kind] = time_value(work[(key, code)], quantity, full_quantities[key])
        rows.append(row)
    rows.sort(key=lambda r: (r['produced_at'], r['order'], r['product_key']))
    summary = dict(rows=len(rows), quantity=sum(r['quantity'] for r in rows),
                   documents=len({(d['date'], d['number']) for r in rows for d in r['documents']}),
                   dimensions={k:sum(r[k] is not None for r in rows) for k in DIMENSIONS})
    for kind in WORK_CODES:
        valid = [r for r in rows if r[kind]['total_minutes'] is not None]
        summary[kind] = dict(rows=len(valid), quantity=sum(r['quantity'] for r in valid),
                             total_minutes=sum(r[kind]['total_minutes'] for r in valid),
                             statuses=dict(Counter(r[kind]['status'] for r in rows)))
    excluded_quantity = sum(r['quantity'] for r in excluded)
    assert math.isclose(summary['quantity'] + excluded_quantity, source['control']['quantity'], rel_tol=0, abs_tol=1e-7)
    unmatched = [r for r in source['work'] if work_product_key(r) not in products]
    return dict(start=source['start'], end_exclusive=source['end_exclusive'], fetched_at=source['fetched_at'],
                summary=summary, rows=rows, units=dict(dimensions='мм', time='мин/шт'),
                excluded=excluded, excluded_summary=dict(rows=len(excluded), quantity=excluded_quantity),
                scope=('Француз / ДеФранс' if french_only else 'Все изделия') + ('' if include_standard else ' · без Стандарта'),
                french_only=french_only,
                provenance=dict(production='Проведённые документы СборкаЗапасов, операция Сборка, единица шт',
                                time='ПП_Выработка.ОтработанноеВремя.Отработанно; завершённые и обработанные записи',
                                work_codes=WORK_CODES, unitless_dimensions='Миллиметры, подтверждено пользователем',
                                glue_unit='Минуты, подтверждено пользователем',
                                quantity_basis='Фактическое количество в документах производства',
                                unmatched_work_rows=len(unmatched)),
                unmatched_work=unmatched)


def main():
    global OUT
    parser = argparse.ArgumentParser()
    parser.add_argument('--directory', type=Path, default=OUT)
    parser.add_argument('--french-only', action='store_true')
    args = parser.parse_args()
    OUT = args.directory
    path = OUT / 'source/export.json'
    result = build(json.loads(path.read_text(encoding='utf-8')), french_only=args.french_only)
    result['source_sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
    dest = OUT / 'catalog.json'
    temporary = dest.with_suffix('.tmp')
    temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    temporary.replace(dest)
    print(json.dumps(result['summary'], ensure_ascii=False))


if __name__ == '__main__':
    main()
