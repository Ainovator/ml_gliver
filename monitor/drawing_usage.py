"""Audited drawing allocations. Original annotations remain immutable."""
import hashlib
import json
import math


def fingerprint(row):
    keys = ('id', 'source_sha256', 'label', 'length_mm', 'evidence',
            'declared_usage_m', 'panel_total_m', 'panel_count')
    data = json.dumps({k: row.get(k) for k in keys}, ensure_ascii=False,
                      sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(data.encode('utf-8')).hexdigest()


def initialize_usage_reviews(con):
    con.execute('''CREATE TABLE IF NOT EXISTS drawing_usage_reviews (
        record_id TEXT PRIMARY KEY, source_sha256 TEXT NOT NULL,
        input_fingerprint TEXT NOT NULL, evidence_json TEXT NOT NULL,
        reviewed_at TEXT NOT NULL)''')


def apply_usage_reviews(con, rows):
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='drawing_usage_reviews' AND type='table'").fetchone():
        return
    reviews = {r[0]: r for r in con.execute('SELECT * FROM drawing_usage_reviews')}
    for row in rows:
        stored = reviews.get(row['id'])
        if not stored or stored[1] != row['source_sha256'] or stored[2] != fingerprint(row):
            continue
        audit = json.loads(stored[3])
        row['usage_review'] = audit
        row['usage_reviewed_at'] = stored[4]
        # A geometric extent, fragment or disputed sum is never a full allocation.
        value = audit['allocation_m']
        valid = (audit['status'] in ('panel_sum', 'layout_sum') and not audit.get('conflicts')
                 and isinstance(value, (int, float)) and not isinstance(value, bool)
                 and math.isfinite(value) and value > 0)
        row['usage_m'] = value if valid else None
        row['usage_basis'] = 'panels' if valid else None
        row['partial'] = not valid
        for warning in audit.get('conflicts', []):
            if warning not in row['conflicts']:
                row['conflicts'].append(warning)
        row['plot_eligible'] = bool(row['usage_m'] and row['length_mm']
                                    and not row['partial'] and not row['conflicts'])
