"""Apply the user's acceptance of the 24 audited 1080 mm depth candidates."""
import json
import sqlite3
import sys
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'monitor'))
from drawings import straight_drawing_catalog
from drawing_dimensions import initialize_dimension_reviews


def main():
    audit = json.loads((ROOT / 'data/yandex_drawings/depth_audit/audit.json').read_text(encoding='utf-8'))
    candidates = [r for r in audit['records'] if r['depth_mm'] is None and r['status'] in ('geometry_candidate', 'candidate_conflict')]
    assert len(candidates) == 24
    with sqlite3.connect(ROOT / 'monitor/runtime/checks.sqlite3') as con:
        current = {r['id']: r for r in straight_drawing_catalog(con)['rows']}
        initialize_dimension_reviews(con)
        for r in candidates:
            live = current[r['id']]
            assert (live['source_sha256'], live['label'], live['length_mm']) == (r['sha256'], r['label'], r['length_mm'])
            assert live['depth_mm'] is None or live.get('depth_source') == 'pattern_accepted'
            assert r['candidate_depth_mm'] == 1080 and len(r['markers']) == 2
            assert all(abs(m['length_mm'] - 683) < .001 for m in r['markers'])
            evidence = {'method': '683 + 397 = 1080 мм; одинаковый участок на двух сторонах лекала',
                        'reference_sha256': audit['reference']['sha256'], 'offset_mm': audit['offset_mm'],
                        'original_depth_mm': None, 'cad_units': r['cad_units'],
                        'scale_note': 'Единицы CAD не заданы; масштаб сопоставлен с опорным лекалом' if r['cad_units'] == 0 else 'Единицы CAD — мм',
                        'markers': [{k: m[k] for k in ('handle_hex', 'length_mm', 'vertex')} for m in r['markers']],
                        'acceptance': 'Пользователь подтвердил перенос размеров по лекалу в таблицу'}
            con.execute('INSERT OR IGNORE INTO drawing_dimension_reviews VALUES (?,?,?,?,?,?,?)',
                        (r['id'], r['sha256'], r['label'], r['length_mm'], 1080,
                         json.dumps(evidence, ensure_ascii=False), datetime.now(timezone.utc).isoformat()))
        result = straight_drawing_catalog(con)
        assert sum(r.get('depth_source') == 'pattern_accepted' for r in result['rows']) == 24
        print(json.dumps({'accepted_depths': 24, 'counts': result['counts']}))


if __name__ == '__main__':
    main()
