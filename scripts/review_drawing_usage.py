"""Reproducible audit of the current straight-sofa drawings, not production usage.

Uses active model-space captions and CAD dimension endpoints. No 1C/ML values,
guessed margins, or inferred repetitions are used to fill missing allocations.
Run without flags to produce a report; --apply persists provenance-bound reviews.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import html
import json
import math
from pathlib import Path
import re
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'monitor'))
from drawings import straight_drawing_catalog
from drawing_usage import fingerprint, initialize_usage_reviews
from build_french_register import CLOTH, number

OUT = ROOT / 'data/yandex_drawings/usage_audit'
NUMBER = re.compile(r'\bП\s*(\d+)', re.I)


def arc_points(center, radius, start, end):
    sweep = (end - start) % math.tau
    angles = [start, end] + [v for v in (0, math.pi/2, math.pi, 3*math.pi/2)
                             if (v-start) % math.tau <= sweep + 1e-10]
    return [(center[0]+radius*math.cos(v), center[1]+radius*math.sin(v)) for v in angles]


def outline_points(entity):
    """Extrema of lines, arcs and bulged polylines, excluding small nap arrows."""
    kind = entity.get('entity')
    if kind == 'LINE':
        return [entity['start'][:2], entity['end'][:2]]
    if kind == 'ARC':
        return arc_points(entity['center'], entity['radius'], entity['start_angle'], entity['end_angle'])
    if kind != 'LWPOLYLINE':
        return []
    pts = entity.get('points', [])
    if len(pts) == 3 and not entity.get('flag', 0) & 512:
        # The two-segment > glyph below a layout indicates nap direction.
        w = max(p[0] for p in pts)-min(p[0] for p in pts)
        h = max(p[1] for p in pts)-min(p[1] for p in pts)
        if (w < 150 and h < 80 and abs(pts[0][0]-pts[2][0]) < w*.15
                and pts[1][0] > max(pts[0][0], pts[2][0])
                and min(pts[0][1], pts[2][1]) < pts[1][1] < max(pts[0][1], pts[2][1])):
            return []
    result = list(pts)
    edges = list(zip(pts, pts[1:] + pts[:1])) if entity.get('flag', 0) & 512 else list(zip(pts, pts[1:]))
    bulges = entity.get('bulges', [])
    for i, (a, b) in enumerate(edges):
        bulge = bulges[i] if i < len(bulges) else 0
        chord = math.hypot(b[0]-a[0], b[1]-a[1])
        if abs(bulge) < 1e-12 or chord < 1e-12:
            continue
        offset = (1-bulge*bulge)/(4*bulge)
        center = ((a[0]+b[0])/2-(b[1]-a[1])*offset,
                  (a[1]+b[1])/2+(b[0]-a[0])*offset)
        radius = chord*(1+bulge*bulge)/(4*abs(bulge))
        start = math.atan2(a[1]-center[1], a[0]-center[0])
        end = math.atan2(b[1]-center[1], b[0]-center[0])
        result.extend(arc_points(center, radius, start, end) if bulge > 0 else arc_points(center, radius, end, start))
    return result


def attach_outline_bounds(layouts, objects):
    groups = {p['title_handle']: [] for p in layouts}
    arrow_tips = [o['points'][1] for o in objects if o.get('entmode') == 2
                  and o.get('entity') == 'LWPOLYLINE' and len(o.get('points', [])) == 3
                  and not outline_points(o)]
    lines = [o for o in objects if o.get('entmode') == 2 and o.get('entity') == 'LINE']
    for line in lines:
        for tip, tail in ((line['start'], line['end']), (line['end'], line['start'])):
            if not (150 < tip[0]-tail[0] < 1000 and abs(tip[1]-tail[1]) < .1):
                continue
            arms = []
            for other in lines:
                for a, b in ((other['start'], other['end']), (other['end'], other['start'])):
                    if math.dist(a[:2], tip[:2]) < .1 and 20 < tip[0]-b[0] < 150 and abs(tip[1]-b[1]) < 80:
                        arms.append(b[1]-tip[1])
            if any(v < -5 for v in arms) and any(v > 5 for v in arms):
                arrow_tips.append(tip)
    for obj in objects:
        if obj.get('entmode') != 2 or obj.get('invisible'):
            continue
        if obj.get('entity') == 'LINE' and any(math.dist(v[:2], tip[:2]) < .1
                for v in (obj['start'], obj['end']) for tip in arrow_tips):
            continue
        points = outline_points(obj)
        if not points:
            continue
        left, right = min(p[0] for p in points), max(p[0] for p in points)
        top, bottom = max(p[1] for p in points), min(p[1] for p in points)
        x, y = (left+right)/2, (top+bottom)/2
        candidates = [(abs((d['left']+d['right'])/2-x) + abs((p.get('vertical_top', p['point'][1]-400)+p.get('vertical_bottom', p['point'][1]-1800))/2-y), p['title_handle'])
                      for p in layouts for d in p['dimensions']
                      if d['left']-200 <= x <= d['right']+200
                      and p.get('vertical_bottom', p['point'][1]-4000)-200 <= y <= p.get('vertical_top', p['point'][1])+200
                      and right-left <= d['right']-d['left']+400
                      and top-bottom <= (p.get('dimension_width_mm') or 2000)+400]
        if candidates:
            groups[min(candidates)[1]].append(dict(handle=str(obj['handle'][-1]),
                                                   bounds=[left, bottom, right, top]))
    for p in layouts:
        items = groups[p['title_handle']]
        p['outline_length_mm'] = p['outline_width_mm'] = None
        if items:
            p['outline_length_mm'] = round(max(i['bounds'][2] for i in items)-min(i['bounds'][0] for i in items), 6)
            p['outline_width_mm'] = round(max(i['bounds'][3] for i in items)-min(i['bounds'][1] for i in items), 6)
            p['outline_handles'] = [i['handle'] for i in items]


def source_layouts(sha):
    folder = ROOT / 'data/yandex_drawings/blobs' / sha
    raw = json.loads((folder / 'dwg.json').read_text(encoding='utf-8'))
    extracted = json.loads((folder / 'extracted.json').read_text(encoding='utf-8'))
    titles = [t for t in extracted['texts'] if t.get('space') == 2
              and t.get('point') and 'франц' in t['text'].lower()]
    layouts = []
    for t in titles:
        m = NUMBER.search(t['text'])
        layouts.append(dict(title=t['text'], title_handle=str(t['handle']), point=t['point'],
                            panel=int(m[1]) if m else None, cloth=[], dimensions=[]))
    for t in extracted['texts']:
        if t.get('space') != 2 or not t.get('point'):
            continue
        match = CLOTH.search(t['text'])
        if not match:
            continue
        nearby = []
        for layout in layouts:
            dx = abs(layout['point'][0] - t['point'][0])
            dy = layout['point'][1] - t['point'][1]
            if dx <= 600 and 0 <= dy <= 800:
                nearby.append((dx * dx + dy * dy, layout))
        nearby.sort(key=lambda pair: pair[0])
        if not nearby or len(nearby) > 1 and nearby[1][0] <= 4 * nearby[0][0]:
            continue
        a, b = number(match[3]), number(match[4])
        explicit_number = match[1] or match[2]
        if explicit_number and nearby[0][1]['panel'] is None:
            nearby[0][1]['panel'] = int(explicit_number)
        scale = 10 if 10 <= min(a, b) and max(a, b) < 500 else 1 if min(a, b) >= 500 else None
        nearby[0][1]['cloth'].append(dict(handle=str(t['handle']), text=t['text'],
            length_m=a * scale / 1000 if scale else None,
            width_mm=b * scale if scale else None,
            units='см → м' if scale == 10 else 'мм → м' if scale == 1 else 'смешанные / неоднозначные'))
    horizontal = []
    for o in raw['OBJECTS']:
        if o.get('entmode') != 2 or o.get('entity') != 'DIMENSION_LINEAR':
            continue
        a, b = o.get('xline1_pt'), o.get('xline2_pt')
        if not a or not b:
            continue
        angle = o.get('dim_rotation', 0)
        if abs(math.sin(angle)) > .01:
            continue
        length = abs(b[0] - a[0]); left = min(a[0], b[0]); top = max(a[1], b[1])
        if length < 500:
            continue
        nearby = []
        for i, layout in enumerate(layouts):
            dx = abs(left - layout['point'][0]); dy = layout['point'][1] - top
            if dx < 1500 and -100 < dy < 4000:
                nearby.append((dx * dx + max(dy, 0) ** 2 * .1, i))
        nearby.sort()
        if not nearby:
            continue
        index = nearby[0][1]
        dim = dict(handle=str(o['handle'][-1]), length_mm=round(length, 6), left=left,
                   right=left+length, top=top, text=o.get('user_text'))
        layouts[index]['dimensions'].append(dim)
        horizontal.append((index, dim))
    for layout in layouts:
        dims = layout['dimensions']
        layout['dimension_length_mm'] = max((d['length_mm'] for d in dims), default=None)
        layout['dimension_width_mm'] = None
    # Vertical dimension assignments require lying within the associated horizontal span.
    for o in raw['OBJECTS']:
        if o.get('entmode') != 2 or o.get('entity') != 'DIMENSION_LINEAR':
            continue
        if abs(math.cos(o.get('dim_rotation', 0))) > .01:
            continue
        a, b = o.get('xline1_pt'), o.get('xline2_pt')
        if not a or not b:
            continue
        width = abs(a[1] - b[1]); x = (a[0]+b[0])/2; top = max(a[1], b[1])
        candidates = [(abs(layouts[i]['point'][1] - top), i) for i, d in horizontal
                      if d['left'] - 100 <= x <= d['right'] + 100
                      and 0 <= layouts[i]['point'][1] - top <= 4000]
        if width >= 500 and candidates:
            layout = layouts[min(candidates)[1]]
            layout['dimension_width_mm'] = max(width, layout['dimension_width_mm'] or 0)
            layout['vertical_top'] = max(a[1], b[1], layout.get('vertical_top', -math.inf))
            layout['vertical_bottom'] = min(a[1], b[1], layout.get('vertical_bottom', math.inf))
            layout.setdefault('width_handles', []).append(str(o['handle'][-1]))
    attach_outline_bounds(layouts, raw['OBJECTS'])
    return layouts, extracted.get('units')


def review(row, layouts, units):
    handles = {str(e.get('handle')) for e in row['evidence']}
    chosen = [p for p in layouts if p['title_handle'] in handles]
    audit = dict(status='unresolved', allocation_m=None, displayed_panels_sum_m=None,
        layouts=chosen, cad_units=units, conflicts=[], related_record_ids=[], reason='',
        limitation='Сумма длин показанных полотен, по одному каждого. Полнота производственного комплекта и фактическое списание чертежом не подтверждаются.',
        scale_note='Размерные линии CAD в мм.' if units == 4 else
                   'Единицы CAD не заданы. Сопоставление размерных линий с подписями выполнено при масштабе 1 единица = 1 мм; это отдельное ограничение проверки.')
    sha = row['source_sha256']
    if sha.startswith('6fed79ec'):
        if row['id'] == 'd9ed2df1ef7a74106fc3ba3d':
            chosen = audit['layouts'] = layouts
            audit['related_record_ids'] = ['7f85b4b192be091375f75801']
            audit['reason'] = 'Объединены П1, П2 и П3 одного файла 90 × 210. Уточнение «для глубины 100» относится к подписи П1 и сохранено в основании.'
        else:
            audit.update(status='fragment', reason='Это П1 того же комплекта 90 × 210. Учтено в общей сумме 6,22 м соседней записи, отдельно не суммируется.',
                         related_record_ids=['d9ed2df1ef7a74106fc3ba3d'])
    lengths = [p['cloth'][0]['length_m'] for p in chosen if len(p['cloth']) == 1]
    complete_labels = len(lengths) == len(chosen) and bool(chosen) and all(v is not None for v in lengths)
    if complete_labels:
        audit['displayed_panels_sum_m'] = round(sum(lengths), 6)
    dims = [p['dimension_length_mm'] for p in chosen]
    audit['dimension_span_m'] = round(sum(dims)/1000, 6) if dims and all(v is not None for v in dims) else None
    spans = [p['outline_length_mm'] for p in chosen]
    audit['outline_span_m'] = round(sum(spans)/1000, 6) if spans and all(v is not None for v in spans) else None
    for p in chosen:
        if len(p['cloth']) != 1:
            continue
        cloth = p['cloth'][0]
        if cloth['length_m'] is not None and p['dimension_length_mm'] is not None and p['dimension_length_mm'] > cloth['length_m']*1000 + .01:
            audit['conflicts'].append(f"{p['title']}: размерная линия {p['dimension_length_mm']:.3f} мм длиннее полотна {cloth['length_m']*1000:g} мм")
        if cloth['width_mm'] is not None and p['dimension_width_mm'] is not None and p['dimension_width_mm'] > cloth['width_mm'] + .01:
            audit['conflicts'].append(f"{p['title']}: поперечный размер {p['dimension_width_mm']:.3f} мм больше ширины полотна {cloth['width_mm']:g} мм")
        if cloth['length_m'] is not None and p['outline_length_mm'] is not None and p['outline_length_mm'] > cloth['length_m']*1000 + .01:
            audit['conflicts'].append(f"{p['title']}: контуры занимают по длине {p['outline_length_mm']:.3f} мм при подписанном полотне {cloth['length_m']*1000:g} мм")
        if cloth['width_mm'] is not None and p['outline_width_mm'] is not None and p['outline_width_mm'] > cloth['width_mm'] + .01:
            audit['conflicts'].append(f"{p['title']}: контуры занимают поперёк {p['outline_width_mm']:.3f} мм при подписанной ширине {cloth['width_mm']:g} мм")
    nums = [p['panel'] for p in chosen]
    sequential = all(n is not None for n in nums) and sorted(nums) == list(range(1, len(nums)+1))
    if audit['status'] != 'fragment' and complete_labels and sequential and len(chosen) >= 2 and not audit['conflicts']:
        audit.update(status='panel_sum', allocation_m=audit['displayed_panels_sum_m'])
        audit['reason'] = audit['reason'] or 'Сложены подписи уникальных последовательных полотен. Длины сверены с размерными линиями раскладок.'
    if sha.startswith('0c197be7') and complete_labels and len(chosen) == 3 and not audit['conflicts']:
        audit.update(status='layout_sum', allocation_m=audit['displayed_panels_sum_m'],
            reason='Три отдельные раскладки изделия 115: 1,64 + 2,00 + 1,64 = 5,28 м. Полотна не пронумерованы; это сумма показанных раскладок.')
    if sha.startswith(('bdf01643', '3d3527de')):
        audit.update(status='alternatives', allocation_m=None,
            reason='В одном файле показаны П2 и П2 × 2 (две копии уже расположены на одном полотне). Для расхода на изделие нужно выбрать комплект; складывать альтернативы или ещё раз умножать двойную раскладку нельзя.')
        audit['alternatives'] = ([{'formula':'П1 + П2 × 2: 2,45 + 2,40', 'total_m':4.85},
                                 {'formula':'П1 + одиночное П2: 2,45 + 1,20', 'total_m':3.65,
                                  'note':'1,20 м требует подтверждения смешанной подписи «1,2 × 140»'}]
                                if sha.startswith('bdf01643') else
                                [{'formula':'П1 + П2: 2,65 + 1,30', 'total_m':3.95},
                                 {'formula':'П1 + П2 × 2: 2,65 + 2,50', 'total_m':5.15}])
    if sha.startswith('ed7e88ec'):
        audit.update(status='mixed_product', allocation_m=None,
            reason='В одном файле П1 подписано 120 × 120, два других полотна — 110 × 120 с повторным номером П2. Общая сумма подписей 5,15 м не может быть приписана одному размеру. Кроме того, полотно 1,95 м короче размерной линии 1,972 м.')
    if sha.startswith('78af4145'):
        audit.update(status='mixed_product', allocation_m=None,
            reason='Полотна 1–2 подписаны для 230, полотна 3–4 для 220. Общая сумма 8,88 м не устанавливает расход ни одного из этих изделий отдельно.')
    if sha.startswith('441dc42b'):
        audit.update(status='numbering', allocation_m=None,
            reason='Сумма трёх показанных полотен 5,90 м (2,00 + 2,00 + 1,90). Подписи П1, П2, П13: до подтверждения, что П13 — третье полотно, полнота комплекта неоднозначна.')
    if sha.startswith(('ac5c1e72', '12d70c4c')):
        audit.update(status='geometry_only', allocation_m=None,
            reason='Длины отрезаемых полотен отсутствуют. Можно измерить габариты контуров и размерные линии раскладок; концевые припуски, ширина выделяемого рулона и кратность не заданы. Это геометрический габарит, не точный расход.')
    if sha.startswith('335ac05f'):
        audit.update(status='geometry_conflict', allocation_m=None,
            reason='Подписи дают 6,95 м, но П1 длиной 2,20 м не вмещает раскладку: размерная линия 2,617501 м. Сумма габаритов 7,197683 м не заменяет исправленный расход полотен.')
    if audit['conflicts']:
        audit['allocation_m'] = None
        if audit['status'] in ('panel_sum', 'layout_sum', 'unresolved'):
            audit['status'] = 'geometry_conflict'
        if not audit['reason']:
            audit['reason'] = 'Контуры раскладки выходят за подписанные размеры полотна. Требуется исправление чертежа или подтверждение размеров выделяемой ткани.'
    if not audit['reason']:
        audit['reason'] = 'Недостаточно однозначных подписей для полного комплекта.'
    return audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    con = sqlite3.connect(ROOT / 'monitor/runtime/checks.sqlite3')
    rows = straight_drawing_catalog(con, usage_reviews=False)['rows']
    sources = {sha: source_layouts(sha) for sha in {r['source_sha256'] for r in rows}}
    results = []
    for row in rows:
        audit = review(row, *sources[row['source_sha256']])
        results.append(dict(id=row['id'], label=row['label'], source_sha256=row['source_sha256'],
                            input_fingerprint=fingerprint(row), sources=row['sources'], review=audit))
    now = datetime.now(timezone.utc).isoformat()
    if args.apply:
        initialize_usage_reviews(con)
        with con:
            for r in results:
                con.execute('INSERT OR REPLACE INTO drawing_usage_reviews VALUES (?,?,?,?,?)',
                            (r['id'], r['source_sha256'], r['input_fingerprint'],
                             json.dumps(r['review'], ensure_ascii=False), now))
    counts = dict(Counter(r['review']['status'] for r in results))
    OUT.mkdir(exist_ok=True)
    report = dict(reviewed_at=now, scope='Текущая страница прямых изделий: все строки, уникальные DWG по SHA256.',
        rows=len(rows), source_files=len(sources), counts=counts, results=results)
    (OUT / 'review.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    esc = html.escape
    body = []
    for r in results:
        a = r['review']
        formulas = '; '.join(f"{p['title']}: " + ', '.join(c['text'] for c in p['cloth']) for p in a['layouts'])
        body.append(f"<tr><td>{esc(r['label'])}</td><td>{a['allocation_m'] if a['allocation_m'] is not None else '—'}</td>"
                    f"<td>{a['outline_span_m']}<br><small>По размерным линиям: {a['dimension_span_m']}</small></td><td>{esc(a['status'])}</td><td>{esc(a['reason'])}<br>{esc('; '.join(a['conflicts']))}"
                    f"<details><summary>Основание</summary>{esc(formulas)}<p>{esc(a['scale_note'])}</p><p>{esc(a['limitation'])}</p>"
                    f"<p>SHA256: {r['source_sha256']}</p></details></td></tr>")
    (OUT / 'report.html').write_text('<!doctype html><meta charset="utf-8"><title>Проверка расхода ткани</title>'
        '<style>body{font:15px system-ui;margin:30px}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ddd;padding:12px;vertical-align:top}details{margin-top:12px}</style>'
        f'<h1>Расход ткани по чертежам прямых изделий</h1><p>Проверено {len(rows)} строк из {len(sources)} уникальных DWG.</p>'
        '<p>Расход — сумма подписанных длин полотен. Габариты размерных линий показаны отдельно и не заменяют выделяемую длину ткани. Фактическое списание и полнота производственного комплекта не подтверждены.</p>'
        '<table><tr><th>Изделие</th><th>По полотнам, пог. м</th><th>Габариты CAD, м</th><th>Статус</th><th>Основание / препятствие</th></tr>'
        + ''.join(body) + '</table>', encoding='utf-8')
    print(json.dumps(dict(rows=len(rows), source_files=len(sources), counts=counts, applied=args.apply), ensure_ascii=False))
    for r in results:
        if r['review']['status'] == 'unresolved' or r['review']['conflicts']:
            print(r['id'], r['label'], r['review']['status'], r['review']['conflicts'])


if __name__ == '__main__':
    main()
