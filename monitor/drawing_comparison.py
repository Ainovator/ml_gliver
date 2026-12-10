"""Compare drawing evidence with saved 1C examples without imputing dimensions.

These are candidates by stated dimensions, not a confirmed link from a drawing
revision to a specification. Absence from this sample is not absence from 1C.
"""
import json
import math
from collections import Counter


def positive(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def saved_examples(con):
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='checks'").fetchone():
        return []
    unique = {}
    for (payload,) in con.execute('SELECT payload FROM checks'):
        r = json.loads(payload)
        # The saved export uses both historical names for this same model family.
        if (not any(name in str(r.get('product', '')).lower() for name in ('француз', 'дефранс'))
                or r.get('type') != 'Диван прямой'
                or not positive(r.get('norm')) or not r.get('specification')):
            continue
        # A product can appear under multiple predictive models. Do not count it twice.
        key = tuple(r.get(k) for k in ('id', 'specification', 'norm', 'width', 'depth', 'seats', 'fabric_code'))
        unique[key] = {k: r.get(k) for k in ('id', 'order_number', 'order_date', 'line', 'closed_at',
                                          'product', 'width', 'depth', 'height', 'seats', 'comfort',
                                          'fabric', 'fabric_code', 'specification', 'norm')}
    return list(unique.values())


def compare(row, examples):
    result = {'status': 'not_in_sample', 'examples': [], 'norms_m': [], 'delta_m': [],
              'delta_reason': None, 'match_basis': [], 'confirmed_specification_link': False}
    if not positive(row.get('length_mm')):
        result.update(status='insufficient_dimensions', delta_reason='В чертеже не установлена длина')
        return result
    keys = [('length_mm', 'width', 'длина'), ('depth_mm', 'depth', 'глубина'), ('seats', 'seats', 'местность')]
    known = [(left, right, label) for left, right, label in keys if positive(row.get(left))]
    result['match_basis'] = [label for _, _, label in known]
    matches = [r for r in examples if all(r.get(right) == row[left] for left, right, _ in known)]
    result['examples'] = sorted(matches, key=lambda r: (r.get('order_date') or '', r['specification'], r['id']), reverse=True)
    result['norms_m'] = sorted({r['norm'] for r in matches})
    if not matches:
        result['delta_reason'] = 'В сохранённой выборке нет подходящих примеров'
        return result
    complete = len(known) == len(keys)
    result['status'] = 'dimensions_match' if complete else 'candidates'
    if not complete:
        result['delta_reason'] = 'Не все размеры и местность известны в чертеже'
    elif row.get('conflicts'):
        result['delta_reason'] = 'В данных чертежа есть противоречие'
    elif row.get('partial') or not positive(row.get('usage_m')):
        result['delta_reason'] = 'Полный расход по чертежу не установлен'
    elif row.get('variant') or row.get('stage'):
        result['delta_reason'] = 'Вариант или этап чертежа не сопоставлен со спецификацией'
    else:
        # A conditional comparison of the available norms, never an average or a selected winner.
        result['delta_m'] = [round(n - row['usage_m'], 6) for n in result['norms_m']]
    return result


def attach_comparison(con, catalog):
    examples = saved_examples(con)
    for row in catalog['rows']:
        row['one_c'] = compare(row, examples)
    dates = sorted(r['order_date'] for r in examples if r.get('order_date'))
    catalog['one_c'] = {'source': 'saved_checks', 'live_scan_complete': False,
                        'example_count': len(examples), 'date_from': dates[0] if dates else None,
                        'date_to': dates[-1] if dates else None,
                        'counts': dict(Counter(r['one_c']['status'] for r in catalog['rows']))}
    return catalog
