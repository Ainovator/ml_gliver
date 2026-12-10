"""Versioned report storage; retain source files and hashes outside the web image."""
import hashlib
import json
from pathlib import Path
from database import connection

ROOT = Path(__file__).resolve().parents[1]


def publish_report(name, path):
    raw = Path(path).read_bytes()
    payload = json.loads(raw)
    digest = hashlib.sha256(raw).hexdigest()
    with connection() as con:
        con.execute('INSERT INTO report_versions(name,sha256,payload) VALUES(?,?,?::jsonb) ON CONFLICT(name,sha256) DO NOTHING', (name,digest,json.dumps(payload)))
        con.execute('INSERT INTO active_reports(name,sha256) VALUES(?,?) ON CONFLICT(name) DO UPDATE SET sha256=excluded.sha256,updated_at=now()', (name,digest))
        con.execute('INSERT INTO artifacts(path,sha256,size_bytes,kind) VALUES(?,?,?,?) ON CONFLICT(path) DO UPDATE SET sha256=excluded.sha256,size_bytes=excluded.size_bytes,updated_at=now()', (str(Path(path).relative_to(ROOT)),digest,len(raw),'report'))
    return digest


def report(name):
    with connection() as con:
        row = con.execute('SELECT v.payload FROM report_versions v JOIN active_reports a ON a.name=v.name AND a.sha256=v.sha256 WHERE a.name=?', (name,)).fetchone()
        if row is None:
            raise FileNotFoundError(name)
        return row[0]
