"""Export posted production and linked work records. No writes to 1C."""
from datetime import date, datetime, timedelta, timezone
import argparse
import json
from pathlib import Path
from onec_readonly import query

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'data/production_time/2026-11/source'
START, END = date(2026, 11, 1), date(2026, 12, 1)
ORDER = '''ВЫБОР КОГДА P.ЗаказНаПроизводство=ЗНАЧЕНИЕ(Документ.ЗаказНаПроизводство.ПустаяСсылка)
ТОГДА P.Ссылка.ЗаказНаПроизводство ИНАЧЕ P.ЗаказНаПроизводство КОНЕЦ'''


def dt(d):
    return f'ДАТАВРЕМЯ({d.year},{d.month},{d.day})'


def condition(start, end):
    return f'''P.Ссылка.Дата >= {dt(start)} И P.Ссылка.Дата < {dt(end)}
И P.Ссылка.Проведен И НЕ P.Ссылка.ПометкаУдаления
И P.Ссылка.ВидОперации=ЗНАЧЕНИЕ(Перечисление.ВидыОперацийСборкаЗапасов.Сборка)
И P.ЕдиницаИзмерения.Наименование="шт"'''


def statement(kind, start, end):
    base = 'ИЗ Документ.СборкаЗапасов.Продукция КАК P'
    where = condition(start, end)
    identity = '''P.Ссылка.Дата КАК document_date, P.Ссылка.Номер КАК document_number,
P.НомерСтроки КАК document_line'''
    if kind == 'products':
        return f'''ВЫБРАТЬ {identity},
P.ЗаказНаПроизводство.Дата КАК row_order_date, P.ЗаказНаПроизводство.Номер КАК row_order_number,
P.Ссылка.ЗаказНаПроизводство.Дата КАК header_order_date, P.Ссылка.ЗаказНаПроизводство.Номер КАК header_order_number,
P.КлючСвязи КАК product_key, P.Номенклатура.Код КАК product_code,
P.Номенклатура.Наименование КАК product, P.Номенклатура.Родитель.Наименование КАК category,
P.Характеристика.Код КАК characteristic_code, P.Характеристика.Наименование КАК characteristic,
P.Количество КАК quantity, P.ЕдиницаИзмерения.Наименование КАК unit
{base} ГДЕ {where}'''
    if kind == 'attributes':
        return f'''ВЫБРАТЬ {identity}, A.Свойство.Заголовок КАК title, A.Значение КАК value
{base} ВНУТРЕННЕЕ СОЕДИНЕНИЕ Справочник.ХарактеристикиНоменклатуры.ДополнительныеРеквизиты КАК A
ПО A.Ссылка=P.Характеристика ГДЕ {where}
И (ВРЕГ(A.Свойство.Заголовок) ПОДОБНО "%ШИРИН%" ИЛИ ВРЕГ(A.Свойство.Заголовок) ПОДОБНО "%ГЛУБИН%"
ИЛИ ВРЕГ(A.Свойство.Заголовок) ПОДОБНО "%ВЫСОТ%" ИЛИ A.Свойство.Заголовок В ("Размер", "Конфигурация")
ИЛИ ВРЕГ(A.Свойство.Заголовок) ПОДОБНО "КЛАССИФИКАТОР%")'''
    if kind == 'work':
        return f'''ВЫБРАТЬ T.Ссылка.Код КАК record_code, T.НомерСтроки КАК line,
T.Ссылка.Заказ.Дата КАК order_date, T.Ссылка.Заказ.Номер КАК order_number,
T.Ссылка.КлючСвязи КАК product_key, T.Ссылка.Номенклатура.Код КАК product_code,
T.Ссылка.Характеристика.Код КАК characteristic_code, T.Ссылка.Количество КАК quantity,
T.Ссылка.Операция.Наименование КАК operation, T.Работа.Код КАК work_code,
T.Работа.Наименование КАК work, T.Отработанно КАК duration,
T.ДатаРабот КАК work_date, T.Завершено КАК done, T.КлючСтрокиРабот КАК work_key,
T.Ссылка.ВводДанныхЗакончен КАК entered, T.Ссылка.ДанныеОбработаны КАК processed,
T.Ссылка.ОжидаетПодтверждения КАК pending
ИЗ Справочник.ПП_Выработка.ОтработанноеВремя КАК T
ГДЕ НЕ T.Ссылка.ПометкаУдаления
И T.Ссылка.Заказ В (ВЫБРАТЬ {ORDER} {base} ГДЕ {where})
И T.Работа.Код В ("00-00010979", "00-00001803")'''
    if kind == 'production_history':
        return f'''ВЫБРАТЬ H.Ссылка.Дата КАК document_date, H.Ссылка.Номер КАК document_number,
H.НомерСтроки КАК document_line, H.ЗаказНаПроизводство.Дата КАК row_order_date,
H.ЗаказНаПроизводство.Номер КАК row_order_number,
H.Ссылка.ЗаказНаПроизводство.Дата КАК header_order_date,
H.Ссылка.ЗаказНаПроизводство.Номер КАК header_order_number,
H.КлючСвязи КАК product_key, H.Номенклатура.Код КАК product_code,
H.Характеристика.Код КАК characteristic_code, H.Количество КАК quantity
ИЗ Документ.СборкаЗапасов.Продукция КАК H
ГДЕ H.Ссылка.Проведен И НЕ H.Ссылка.ПометкаУдаления
И H.Ссылка.ВидОперации=ЗНАЧЕНИЕ(Перечисление.ВидыОперацийСборкаЗапасов.Сборка)
И ({ORDER.replace('P.', 'H.')}) В (ВЫБРАТЬ {ORDER} {base} ГДЕ {where})'''
    raise ValueError(kind)


def fetch(kind, start, end):
    sql = statement(kind, start, end)
    name = f'{kind}_{start}_{end}'
    (OUT / (name + '.1c')).write_text(sql, encoding='utf-8')
    rows = query(sql)
    if len(rows) >= 2000:
        if (end - start).days <= 1:
            raise ValueError(f'{kind}: daily page reaches 2000-row limit')
        mid = start + timedelta(days=(end-start).days//2)
        return fetch(kind, start, mid) + fetch(kind, mid, end)
    (OUT / (name + '.json')).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'{name}: {len(rows)}', flush=True)
    return rows


def main():
    global START, END, OUT
    parser = argparse.ArgumentParser()
    parser.add_argument('--start', type=date.fromisoformat, default=START)
    parser.add_argument('--end', type=date.fromisoformat, default=END)
    parser.add_argument('--directory', type=Path, default=OUT.parent)
    args = parser.parse_args()
    START, END, OUT = args.start, args.end, args.directory / 'source'
    if START >= END:
        raise ValueError('Start must precede end')
    OUT.mkdir(parents=True, exist_ok=True)
    result = dict(start=START.isoformat(), end_exclusive=END.isoformat(), fetched_at=datetime.now(timezone.utc).isoformat())
    for kind in ('products', 'attributes', 'work', 'production_history'):
        rows = fetch(kind, START, END)
        # The same order may occur in several date pages. Keep each source row once.
        unique = {}
        for row in rows:
            key = (row['record_code'], row['line']) if kind == 'work' else (
                row['document_date'], row['document_number'], row['document_line'],
                row.get('title'), json.dumps(row.get('value'), ensure_ascii=False))
            if key in unique and unique[key] != row:
                raise ValueError('Source changed during paging')
            unique[key] = row
        result[kind] = list(unique.values())
    control = query(f'''ВЫБРАТЬ КОЛИЧЕСТВО(*) КАК rows, СУММА(P.Количество) КАК quantity
ИЗ Документ.СборкаЗапасов.Продукция КАК P ГДЕ {condition(START, END)}''')[0]
    assert control['rows'] == len(result['products'])
    assert abs(control['quantity'] - sum(r['quantity'] for r in result['products'])) < 1e-8
    result['control'] = control
    dest = OUT / 'export.json'
    temporary = dest.with_suffix('.tmp')
    temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    temporary.replace(dest)
    print(json.dumps({'control': control, 'work_rows': len(result['work']), 'attributes': len(result['attributes'])}))


if __name__ == '__main__':
    main()
