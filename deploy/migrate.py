"""Apply versioned infrastructure migrations and import SQLite once, atomically."""
import argparse
import hashlib
import json
import sqlite3
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'monitor'))
from database import connection,translate
from production_store import publish_report


def migrate(source=None):
    with connection() as con:
        con.execute('SELECT pg_advisory_xact_lock(724117)')
        con.execute('CREATE TABLE IF NOT EXISTS schema_migrations(version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())')
        for path in sorted((ROOT/'deploy/migrations').glob('*.sql')):
            if con.execute('SELECT 1 FROM schema_migrations WHERE version=?',(path.name,)).fetchone():continue
            con.executescript(path.read_text(encoding='utf-8'))
            con.execute('INSERT INTO schema_migrations(version) VALUES(?)',(path.name,))
        if source and not con.execute("SELECT 1 FROM schema_migrations WHERE version='sqlite-bootstrap'").fetchone():
            src=sqlite3.connect('file:'+str(Path(source).resolve())+'?mode=ro',uri=True)
            tables=list(src.execute("SELECT name,sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"))
            for name,sql in tables:
                con.execute(sql)
                columns=[r[1] for r in src.execute('PRAGMA table_info("'+name+'")')]
                rows=list(src.execute('SELECT * FROM "'+name+'"'))
                insert='INSERT INTO "'+name+'" ('+','.join('"'+c+'"' for c in columns)+') VALUES ('+','.join('?' for _ in columns)+')'
                for row in rows:con.execute(insert,row)
                copied=[tuple(r) for r in con.execute('SELECT * FROM "'+name+'"')]
                # Full value reconciliation, not merely row counts.
                canonical=lambda rs: sorted(json.dumps(r,ensure_ascii=False,sort_keys=True) for r in rs)
                if canonical(rows)!=canonical(copied):raise ValueError('Migration mismatch: '+name)
                for r in src.execute('PRAGMA table_info("'+name+'")'):
                    if r[5] and r[2].upper()=='INTEGER':
                        con.execute("SELECT setval(pg_get_serial_sequence(?,?),GREATEST(COALESCE((SELECT MAX(\""+r[1]+'\") FROM "'+name+'"),0),1),EXISTS(SELECT 1 FROM "'+name+'"))',(name,r[1]))
                print(name,len(rows),flush=True)
            for _,sql in src.execute("SELECT name,sql FROM sqlite_master WHERE type='view'"):con.execute(translate(sql))
            con.execute("INSERT INTO schema_migrations(version) VALUES('sqlite-bootstrap')")
            src.close()
    for name,path in [('production-time',ROOT/'data/production_time/2025-12_2026-11/catalog.json'),('production-monthly',ROOT/'data/production_time/2025_monthly.json')]:
        with connection() as con:exists=con.execute('SELECT 1 FROM active_reports WHERE name=?',(name,)).fetchone()
        if not exists and path.exists():publish_report(name,path)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--sqlite');args=parser.parse_args();migrate(args.sqlite)
