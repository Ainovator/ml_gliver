"""Authenticated ASGI application. Existing domain calculations remain shared with CLI."""
import base64
import hashlib
import hmac
import io
import json
import logging
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import date

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from database import connection, secret
import server
from production_store import report

log = logging.getLogger('gliver')
failures = defaultdict(deque)


def password_matches(password, encoded):
    algorithm, salt, digest = encoded.split('$')
    if algorithm != 'scrypt':
        return False
    computed = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
    return hmac.compare_digest(computed, digest)


@asynccontextmanager
async def lifespan(app):
    if not secret('DATABASE_URL') or not secret('ADMIN_PASSWORD_HASH'):
        raise RuntimeError('Database and authentication secrets are required')
    with connection() as con:
        con.execute('SELECT version FROM schema_migrations LIMIT 1').fetchone()
    yield


app = FastAPI(title='GLIVER', lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware('http')
async def security(request, call_next):
    if request.url.path == '/health':
        return await call_next(request)
    peer = request.client.host if request.client else 'unknown'
    attempts = failures[peer]
    now = time.monotonic()
    while attempts and attempts[0] < now - 60:
        attempts.popleft()
    if len(attempts) >= 10:
        return JSONResponse({'error':'Слишком много попыток. Повторите через минуту.'},429,headers={'Retry-After':'60'})
    valid = False
    try:
        scheme, encoded = request.headers.get('authorization','').split(' ',1)
        if scheme.lower() == 'basic':
            user, password = base64.b64decode(encoded, validate=True).decode().split(':',1)
            valid = hmac.compare_digest(user,secret('ADMIN_USERNAME','admin')) and password_matches(password,secret('ADMIN_PASSWORD_HASH'))
    except (ValueError, UnicodeError):
        pass
    if not valid:
        if request.headers.get('authorization'):
            attempts.append(now)
        return JSONResponse({'error':'Требуется вход'},401,headers={'WWW-Authenticate':'Basic realm="GLIVER", charset="UTF-8"'})
    attempts.clear()
    if request.method not in ('GET','HEAD'):
        origin = request.headers.get('origin')
        if (origin and origin != str(request.base_url).rstrip('/')) or not hmac.compare_digest(request.headers.get('X-Fabric-Token',''),server.TOKEN):
            return JSONResponse({'error':'Обновите страницу для подтверждения запроса'},403)
    response = await call_next(request)
    response.headers['Cache-Control']='no-store'
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['Referrer-Policy']='same-origin'
    style = "'self' 'unsafe-inline'" if request.url.path == '/production-time' else "'self'"
    response.headers['Content-Security-Policy']=f"default-src 'self'; style-src {style}; script-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'self'"
    return response


@app.get('/health')
def health():
    try:
        with connection() as con:
            con.execute('SELECT 1').fetchone()
        return {'status':'ok'}
    except Exception:
        return JSONResponse({'status':'unavailable'},503)


@app.get('/api/jobs/{job_id}')
def job_status(job_id: uuid.UUID):
    with connection() as con:
        row = con.execute('SELECT id,kind,status,created_at,started_at,finished_at,result,error FROM jobs WHERE id=?',(job_id,)).fetchone()
    return JSONResponse(jsonable_encoder(dict(row))) if row else JSONResponse({'error':'Задача не найдена'},404)


@app.post('/api/{action}')
async def command(action: str, request: Request):
    body = await request.body()
    if len(body)>10000:
        return JSONResponse({'error':'Слишком большой запрос'},413)
    try:
        payload=json.loads(body)
        if not isinstance(payload,dict):
            raise ValueError('Ожидается объект с параметрами')
        if action=='predict':
            return await run_in_threadpool(server.calculate,payload)
        if action=='connect':
            return JSONResponse({'error':'Доступ к 1С управляется секретами на сервере'},409)
        if action not in ('sync','prices','production-refresh','system-check'):
            return JSONResponse({'error':'Не найдено'},404)
        if action in ('sync','production-refresh'):
            start,end=date.fromisoformat(payload['start']),date.fromisoformat(payload['end'])
            if start>end or (end-start).days>1100:
                raise ValueError('Укажите период до трёх лет')
        identifier=uuid.uuid4()
        with connection() as con:
            # One request per kind at a time, including concurrent API calls.
            con.execute('SELECT pg_advisory_xact_lock(724115)')
            existing=con.execute("SELECT id FROM jobs WHERE kind=? AND status IN ('queued','running')",(action,)).fetchone()
            if existing:
                return JSONResponse({'error':'Такая задача уже выполняется','job_id':str(existing[0])},409)
            con.execute('INSERT INTO jobs(id,kind,payload) VALUES(?,?,?::jsonb)',(identifier,action,json.dumps(payload)))
        return JSONResponse({'job_id':str(identifier),'status':'queued'},202)
    except (KeyError,ValueError) as exc:
        return JSONResponse({'error':str(exc)},400)


class LegacyReadRoutes(server.Handler):
    """Reuse reviewed read handlers without starting a second HTTP server."""
    def __init__(self,path):
        self.path=path
    def trusted(self):
        return True  # Authentication and request policy are enforced by ASGI middleware.
    def send(self,code,body,content_type='application/json; charset=utf-8'):
        if not isinstance(body,bytes):
            body=json.dumps(body,ensure_ascii=False,allow_nan=False).encode()
        return Response(body,status_code=code,headers={'Content-Type':content_type})


@app.get('/{path:path}')
def read(path: str):
    if path in ('api/production-time','api/production-monthly'):
        try:
            value=report('production-time' if path.endswith('time') else 'production-monthly')
            if isinstance(value,dict):
                value.pop('unmatched_work',None)
                value.pop('excluded',None)
            return value
        except FileNotFoundError:
            return JSONResponse({'error':'Отчёт ещё не загружен'},404)
    return LegacyReadRoutes('/'+path).do_GET()
