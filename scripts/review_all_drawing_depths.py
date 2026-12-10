"""Extend accepted contour calculations to all nominal depths, retaining exceptions."""
import json
import math
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from analyze_drawing_depth import ROOT, contour_markers
sys.path.insert(0, str(ROOT / 'monitor'))
from drawing_dimensions import initialize_dimension_reviews


def extensions(raw, width, seats):
    result = []
    for e in raw['OBJECTS']:
        if e.get('entity') != 'LWPOLYLINE' or e.get('entmode') != 2 or any(e.get('bulges', [])):
            continue
        points = e.get('points', [])
        if len(points) > 1 and math.dist(points[0], points[-1]) < .01:
            points = points[:-1]
        lengths = [math.dist(p, points[(i+1) % len(points)]) for i, p in enumerate(points)]
        # One-seat extensions have a full-width edge and a central registration notch.
        if seats == 1 and len(points) == 7 and sum(9 < v < 11 for v in lengths) == 2:
            for i, length in enumerate(lengths):
                left, right = lengths[(i-1) % len(points)], lengths[(i+1) % len(points)]
                if abs(length - (width + 390)) < .1 and abs(left-right) < .1 and 200 < left < 800:
                    result.append((round(left, 3), format(e['handle'][-1], 'X')))
        # The two-seat pilot has two equal rectangular extension pieces.
        if seats == 2 and len(points) == 4:
            if abs(lengths[0]-lengths[2]) < .1 and abs(lengths[1]-lengths[3]) < .1:
                v = min(lengths)
                if abs(max(lengths)-665) < .1 and 200 < v < 400:
                    result.append((round(v, 3), format(e['handle'][-1], 'X')))
    return result


def main():
    folder = ROOT / 'data/yandex_drawings/depth_audit'
    audit = json.loads((folder/'audit.json').read_text(encoding='utf-8'))
    results = []
    with sqlite3.connect(ROOT/'monitor/runtime/checks.sqlite3') as con:
        initialize_dimension_reviews(con)
        for r in audit['records']:
            raw = json.loads((ROOT/'data/yandex_drawings/blobs'/r['sha256']/'dwg.json').read_text(encoding='utf-8'))
            markers = contour_markers(raw, tolerance=.5)
            nominal = r['depth_mm'] if r['depth_mm'] is not None else r['candidate_depth_mm']
            values = [m['length_mm']+397 for m in markers]
            extra = []
            method = 'Участок лекала + 397 мм'
            if values and all(abs(v-nominal) <= 1 for v in values):
                status = 'supported'
            else:
                extra = extensions(raw, r['length_mm'], r['seats'])
                sizes = sorted({x[0] for x in extra})
                values = [v+sizes[0]-30 for v in values] if len(sizes) == 1 else []
                status = 'split_supported' if values and all(abs(v-nominal) <= 1 for v in values) else 'split_unresolved'
                method = 'Участок лекала + надставка + 397 − 30 мм; поправка откалибрована по подписанным размерам 1800 и 2000 мм'
            results.append({'id': r['id'], 'label': r['label'], 'depth_mm': nominal, 'status': status,
                            'calculation_mm': values, 'extension': extra, 'source_sha256': r['sha256']})
            if status == 'split_unresolved':
                method = 'Глубина сохранена из подписи. Формула с поправкой 30 мм даёт расхождение; для совпадения нужна поправка 22 мм, которая отдельно не подтверждена'
            evidence = {'method': method+'; расчёт: '+', '.join(f'{v:.3f}' for v in values)+' мм. Принятый размер: '+str(nominal)+' мм.',
                        'original_depth_mm': r['depth_mm'], 'cad_units': r['cad_units'],
                        'scale_note': 'Единицы CAD — мм' if r['cad_units']==4 else 'Единицы CAD не заданы; масштаб сопоставлен с опорным лекалом',
                        'markers': [{'handle_hex': m['handle_hex'], 'length_mm': m['length_mm']} for m in markers],
                        'extension': extra, 'calculated_range_mm': [min(values), max(values)] if values else [],
                        'acceptance': 'Пользователь подтвердил применение расчётной модели к остальным глубинам',
                        'status': status}
            # Fingerprint checks prevent applying an old audit to changed source data.
            source = con.execute('SELECT payload_json FROM drawing_product_register WHERE id=?', (r['id'],)).fetchone()
            assert source
            original = json.loads(source[0])
            assert (original['sha256'],original['label'],original['width_mm'],original['depth_mm']) == (r['sha256'],r['label'],r['length_mm'],r['depth_mm'])
            con.execute('INSERT OR REPLACE INTO drawing_dimension_reviews VALUES (?,?,?,?,?,?,?)',
                        (r['id'], r['sha256'], r['label'], r['length_mm'], nominal, json.dumps(evidence,ensure_ascii=False), datetime.now(timezone.utc).isoformat()))
    (folder/'all_depths_review.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
    from collections import Counter
    print(json.dumps(dict(Counter(r['status'] for r in results))))


if __name__ == '__main__':
    main()
