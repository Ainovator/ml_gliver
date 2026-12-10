"""User-accepted dimensions, separate from the original drawing annotations."""
import json


def initialize_dimension_reviews(con):
    con.execute('''CREATE TABLE IF NOT EXISTS drawing_dimension_reviews (
        record_id TEXT PRIMARY KEY, source_sha256 TEXT NOT NULL, label TEXT NOT NULL,
        length_mm REAL NOT NULL, depth_mm REAL NOT NULL CHECK(depth_mm>0),
        evidence_json TEXT NOT NULL, accepted_at TEXT NOT NULL)''')


def apply_dimension_reviews(con, rows):
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='drawing_dimension_reviews' AND type='table'").fetchone():
        return
    reviews = {r[0]: r for r in con.execute('SELECT record_id,source_sha256,label,length_mm,depth_mm,evidence_json,accepted_at FROM drawing_dimension_reviews')}
    for row in rows:
        review = reviews.get(row.get('id'))
        if not review:
            continue
        if (row.get('source_sha256'), row.get('label'), row.get('length_mm')) != (review[1], review[2], review[3]):
            continue
        evidence = json.loads(review[5])
        if row.get('depth_mm') != evidence.get('original_depth_mm'):
            continue
        row['depth_mm'] = review[4]
        row['depth_source'] = 'pattern_unresolved' if evidence.get('status') == 'split_unresolved' else 'pattern_accepted'
        row['depth_evidence'] = evidence
        row['depth_accepted_at'] = review[6]
