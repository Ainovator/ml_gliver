"""Reclassify all cached records and build a strict, traceable dataset for the new page.

Only explicit product dimensions are eligible. Derived/default depths, filename-only
dimensions, component dimensions, disputed usage, partial sets and repetitions are out.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import html
import json
from pathlib import Path
import re
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'monitor'))
from verified_drawings import product_dimensions, classify_form
from review_drawing_usage import source_layouts

OUT = ROOT/'data/yandex_drawings/verified'


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def style(label, source_name='', source_path=''):
    # A product caption can omit the execution stated in its source filename.
    text = (label+' '+source_name).lower().replace('ё', 'е')
    return 'Комбо' if 'комбо' in text or 'комбо' in source_path.lower() else 'Озон' if 'озон' in text else 'Слим' if 'слим' in text else 'Основное'


def eligibility(group, layouts):
    reasons = []
    records = group['records']
    handles = {str(e.get('handle')) for r in records for e in r['evidence']}
    selected = [p for p in layouts if p['title_handle'] in handles and p['cloth']]
    declarations = sorted({v for r in records for e in r['evidence'] for v in e.get('explicit_usage_m', [])}
                          | set(group.get('related_declarations', [])))
    if any(r.get('dimension_conflict') for r in records):
        reasons.append('Размеры в подписи и имени файла противоречат друг другу')
    if not selected:
        reasons.append('Нет набора полотен с проверяемой геометрией')
    if any(re.search(r'П\s*\d+\s*[хx×]\s*\d|\b[2-9]\s*шт\b|комбо', p['title'], re.I) for p in selected):
        reasons.append('Есть кратность / альтернативный комплект; расход на одно изделие неоднозначен')
    nums = [p['panel'] for p in selected]
    if len(selected) == 1:
        if group['form']['code'] != 'pouf' or nums[0] is not None:
            reasons.append('Одно нумерованное полотно может быть частью комплекта')
    elif not nums or any(n is None for n in nums) or sorted(nums) != list(range(1, len(nums)+1)):
        reasons.append('Номера полотен неполные, повторены или отсутствуют')
    values = []
    for p in selected:
        if len(p['cloth']) != 1 or p['cloth'][0]['length_m'] is None:
            reasons.append('Неоднозначная подпись размера полотна')
            continue
        c = p['cloth'][0]; values.append(c['length_m'])
        if any(p.get(k) is None for k in ('dimension_length_mm', 'dimension_width_mm', 'outline_length_mm', 'outline_width_mm')):
            reasons.append('Не удалось однозначно проверить геометрию каждого полотна')
            continue
        if max(p['dimension_length_mm'], p['outline_length_mm']) > c['length_m']*1000+.01:
            reasons.append('Раскладка длиннее подписанного полотна')
        if max(p['dimension_width_mm'], p['outline_width_mm']) > c['width_mm']+.01:
            reasons.append('Раскладка шире подписанного полотна')
    total = round(sum(values), 6) if values and len(values)==len(selected) else None
    if declarations and (len(declarations) != 1 or total is None or abs(declarations[0]-total) > .005):
        reasons.append('Общий расход и сумма полотен различаются; этап / редакция не согласованы')
    widths = sorted({c['width_mm'] for p in selected for c in p['cloth'] if c['width_mm'] is not None})
    if widths != [1400]:
        reasons.append('Для общей модели требуется подтверждённая ширина рулона 1400 мм')
    return sorted(set(reasons)), dict(layouts=selected, declared_values_m=declarations,
                                      allocation_m=total, roll_width_mm=widths[0] if len(widths)==1 else None)


def build():
    con = sqlite3.connect(ROOT/'monitor/runtime/checks.sqlite3')
    raw = [json.loads(p[0]) for p in con.execute('SELECT payload_json FROM drawing_product_register')]
    classifications = []
    exclusions = []
    groups = {}
    for r in raw:
        form = classify_form(r)
        classifications.append(dict(id=r['id'], sha256=r['sha256'], label=r['label'], source_path=r['source_path'],
                                    evidence_type=r['evidence_type'], form=form, original_form=r['construction_type']))
        reasons = []
        if r.get('is_backup') or 'архив' in r['source_path'].lower(): reasons.append('Архив / резервная копия')
        if r['evidence_type'] != 'drawing_text': reasons.append('Нет текстового подтверждения в чертеже')
        if r['category'] == 'деталь' or r.get('material') != 'обивка / не уточнено' or r.get('material_role'):
            reasons.append('Отдельная деталь / технический материал / часть обивки')
        dims = product_dimensions(r['label'])
        if not dims: reasons.append('Нет двух явных габаритов изделия; размеры детали и расчётная глубина не используются')
        if form['code'] == 'unknown': reasons.append('Форма не установлена')
        if re.search(r'каркас|схем\w*\s+(?:пошива|сборки)|габарит\w*\s+минус', r['label'], re.I):
            reasons.append('Схема конструкции, не подтверждённая раскладка обивки изделия')
        if 'для глубины' in r['label'].lower(): reasons.append('Уточнение глубины относится к отдельному полотну')
        if reasons:
            exclusions.append(dict(ids=[r['id']], label=r['label'], form=form['label'], source_sha256=r['sha256'], reasons=reasons))
            continue
        # Normalize size spacing and punctuation; never combine different forms, sides or variants.
        side = r.get('side') or ('левый' if 'лев' in r['label'].lower() else 'правый' if 'прав' in r['label'].lower() else None)
        execution = style(r['label'], r.get('source_name', ''), r.get('source_path', ''))
        key = (r['sha256'], dims, form['code'], side, r.get('seats'), execution, r.get('variant'))
        if key not in groups:
            groups[key] = dict(records=[], form=form, width_mm=dims[0], depth_mm=dims[1],
                               side=side, seats=r.get('seats'), style=execution, variant=r.get('variant'), source_sha256=r['sha256'])
        groups[key]['records'].append(r)
    cache = {}
    accepted = []
    reviews = []
    for key, group in groups.items():
        # An unversioned stitching sheet cannot be treated as compatible with a
        # conflicting declared total merely because the latter says "variant 1".
        group['related_declarations'] = sorted({v for other_key, other in groups.items()
            if other_key[:-1] == key[:-1] and (key[-1] is None or other_key[-1] in (None, key[-1]))
            for r in other['records'] for e in r['evidence'] for v in e.get('explicit_usage_m', [])})
    for group in groups.values():
        sha = group['source_sha256']; records = group['records']
        base = dict(ids=sorted({r['id'] for r in records}), label=records[0]['label'],
                    form=group['form']['label'], source_sha256=sha)
        path = ROOT/'data/yandex_drawings/blobs'/sha/'dwg.json'
        if not path.exists():
            exclusions.append(dict(base, reasons=['Формат без проверенной CAD-геометрии']))
            continue
        if sha not in cache: cache[sha] = source_layouts(sha)
        reasons, evidence = eligibility(group, cache[sha][0])
        reviews.append(dict(base, reasons=reasons, evidence=evidence))
        if reasons:
            exclusions.append(dict(base, reasons=reasons))
            continue
        sources = list({r['source_path']: dict(name=r['source_name'], path=r['source_path'], sha256=sha) for r in records}.values())
        accepted.append(dict(id=digest(base['ids'])[:24], record_ids=base['ids'], label=base['label'],
            width_mm=group['width_mm'], depth_mm=group['depth_mm'], usage_m=evidence['allocation_m'],
            form_code=group['form']['code'], form_label=group['form']['label'], form_basis=group['form']['basis'],
            side=group['side'], style=group['style'], variant=group['variant'], seats=group['seats'],
            style_basis='Подпись изделия и название исходного файла; отсутствие отметки не доказывает одинаковую комплектацию',
            roll_width_mm=1400, sources=sources, cad_units=cache[sha][1],
            dimensions_basis='Оба габарита прямо указаны в подписи изделия; без расчётной или стандартной глубины',
            usage_basis='Сумма подписей полотен с проверкой размерных линий и контуров; расход по чертежу, не фактическое списание',
            evidence=evidence))
    # Identical design/value observations count once, retaining every independent source.
    unique = {}
    for row in accepted:
        key = tuple(row[k] for k in ('form_code','width_mm','depth_mm','usage_m','side','style','variant','seats'))
        if key in unique:
            target = unique[key]
            target['sources'] = list({s['path']:s for s in target['sources']+row['sources']}.values())
            target['record_ids'] = sorted(set(target['record_ids']+row['record_ids']))
            target.setdefault('additional_evidence', []).append(dict(sources=row['sources'], evidence=row['evidence']))
        else: unique[key] = row
    rows = sorted(unique.values(), key=lambda r:(r['width_mm'], r['depth_mm'], r['form_label'], r['usage_m']))
    now = datetime.now(timezone.utc).isoformat()
    dataset_hash = digest(rows)
    dataset = dict(built_at=now, dataset_hash=dataset_hash, rows=rows,
        counts=dict(rows=len(rows), source_files=len({s['sha256'] for r in rows for s in r['sources']}),
                    forms=dict(Counter(r['form_label'] for r in rows))),
        policy=['Только размеры изделия из подписи чертежа.', 'Только согласованные длины полотен и проверяемые контуры.',
                'Глубины, восстановленные по формуле, размеры из имени файла и детали «Дно» исключены.',
                'Рулон 1400 мм; технические материалы и фактическое списание не входят в целевую величину.',
                'Для CAD без заданных единиц геометрическая проверка условна при масштабе 1 единица = 1 мм; размеры и расход берутся из подписей.'],
        audit=dict(source_records=len(raw), identified_forms=dict(Counter(c['form']['label'] for c in classifications)),
                   rejected_groups=len(exclusions), rejection_reasons=dict(Counter(reason for r in exclusions for reason in r['reasons']))))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT/'dataset.json').write_text(json.dumps(dataset, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    audit = dict(built_at=now, classifications=classifications, reviews=reviews, exclusions=exclusions)
    (OUT/'audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding='utf-8')
    with con:
        con.execute('''CREATE TABLE IF NOT EXISTS drawing_form_reviews (
            record_id TEXT PRIMARY KEY, source_sha256 TEXT NOT NULL, evidence_json TEXT NOT NULL, reviewed_at TEXT NOT NULL)''')
        for r in classifications:
            con.execute('INSERT OR REPLACE INTO drawing_form_reviews VALUES (?,?,?,?)',
                        (r['id'],r['sha256'],json.dumps(r,ensure_ascii=False),now))
    esc=html.escape
    lines=['<!doctype html><meta charset="utf-8"><title>Проверка форм изделий</title><style>body{font:15px system-ui;margin:32px}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ddd;padding:10px;text-align:left}summary{cursor:pointer}</style>',
           f'<h1>Проверка форм и отбор данных</h1><p>В строгом наборе: {len(rows)} наблюдений.</p>',
           '<p>Значения относятся к подписанным полотнам чертежей. Расчётные глубины и неоднозначные комплекты исключены.</p>',
           '<h2>Подтверждённые подписи и согласованные полотна</h2><table><tr><th>Форма</th><th>Изделие</th><th>Ширина</th><th>Глубина</th><th>Расход, м</th></tr>']
    for r in rows: lines.append(f"<tr><td>{esc(r['form_label'])}</td><td>{esc(r['label'])}</td><td>{r['width_mm']}</td><td>{r['depth_mm']}</td><td>{r['usage_m']}</td></tr>")
    lines.append('</table><h2>Что требует уточнения</h2><table><tr><th>Форма</th><th>Подпись</th><th>Причины исключения</th></tr>')
    for r in exclusions: lines.append(f"<tr><td>{esc(r['form'])}</td><td>{esc(r['label'])}</td><td>{esc('; '.join(r['reasons']))}</td></tr>")
    lines.append('</table>')
    (OUT/'audit.html').write_text(''.join(lines), encoding='utf-8')
    print(json.dumps(dict(counts=dataset['counts'], reasons=dataset['audit']['rejection_reasons']), ensure_ascii=False))
    return dataset


if __name__ == '__main__':
    build()
