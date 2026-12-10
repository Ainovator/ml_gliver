"""Local completed-sofa checker. SQLite snapshots, read-only 1C SELECT, no training."""
import base64
import csv
import hashlib
import io
import json
import os
import secrets
import sqlite3
import threading
import urllib.request
from collections import defaultdict, Counter
from contextlib import contextmanager
from datetime import datetime, date, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from domain import MODEL, normalize, predict, purchase_price
from calculator import calculate, metadata as calculator_metadata
from drawings import initialize_drawings, straight_drawing_catalog
from drawing_comparison import attach_comparison
from verified_drawings import catalog as verified_drawing_catalog
from one_c_settings import authorization
from database import connection as storage_connection

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DB = Path(os.environ.get('FABRIC_DB', str(HERE / 'runtime/checks.sqlite3')))
ENDPOINT = 'http://37.143.14.181:33399/franczuz/hs/mcp/'
AUTH = authorization()
TOKEN = secrets.token_urlsafe(32)
SYNC_LOCK = threading.Lock()
PORT = int(os.environ.get('FABRIC_PORT', '8765'))
LOCK = json.loads((ROOT / 'outputs/three_year_training/split_lock.json').read_text(encoding='utf-8'))
TRAIN_IDS = set(LOCK['train_ids'])
RELATED_IDS = set(LOCK['excluded_ids'])
TEST_IDS = set(LOCK['test_ids'])


def now():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def connection():
    with storage_connection(DB) as con:
        yield con


def initialize():
    DB.parent.mkdir(parents=True, exist_ok=True)
    with connection() as con:
        initialize_drawings(con)
        con.executescript('''
        CREATE TABLE IF NOT EXISTS checks (id TEXT, model TEXT, payload TEXT NOT NULL, PRIMARY KEY(id,model));
        CREATE TABLE IF NOT EXISTS revisions (seq INTEGER PRIMARY KEY, id TEXT, model TEXT, observed_at TEXT, payload TEXT);
        CREATE TABLE IF NOT EXISTS prices (code TEXT PRIMARY KEY, checked_at TEXT, payload TEXT, source TEXT);
        CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY, observed_at TEXT, payload TEXT);
        ''')
    with (ROOT / 'outputs/three_year_training/test.csv').open(encoding='utf-8-sig', newline='') as f:
        seeds = list(csv.DictReader(f))
    for r in seeds:
        features = {c: r[c] for c in MODEL['input_columns']}
        prediction, warnings = predict(features)
        order_date, order_number, line = r['IDИзделия'].split('|')
        item = {'id': r['IDИзделия'], 'order_number': order_number, 'order_date': order_date,
                'line': int(line), 'closed_at': r['ДатаЗавершения'], 'product': r['Изделие'],
                'type': r['Тип'], 'comfort': r['Уровень'], 'seats': int(r['КоличествоМест']),
                'width': float(r['Ширина_мм']), 'depth': float(r['Глубина_мм']), 'height': float(r['Высота_мм']),
                'fabric_code': r['КодТкани'], 'fabric': r['ОбивочнаяТкань'], 'family': r['СемействоТкани'],
                'color': r['Цвет'], 'specification': r['КодСпецификации'], 'norm': float(r['РасходПоСпецификации_погм']),
                'prediction': prediction, 'warnings': warnings, 'cohort': 'test', 'model_version': MODEL['version']}
        upsert(item, seed=True)


def upsert(item, seed=False):
    payload = json.dumps(item, ensure_ascii=False, sort_keys=True)
    with connection() as con:
        old = con.execute('SELECT payload FROM checks WHERE id=? AND model=?', (item['id'], MODEL['version'])).fetchone()
        if old and (seed or old['payload'] == payload):
            return 'unchanged'
        con.execute('INSERT INTO revisions(id,model,observed_at,payload) VALUES(?,?,?,?)',
                    (item['id'], MODEL['version'], now(), payload))
        con.execute('INSERT INTO checks VALUES(?,?,?) ON CONFLICT(id,model) DO UPDATE SET payload=excluded.payload',
                    (item['id'], MODEL['version'], payload))
    return 'updated' if old else 'added'


def rpc(query, limit=2000):
    if not AUTH:
        raise ValueError('Подключите 1С: логин и пароль нужны только на время работы приложения.')
    if not query.lstrip().startswith('ВЫБРАТЬ'):
        raise ValueError('Разрешены только SELECT-запросы')
    body = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {
        'name': 'execute_query', 'arguments': {'query': query, 'maxRows': limit}}}).encode('utf-8')
    req = urllib.request.Request(ENDPOINT, data=body, headers={
        'Authorization': 'Basic ' + AUTH, 'Content-Type': 'application/json', 'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=40) as response:
            result = json.load(response)
    except Exception as exc:
        raise ValueError('Нет ответа 1С. Проверьте подключение и доступ.') from exc
    if result.get('error') or result.get('result', {}).get('isError'):
        raise ValueError('1С отклонила запрос. Данные не заменены; требуется проверка запроса.')
    try:
        data = json.loads(result['result']['content'][0]['text'])
        assert data['rowCount'] == len(data['rows'])
        return [dict(zip(data['columns'], row)) for row in data['rows']]
    except Exception as exc:
        raise ValueError('Неожиданный формат ответа 1С') from exc


def literal(value):
    return '"' + str(value).replace('"', '""') + '"'


def d1c(value):
    return f'ДАТАВРЕМЯ({value.year},{value.month},{value.day})'


def query_closed(start, end):
    template = (ROOT / 'data/francuz_three_years/source/export_query.1c').read_text(encoding='utf-8')
    # Keep one last closure across the WHOLE requested interval, even if paging.
    return template.replace('ДАТАВРЕМЯ(2023,12,1)', d1c(start)).replace('ДАТАВРЕМЯ(2026,12,1)', d1c(end))


def read_closed(start, end):
    base = query_closed(start, end)
    def page(lo, hi):
        split = base.index('УПОРЯДОЧИТЬ ПО')
        q = base[:split] + f' И Закрытия.closed_at >= {d1c(lo)} И Закрытия.closed_at < {d1c(hi)}\n' + base[split:]
        rows = rpc(q)
        if len(rows) < 2000:
            return rows
        days = (hi - lo).days
        if days <= 1:
            raise ValueError('Более 2000 строк за день: импорт остановлен без усечения данных.')
        mid = lo + timedelta(days=days // 2)
        return page(lo, mid) + page(mid, hi)
    return page(start, end)


def import_closed(rows):
    grouped = defaultdict(list)
    for r in rows:
        key = str(r['order_date']) + '|' + r['order_number'] + '|' + str(r['product_line'])
        grouped[key].append(r)
    counts = Counter()
    reasons = Counter()
    skipped = []
    for key, items in grouped.items():
        if key in TRAIN_IDS or key in RELATED_IDS:
            counts['training_or_related'] += 1
            continue
        try:
            valid = normalize(items)
        except ValueError as exc:
            counts['invalid'] += 1
            reasons[str(exc)] += 1
            skipped.append({'id': key, 'reason': str(exc)})
            continue
        r, f = items[0], valid['features']
        record = {'id': key, 'order_number': r['order_number'], 'order_date': r['order_date'],
                  'line': r['product_line'], 'closed_at': r['closed_at'], 'product': r['product_name'],
                  'type': 'Диван прямой', 'comfort': f['Уровень'], 'seats': f['КоличествоМест'],
                  'width': f['Ширина_мм'], 'depth': f['Глубина_мм'], 'height': f['Высота_мм'],
                  'fabric_code': r['material_code'], 'fabric': r['material_name'], 'family': f['СемействоТкани'],
                  'color': str(r.get('color_raw') or ''), 'specification': r['specification_code'],
                  'norm': valid['norm'], 'prediction': valid['prediction'], 'warnings': valid['warnings'],
                  'cohort': 'test' if key in TEST_IDS else 'new', 'model_version': MODEL['version']}
        counts[upsert(record)] += 1
    return {'products': len(grouped), **dict(counts), 'reasons': dict(reasons), 'skipped': skipped}


def refresh_prices():
    with connection() as con:
        codes = sorted({json.loads(r['payload'])['fabric_code'] for r in con.execute('SELECT payload FROM checks WHERE model=?', (MODEL['version'],))})
    prices = {}
    # Latest purchase up to the refresh day. It is not historical inventory cost.
    tomorrow = datetime.now(timezone.utc).date() + timedelta(days=1)
    for offset in range(0, len(codes), 60):
        selected = ','.join(literal(c) for c in codes[offset:offset+60])
        condition = ('НЕ Док.ПометкаУдаления И Док.Проведен И Док.ВидОперации = '
                     'ЗНАЧЕНИЕ(Перечисление.ВидыОперацийПриходнаяНакладная.ПоступлениеОтПоставщика) '
                     f'И Док.Дата < {d1c(tomorrow)} И Стр.Номенклатура.Код В ({selected})')
        inner = ('ВЫБРАТЬ Стр.Номенклатура КАК Материал, МАКСИМУМ(Док.Дата) КАК ПоследняяДата '
                 'ИЗ Документ.ПриходнаяНакладная.Запасы КАК Стр ВНУТРЕННЕЕ СОЕДИНЕНИЕ '
                 'Документ.ПриходнаяНакладная КАК Док ПО Стр.Ссылка=Док.Ссылка ГДЕ ' + condition +
                 ' СГРУППИРОВАТЬ ПО Стр.Номенклатура')
        query = ('ВЫБРАТЬ Стр.Номенклатура.Код КАК material_code, Док.Дата КАК purchase_date, '
                 'Док.Номер КАК document_number, Стр.ЕдиницаИзмерения КАК unit, Стр.Количество КАК quantity, '
                 'Стр.Сумма КАК amount, Стр.СуммаНДС КАК vat, Док.СуммаВключаетНДС КАК includes_vat, '
                 'Док.ВалютаДокумента КАК currency ИЗ Документ.ПриходнаяНакладная.Запасы КАК Стр '
                 'ВНУТРЕННЕЕ СОЕДИНЕНИЕ Документ.ПриходнаяНакладная КАК Док ПО Стр.Ссылка=Док.Ссылка '
                 f'ВНУТРЕННЕЕ СОЕДИНЕНИЕ ({inner}) КАК Последние '
                 'ПО Стр.Номенклатура=Последние.Материал И Док.Дата=Последние.ПоследняяДата ГДЕ ' + condition)
        result = rpc(query)
        if len(result) >= 2000:
            raise ValueError('Ответ цен достиг лимита; обновление цен не применено.')
        by_code = defaultdict(list)
        for r in result:
            by_code[r['material_code']].append(r)
        for code in codes[offset:offset+60]:
            price = purchase_price(by_code[code])
            prices[code] = (price, by_code[code])
    # Commit only after all pages succeed; no partial price refresh.
    with connection() as con:
        for code, (price, source) in prices.items():
            con.execute('INSERT INTO prices VALUES(?,?,?,?) ON CONFLICT(code) DO UPDATE SET checked_at=excluded.checked_at,payload=excluded.payload,source=excluded.source',
                        (code, now(), json.dumps(price, ensure_ascii=False), json.dumps(source, ensure_ascii=False)))
    return {'fabrics': len(codes), 'with_price': sum(p[0] is not None for p in prices.values())}


def state():
    with connection() as con:
        prices = {r['code']: (json.loads(r['payload']), r['checked_at']) for r in con.execute('SELECT * FROM prices')}
        rows = []
        for r in con.execute('SELECT payload FROM checks WHERE model=?', (MODEL['version'],)):
            item = json.loads(r['payload'])
            item['error'] = item['prediction'] - item['norm']
            item['absolute_error'] = abs(item['error'])
            item['percent_error'] = item['absolute_error'] / item['norm'] * 100
            item['price'], item['price_checked_at'] = prices.get(item['fabric_code'], (None, None))
            rows.append(item)
        last = con.execute('SELECT observed_at,payload FROM runs ORDER BY id DESC LIMIT 1').fetchone()
    return {'rows': rows, 'model': {'version': MODEL['version'], 'target': MODEL['target']},
            'connected': bool(AUTH), 'token': TOKEN, 'last_run': dict(last) if last else None,
            'calculator': calculator_metadata(),
            'price_basis': 'Последняя проведённая закупка у поставщика на дату обновления; цена за метр, без доставки.'}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, code, body, content_type='application/json; charset=utf-8'):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False, allow_nan=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', ("default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'self'" if self.path.split('?')[0] == '/production-time' else "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'self'"))
        self.end_headers()
        self.wfile.write(body)

    def trusted(self):
        return self.headers.get('Host') in [f'127.0.0.1:{PORT}', f'localhost:{PORT}']

    def do_GET(self):
        if not self.trusted():
            return self.send(403, {'error': 'Недопустимый адрес'})
        path = urlparse(self.path).path
        if path == '/api/state':
            return self.send(200, state())
        if path == '/api/drawings/straight':
            with connection() as con:
                return self.send(200, attach_comparison(con, straight_drawing_catalog(con)))
        if path == '/api/drawings/verified':
            return self.send(200, verified_drawing_catalog())
        if path == '/api/production-time':
            snapshot = ROOT / 'data/production_time/2025-12_2026-11/catalog.json'
            if not snapshot.exists():
                return self.send(404, {'error': 'Отчёт по производству ещё не подготовлен'})
            catalog = json.loads(snapshot.read_text(encoding='utf-8'))
            catalog.pop('unmatched_work', None)
            catalog.pop('excluded', None)
            return self.send(200, catalog)
        if path == '/api/production-monthly':
            snapshot = ROOT / 'data/production_time/2025_monthly.json'
            if not snapshot.exists():
                return self.send(404, {'error': 'Месячный отчёт ещё не подготовлен'})
            return self.send(200, json.loads(snapshot.read_text(encoding='utf-8')))
        if path in ('/verified-drawings/one-c', '/verified-drawings/one-c-comparison.png'):
            name, mime = ('report.html', 'text/html; charset=utf-8') if path.endswith('/one-c') else ('comparison.png', 'image/png')
            report = ROOT / 'outputs/drawing_1c_evaluation' / name
            if not report.exists():
                return self.send(404, {'error': 'Сравнение с 1С ещё не подготовлено'})
            return self.send(200, report.read_bytes(), mime)
        if path == '/verified-drawings/composition-proof.png':
            report = ROOT / 'outputs/drawing_composition_audit/single-seat.png'
            if not report.exists():
                return self.send(404, {'error': 'Иллюстрация ещё не подготовлена'})
            return self.send(200, report.read_bytes(), 'image/png')
        if path in ('/verified-drawings/error-proof.png', '/verified-drawings/shape-proof.png', '/verified-drawings/remaining-proof.png'):
            report = ROOT / 'outputs/drawing_study' / path.rsplit('/', 1)[1]
            if not report.exists():
                return self.send(404, {'error': 'Иллюстрация ещё не подготовлена'})
            return self.send(200, report.read_bytes(), 'image/png')
        if path == '/verified-drawings/audit':
            report = ROOT / 'data/yandex_drawings/verified/audit.html'
            if not report.exists():
                return self.send(404, {'error': 'Отчёт ещё не подготовлен'})
            return self.send(200, report.read_bytes(), 'text/html; charset=utf-8')
        if path == '/api/foam':
            snapshot = ROOT / 'data/foam_two_years/catalog.json'
            if not snapshot.exists():
                return self.send(404, {'error': 'Выгрузка Драм и Фри ещё не подготовлена'})
            return self.send(200, snapshot.read_bytes())
        files = {'/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'), '/style.css': ('style.css', 'text/css'),
                 '/production-surface.js': ('production-surface.js', 'text/javascript'), '/vendor/plotly-4.1.1.min.js': ('vendor/plotly-4.1.1.min.js', 'text/javascript'), '/vendor/d3-delaunay-6.0.4.min.js': ('vendor/d3-delaunay-6.0.4.min.js', 'text/javascript'),
                 '/production-payroll': ('production-payroll.html', 'text/html'), '/production-payroll.js': ('production-payroll.js', 'text/javascript'),
                 '/production-time': ('production-time.html', 'text/html'), '/production-time.js': ('production-time.js', 'text/javascript'), '/production-time.css': ('production-time.css', 'text/css'),
                 '/charts': ('charts.html', 'text/html'), '/charts.js': ('charts.js', 'text/javascript'), '/charts.css': ('charts.css', 'text/css'),
                 '/drawings': ('drawings.html', 'text/html'), '/drawings.js': ('drawings.js', 'text/javascript'), '/drawings.css': ('drawings.css', 'text/css'),
                 '/verified-drawings': ('verified-drawings.html', 'text/html'), '/verified-drawings.js': ('verified-drawings.js', 'text/javascript'), '/verified-drawings.css': ('verified-drawings.css', 'text/css'),
                 '/calculator.js': ('calculator.js', 'text/javascript'), '/calculator.css': ('calculator.css', 'text/css'),
                 '/foam': ('foam.html', 'text/html'), '/foam.js': ('foam.js', 'text/javascript'), '/foam.css': ('foam.css', 'text/css')}
        if path in files:
            name, mime = files[path]
            return self.send(200, (HERE / 'static' / name).read_bytes(), mime + '; charset=utf-8')
        return self.send(404, {'error': 'Не найдено'})

    def do_POST(self):
        global AUTH
        origin = self.headers.get('Origin')
        if not self.trusted() or self.headers.get('X-Fabric-Token') != TOKEN or (origin and origin not in [f'http://127.0.0.1:{PORT}', f'http://localhost:{PORT}']):
            return self.send(403, {'error': 'Обновите страницу для подтверждения запроса'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 <= length <= 10000:
                raise ValueError('Слишком большой запрос')
            data = json.loads(self.rfile.read(length) or b'{}')
            if self.path == '/api/predict':
                return self.send(200, calculate(data))
            if not isinstance(data, dict):
                raise ValueError('Ожидается объект с параметрами')
            if self.path == '/api/connect':
                user, password = data.get('user', ''), data.get('password', '')
                if not user or not password or len(user) + len(password) > 1024:
                    raise ValueError('Укажите логин и пароль')
                AUTH = base64.b64encode((user + ':' + password).encode('utf-8')).decode('ascii')
                return self.send(200, {'ok': True})
            if self.path not in ['/api/sync', '/api/prices']:
                return self.send(404, {'error': 'Не найдено'})
            if not SYNC_LOCK.acquire(blocking=False):
                return self.send(409, {'error': 'Обновление уже выполняется'})
            try:
                if self.path == '/api/prices':
                    result = {'prices': refresh_prices()}
                else:
                    start, last_day = date.fromisoformat(data['start']), date.fromisoformat(data['end'])
                    if start > last_day or (last_day - start).days > 1100:
                        raise ValueError('Укажите период до трёх лет')
                    result = import_closed(read_closed(start, last_day + timedelta(days=1)))
                    result.update({'start': start.isoformat(), 'end': last_day.isoformat()})
                    if data.get('prices', True):
                        try:
                            result['prices'] = refresh_prices()
                        except ValueError as exc:
                            result['price_error'] = str(exc)
                with connection() as con:
                    con.execute('INSERT INTO runs(observed_at,payload) VALUES(?,?)', (now(), json.dumps(result, ensure_ascii=False)))
                return self.send(200, result)
            finally:
                SYNC_LOCK.release()
        except (ValueError, KeyError) as exc:
            return self.send(400, {'error': str(exc)})
        except Exception:
            return self.send(500, {'error': 'Ошибка обработки. Исходные данные и история сохранены.'})


if __name__ == '__main__':
    initialize()
    print(f'Fabric checker: http://127.0.0.1:{PORT}', flush=True)
    ThreadingHTTPServer(('127.0.0.1', PORT), Handler).serve_forever()
