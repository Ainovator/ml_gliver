"""Monthly output and recorded labour, allocated by production document quantity."""
import json
from pathlib import Path
from build_production_time import build

ROOT = Path(__file__).resolve().parents[1]


def monthly_report(source):
    catalog = build(source, include_standard=True)
    months = {f'2025-{m:02d}': dict(month_start=f'2025-{m:02d}-01T00:00:00',
        quantity=0, quantity_with_time=0, rows=0, documents=set(), documents_with_time=set(),
        cut_minutes=None, glue_minutes=None, cut_quantity=0, glue_quantity=0) for m in range(1, 13)}
    for row in catalog['rows']:
        has_time = any(row[k]['per_unit_minutes'] is not None for k in ('cut', 'glue'))
        for doc in row['documents']:
            month = months[doc['date'][:7]]
            month['quantity'] += doc['quantity']
            month['rows'] += 1
            month['documents'].add((doc['date'], doc['number']))
            if has_time:
                month['quantity_with_time'] += doc['quantity']
                month['documents_with_time'].add((doc['date'], doc['number']))
            for kind in ('cut', 'glue'):
                minutes = row[kind]['per_unit_minutes']
                if minutes is not None:
                    month[kind + '_minutes'] = (month[kind + '_minutes'] or 0) + minutes * doc['quantity']
                    month[kind + '_quantity'] += doc['quantity']
    for month in months.values():
        for key in ('documents', 'documents_with_time'):
            month[key] = len(month[key])
    assert abs(sum(m['quantity'] for m in months.values()) - source['control']['quantity']) < 1e-7
    for kind in ('cut', 'glue'):
        assert abs(sum(m[kind + '_minutes'] or 0 for m in months.values()) - catalog['summary'][kind]['total_minutes']) < 1e-7
    return list(months.values())


if __name__ == '__main__':
    source = json.loads((ROOT / 'data/production_time/2025/source/export.json').read_text(encoding='utf-8'))
    rows = monthly_report(source)
    dest = ROOT / 'data/production_time/2025_monthly.json'
    temporary = dest.with_suffix('.tmp')
    temporary.write_text(json.dumps(rows, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    temporary.replace(dest)
    print(json.dumps(rows, ensure_ascii=False))
