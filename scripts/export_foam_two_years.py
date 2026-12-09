"""Read-only export of Dram/Free products, classifiers and upholstery norms."""
import base64
from datetime import date, timedelta, datetime, timezone
import getpass
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'monitor'))
import server

OUT = ROOT / 'data/foam_two_years/source'
START, END = date(2024, 12, 1), date(2026, 12, 1)
EXTRA = {
    'class1': 'Классификатор - Уровень 1', 'class2': 'Классификатор - Уровень 2',
    'top_layer': 'Верхний слой', 'cover': 'Чехол', 'piping': 'Кант', 'corner': 'Расположение угла',
    'back_thickness': 'Толщина спинки', 'seat_width': 'Ширина посадочного места',
    'back_thickness_width': 'Толщина спинки по ширине', 'back_thickness_depth': 'Толщина спинки по глубине',
    'back_height_depth': 'Высота спинки по глубине', 'full_back_height': 'Высота цельной спинки (от пола)',
    'short_back_length': 'Длина короткой спинки (от внешнего угла)',
    'short_back_height': 'Высота короткой спинки (от пола)', 'short_back_thickness': 'Толщина короткой спинки',
    'armrest_left_thickness': 'Толщина подлокотника левого', 'armrest_right_thickness': 'Толщина подлокотника правого',
    'armrest_left_height': 'Высота подлокотника левого', 'armrest_right_height': 'Высота подлокотника правого',
    'size_text': 'Размер',
}


def dt(value):
    return f'ДАТАВРЕМЯ({value.year},{value.month},{value.day})'


def queries():
    source = (ROOT / 'data/francuz_three_years/source/export_query.1c').read_text(encoding='utf-8')
    source = source.replace('ДАТАВРЕМЯ(2023,12,1)', dt(START))
    source = source[:source.index('\nГДЕ НЕ З.')]
    select, body = source.split('ИЗ Документ.', 1)
    body = 'ИЗ Документ.' + body
    joins = ''
    for i, (name, title) in enumerate(EXTRA.items(), 20):
        select = select.rstrip() + f',\nД{i}.Значение КАК {name}\n'
        joins += f' ЛЕВОЕ СОЕДИНЕНИЕ Справочник.ХарактеристикиНоменклатуры.ДополнительныеРеквизиты КАК Д{i} ПО Д{i}.Ссылка=П.Характеристика И Д{i}.Свойство.Заголовок="{title}"'
    body += joins
    where = '''ГДЕ НЕ З.ПометкаУдаления И З.Проведен
И З.СостояниеЗаказа = ЗНАЧЕНИЕ(Справочник.СостоянияЗаказовНаПроизводство.Завершен)
И З.ВариантЗавершения <> ЗНАЧЕНИЕ(Перечисление.ВариантыЗавершенияЗаказа.Отменен)
И (Д6.Значение В ("Драм", "Фри")
ИЛИ ВРЕГ(П.Номенклатура.Наименование) ПОДОБНО "%ДРАМ%"
ИЛИ ВРЕГ(П.Номенклатура.Наименование) ПОДОБНО "%ФРИ%"
ИЛИ ВРЕГ(П.Номенклатура.Родитель.Наименование) ПОДОБНО "%ДРАМ%"
ИЛИ ВРЕГ(П.Номенклатура.Родитель.Наименование) ПОДОБНО "%ФРИ%")'''
    return select + body + '\n' + where


def fetch(query, start, end):
    paged = query + f'\nИ Закрытия.closed_at >= {dt(start)} И Закрытия.closed_at < {dt(end)}'
    paged += '\nУПОРЯДОЧИТЬ ПО Закрытия.closed_at, З.Номер, П.НомерСтроки, С.НомерСтроки'
    name = f'{start}_{end}'
    (OUT / (name + '.1c')).write_text(paged, encoding='utf-8')
    rows = server.rpc(paged, limit=2000)
    print(f'{name}: {len(rows)} rows', flush=True)
    if len(rows) >= 2000:
        if (end - start).days <= 1:
            raise RuntimeError('One day exceeds query limit; export aborted')
        middle = start + timedelta(days=(end - start).days // 2)
        return fetch(query, start, middle) + fetch(query, middle, end)
    (OUT / (name + '.json')).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf-8')
    return rows


if __name__ == '__main__':
    OUT.mkdir(parents=True, exist_ok=True)
    password = getpass.getpass('1C password (memory only): ')
    server.AUTH = base64.b64encode(('Exchange2023:' + password).encode()).decode()
    password = None
    query = queries()
    rows = fetch(query, START, END)
    (OUT / 'export.json').write_text(json.dumps({'start': START.isoformat(), 'end_exclusive': END.isoformat(),
        'fetched_at': datetime.now(timezone.utc).isoformat(), 'rows': rows}, ensure_ascii=False, indent=2), encoding='utf-8')
    print('Saved complete export:', len(rows), flush=True)
