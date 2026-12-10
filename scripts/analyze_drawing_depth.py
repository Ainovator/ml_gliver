"""Audit depth against a repeatable CAD contour, without changing product dimensions.

Calibration is from an explicitly titled 90 x 108 drawing. The empirical offset
is NOT a documented construction allowance and must not be used on split patterns.
Only model-space polylines are examined; unused block definitions are excluded.
"""
import collections
import html
import json
import math
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'data/yandex_drawings/depth_audit'
REFERENCE_SHA = 'ace22fdca8ee10da7c3607e1212c3fd52f03ad6f3861d87ad9b36878f4d1304a'
sys.path.insert(0, str(ROOT / 'monitor'))
from drawings import straight_drawing_catalog


def contour_markers(raw, tolerance=.1):
    """Find a long edge followed by the same two short angled notch edges.

    In a local frame along the long edge, the next vectors are (44, +/-135)
    and (135, +/-39) mm. Match both directions to recognize mirrored parts.
    No expected product depth or expected long-edge length enters this search.
    """
    found = []
    for entity in raw.get('OBJECTS', []):
        if entity.get('entity') != 'LWPOLYLINE' or entity.get('entmode') != 2 or entity.get('invisible'):
            continue
        points = entity.get('points', [])
        bulges = entity.get('bulges', [])
        count = len(points)
        if count < 4:
            continue
        for direction in (1, -1):
            for start in range(count):
                indices = [(start + j * direction) % count for j in range(4)]
                edges = [indices[j] if direction == 1 else indices[j + 1] for j in range(3)]
                if any(abs(bulges[k] if k < len(bulges) else 0) > 1e-8 for k in edges):
                    continue
                if count - 1 in edges and not (entity.get('flag', 0) & 512):
                    continue
                vectors = [[points[indices[j + 1]][a] - points[indices[j]][a] for a in range(2)] for j in range(3)]
                length = math.hypot(*vectors[0])
                if length < 100:
                    continue
                axis = [x / length for x in vectors[0]]
                projected = [(sum(v[a] * axis[a] for a in range(2)), axis[0] * v[1] - axis[1] * v[0]) for v in vectors[1:]]
                if (abs(projected[0][0] - 44) < tolerance and abs(abs(projected[0][1]) - 135) < tolerance
                        and abs(projected[1][0] - 135) < tolerance and abs(abs(projected[1][1]) - 39) < tolerance
                        and projected[0][1] * projected[1][1] > 0):
                    found.append({'handle_decimal': str(entity['handle'][-1]),
                                  'handle_hex': format(entity['handle'][-1], 'X'),
                                  'vertex': start, 'direction': direction,
                                  'length_mm': round(length, 6),
                                  'edge': [points[indices[0]], points[indices[1]]],
                                  'notch': [points[k] for k in indices],
                                  'polyline': points})
    return found


def assess(markers, caption_depth, offset, conflicts=False):
    values = sorted({round(m['length_mm'] + offset, 3) for m in markers})
    if not values:
        return {'status': 'pattern_not_found', 'candidate_depth_mm': None, 'formula_values_mm': []}
    if caption_depth is not None:
        status = 'caption_supported' if all(abs(v - caption_depth) <= 1 for v in values) else 'formula_not_applicable'
        return {'status': status, 'candidate_depth_mm': None, 'formula_values_mm': values}
    unanimous = len(markers) >= 2 and max(values) - min(values) <= .1
    return {'status': 'candidate_conflict' if unanimous and conflicts else 'geometry_candidate' if unanimous else 'ambiguous_geometry',
            'candidate_depth_mm': round(sum(values) / len(values), 3) if unanimous else None,
            'formula_values_mm': values}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    base = ROOT / 'data/yandex_drawings'
    downloads = json.loads((base / 'downloads.json').read_text(encoding='utf-8'))['files']
    by_path = {s['path']: d for d in downloads for s in d['sources']}
    with sqlite3.connect(ROOT / 'monitor/runtime/checks.sqlite3') as con:
        rows = straight_drawing_catalog(con)['rows']
    reference = next(d for d in downloads if d['sha256'] == REFERENCE_SHA)
    ref_dir = Path(reference['local_path']).parent
    ref_evidence = json.loads((ref_dir / 'extracted.json').read_text(encoding='utf-8'))
    captions = [t for t in ref_evidence['texts'] if '90 х 108' in t['text']]
    assert len(captions) >= 2, 'The calibration drawing must retain its explicit size captions'
    ref_markers = contour_markers(json.loads((ref_dir / 'dwg.json').read_text(encoding='utf-8')))
    assert len(ref_markers) == 2 and all(abs(m['length_mm'] - 683) < .01 for m in ref_markers)
    offset = round(1080 - ref_markers[0]['length_mm'], 6)
    records = []
    for row in rows:
        download = by_path[row['sources'][0]['path']]
        raw_path = Path(download['local_path']).parent / 'dwg.json'
        raw = json.loads(raw_path.read_text(encoding='utf-8')) if raw_path.exists() else {}
        units = raw.get('HEADER', {}).get('INSUNITS')
        # Unitless files can be compared numerically with the calibrated contour,
        # but their scale remains an explicit additional qualification.
        markers = contour_markers(raw) if units in (0, 4) else []
        result = assess(markers, row.get('depth_mm'), offset, bool(row.get('conflicts')))
        record = {k: row.get(k) for k in ('id', 'label', 'length_mm', 'depth_mm', 'seats', 'conflicts', 'sources')}
        record.update(result, sha256=download['sha256'], markers=markers, evidence_type='calibrated_pattern',
                      cad_units=units, units_basis='millimetres' if units == 4 else 'unitless_scale_compared_with_reference',
                      confirmed_external_depth=False)
        records.append(record)
    counts = dict(collections.Counter(r['status'] for r in records))
    unique_counts = dict(collections.Counter(status for _, status in {(r['sha256'], r['status']) for r in records}))
    audit = {'created_at': datetime.now(timezone.utc).isoformat(), 'scope': '76 rows of the current straight-upholstery dashboard',
             'method': 'Two consecutive notch vectors identify the homologous contour; depth candidate = measured long edge + calibrated offset.',
             'offset_mm': offset, 'tolerance_mm': 1, 'counts': counts, 'unique_file_counts': unique_counts,
             'reference': {'sha256': REFERENCE_SHA, 'sources': reference['sources'], 'captions': captions,
                           'caption_depth_mm': 1080, 'markers': ref_markers},
             'limits': ['An empirical pattern relationship is not an approved assembly dimension.',
                        'Split or extended patterns violate the relationship; original dimensions are not overwritten.',
                        'A filename/length conflict still blocks approval even when both contour sides agree.',
                        'Unitless files require scale confirmation; numerical congruence is only calibrated evidence.',
                        'No 1C value, fabric usage or standard depth was used to calculate candidates.'],
             'records': records}
    (OUT / 'audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding='utf-8')
    render_figure(audit)
    write_html(audit)
    print(json.dumps({'counts': counts, 'unique_file_counts': unique_counts, 'offset_mm': offset}, ensure_ascii=False))


def render_figure(audit):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    examples = []
    for depth in (900, 1000, 1080, 1200, 1300):
        row = next(r for r in audit['records'] if r['length_mm'] == 900 and r['depth_mm'] == depth and r['status'] == 'caption_supported')
        examples.append(row)
    examples.append(next(r for r in audit['records'] if r['length_mm'] == 1000 and r['depth_mm'] is None and r['seats'] == 1))
    fig, axes = plt.subplots(2, 3, figsize=(15, 11), constrained_layout=True)
    for ax, row in zip(axes.flat, examples):
        marker = max(row['markers'], key=lambda m: m['length_mm'])
        p = marker['polyline']; x0 = min(v[0] for v in p); y0 = min(v[1] for v in p)
        # These selected contours have no curved segments: plot their actual CAD vertices.
        closed = p + [p[0]]
        ax.plot([v[0] - x0 for v in closed], [v[1] - y0 for v in closed], color='#344963', linewidth=1.6)
        edge = marker['edge']; notch = marker['notch']
        ax.plot([v[0] - x0 for v in edge], [v[1] - y0 for v in edge], color='#d46912', linewidth=4)
        ax.plot([v[0] - x0 for v in notch[1:]], [v[1] - y0 for v in notch[1:]], color='#1f8a70', linewidth=3)
        length = marker['length_mm']
        title = f"Подпись: 900 × {int(row['depth_mm'])} мм" if row['depth_mm'] else 'Подпись: «Француз одноместный 100»'
        ax.set_title(title + f"\nУчасток: {length:.0f} мм; + 397 = {length + audit['offset_mm']:.0f} мм", fontsize=12)
        ax.set_aspect('equal'); ax.grid(alpha=.15); ax.set_xlabel('Координата лекала, мм'); ax.set_ylabel('Координата лекала, мм')
        ax.margins(.12)
    fig.suptitle('Одинаковый участок лекала и подписанная глубина\nОранжевый — измеряемый отрезок; зелёный — узнаваемый угол контура', fontsize=17)
    fig.savefig(OUT / 'pattern_evidence.png', dpi=140)
    plt.close(fig)


def write_html(audit):
    esc = lambda x: html.escape(str(x))
    labels = {'caption_supported': 'Подпись согласуется с лекалом', 'formula_not_applicable': 'Формула не подходит — проверить разбиение',
              'pattern_not_found': 'Нужный участок не распознан', 'geometry_candidate': 'Кандидат по геометрии',
              'candidate_conflict': 'Кандидат; есть противоречие исходных данных', 'ambiguous_geometry': 'Неоднозначная геометрия'}
    rows = []
    for r in audit['records']:
        markers = '; '.join(f"{m['handle_hex']}: {m['length_mm']:.3f} мм" for m in r['markers']) or '—'
        sources = '<br>'.join(esc(s['path']) for s in r['sources'])
        rows.append(f"<tr><td>{esc(r['label'])}<details><summary>Источник и объекты CAD</summary>{sources}<p>{markers}</p><small>SHA256: {r['sha256']}</small></details></td>"
                    f"<td>{r['length_mm'] or '—'}</td><td>{r['depth_mm'] or '—'}</td><td>{r['candidate_depth_mm'] or '—'}</td>"
                    f"<td>{labels[r['status']]}<br><small>Результаты формулы: {esc(r['formula_values_mm'])}</small><br><small>Единицы CAD: {'мм' if r['cad_units']==4 else 'не заданы; масштаб сопоставлен с опорным лекалом'}</small></td></tr>")
    text = '''<!doctype html><html lang="ru"><meta charset="utf-8"><title>Проверка глубины по лекалам</title>
<style>body{font:16px/1.6 system-ui;color:#203047;margin:36px auto;max-width:1450px;padding:0 20px}table{border-collapse:collapse;width:100%}td,th{border:1px solid #dfe5ec;padding:12px;text-align:left;vertical-align:top}th{background:#edf3fa}small{color:#657387}details{font-size:12px;max-width:650px;overflow-wrap:anywhere}img{max-width:100%}.note{padding:18px;background:#fff2df;border-left:4px solid #d46912}</style>
<h1>Проверка глубины по геометрии лекал</h1>
<p>Проверены все 76 строк текущей таблицы прямых изделий. Исходные размеры и сравнение с 1С не изменены.</p>
<p>Опорный чертёж «Француз одноместный 90.dwg» содержит две подписи «90 × 108». На двух сторонах одного контура измерено по 683 мм.
Из этого наблюдения получена разница 1080 − 683 = 397 мм. Она затем проверена на других размерах.</p>
<p>Искомый участок распознаётся по форме, без знания ожидаемой глубины: за длинным прямым отрезком следуют два скоса с проекциями 44/135 и 135/39 мм. Учитываются поворот и зеркальное расположение, исключены неиспользуемые определения блоков.</p>
<div class="note"><b>397 мм — эмпирическая разница, а не подтверждённый конструктивный припуск.</b> Формула не переносится автоматически на удлинённые и составные лекала. Кандидат по геометрии хранится отдельно от глубины, указанной в чертеже. Полная внешняя глубина требует подтверждения сборочным чертежом либо конструктором. В части файлов единицы CAD не заданы: для них также нужно подтвердить масштаб; здесь выполнено численное сопоставление с опорным лекалом.</div>
<p>Сводка по строкам: COUNTS. Несколько строк могут ссылаться на один файл; сводка по уникальным файлам: UNIQUE.</p>
<img src="pattern_evidence.png" alt="Сравнение одинакового участка лекала для глубин 900, 1000, 1080, 1200, 1300 мм и изделия с неизвестной глубиной">
<h2>Проверка каждой строки</h2><table><thead><tr><th>Изделие и источник</th><th>Длина, мм</th><th>Глубина из подписи, мм</th><th>Кандидат, мм</th><th>Результат</th></tr></thead><tbody>ROWS</tbody></table></html>'''
    counts = '; '.join(f'{labels[k]}: {v}' for k, v in audit['counts'].items())
    unique = '; '.join(f'{labels[k]}: {v}' for k, v in audit['unique_file_counts'].items())
    (OUT / 'report.html').write_text(text.replace('COUNTS', esc(counts)).replace('UNIQUE', esc(unique)).replace('ROWS', ''.join(rows)), encoding='utf-8')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
