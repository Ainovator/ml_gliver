"""One background worker with durable PostgreSQL jobs and an advisory lock."""
import json
import logging
import os
import signal
import subprocess
import sys
import time
from datetime import date,timedelta
from pathlib import Path
import psycopg
from database import connection,secret
from production_store import publish_report

ROOT=Path(__file__).resolve().parents[1]
logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
stopping=False


def stop(*args):
    global stopping
    stopping=True


def execute(kind,payload,identifier):
    if kind=='system-check':
        with connection() as con:
            count=con.execute('SELECT COUNT(*) FROM checks').fetchone()[0]
        return {'ok':True,'checks':count}
    import server
    if kind=='prices':
        return {'prices':server.refresh_prices()}
    if kind=='sync':
        start,end=date.fromisoformat(payload['start']),date.fromisoformat(payload['end'])
        result=server.import_closed(server.read_closed(start,end+timedelta(days=1)))
        result.update(start=start.isoformat(),end=end.isoformat())
        if payload.get('prices',True):
            try: result['prices']=server.refresh_prices()
            except ValueError as exc: result['price_error']=str(exc)
        with connection() as con:
            con.execute('INSERT INTO runs(observed_at,payload) VALUES(?,?)',(server.now(),json.dumps(result,ensure_ascii=False)))
        return result
    if kind=='production-refresh':
        destination=ROOT/'data/production_time/jobs'/str(identifier)
        end=date.fromisoformat(payload['end'])+timedelta(days=1)
        commands=[['scripts/export_production_time.py','--start',payload['start'],'--end',end.isoformat(),'--directory',str(destination)],
                  ['scripts/build_production_time.py','--directory',str(destination),'--french-only']]
        for args in commands:
            subprocess.run([sys.executable,*args],cwd=ROOT,check=True,timeout=3600)
        digest=publish_report('production-time',destination/'catalog.json')
        return {'sha256':digest,'start':payload['start'],'end':payload['end']}
    raise ValueError('Неизвестный тип задачи')


def main():
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    with psycopg.connect(secret('DATABASE_URL'),autocommit=True) as lock:
        if not lock.execute('SELECT pg_try_advisory_lock(724116)').fetchone()[0]:
            raise RuntimeError('Worker already active')
        with connection() as con:
            con.execute("UPDATE jobs SET status='failed',finished_at=now(),error='Обработчик был перезапущен; повторите задачу' WHERE status='running'")
        while not stopping:
            with connection() as con:
                con.execute("INSERT INTO service_heartbeats(name) VALUES('worker') ON CONFLICT(name) DO UPDATE SET observed_at=now()")
                job=con.execute("SELECT id,kind,payload FROM jobs WHERE status='queued' ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1").fetchone()
                if job:con.execute("UPDATE jobs SET status='running',started_at=now() WHERE id=?",(job['id'],))
            if not job:
                time.sleep(3);continue
            logging.info('Starting job %s (%s)',job['id'],job['kind'])
            try:
                result=execute(job['kind'],job['payload'],job['id'])
                with connection() as con:con.execute("UPDATE jobs SET status='succeeded',result=?::jsonb,finished_at=now() WHERE id=?",(json.dumps(result,ensure_ascii=False),job['id']))
            except Exception:
                logging.exception('Job %s failed',job['id'])
                with connection() as con:con.execute("UPDATE jobs SET status='failed',error='Задача не завершена. Подробности в журнале обработчика.',finished_at=now() WHERE id=?",(job['id'],))
            logging.info('Finished job %s',job['id'])


if __name__=='__main__':main()
