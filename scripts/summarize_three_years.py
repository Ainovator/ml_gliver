"""Create comparable diversity catalogs and review flags; do not train models."""
from pathlib import Path
import json
import hashlib
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'data/francuz_three_years'
DIMS = ['Ширина_мм', 'Глубина_мм', 'Высота_мм']
CONSTRUCTION = ['Модель', 'Тип', 'Уровень', 'КоличествоМест'] + DIMS
CASE = CONSTRUCTION + ['СемействоТкани']
TARGET = 'РасходПоСпецификации_погм'
DTYPES = {c: str for c in ['IDИзделия', 'КодТкани', 'Цвет', 'ГруппаЗаказа', 'КодСпецификации']}


def diversity(df):
    return {'Строк изделий': len(df), 'Сочетаний габаритов': len(df[DIMS].drop_duplicates()),
            'Вариантов конструкции': len(df[CONSTRUCTION].drop_duplicates()),
            'Полных вариантов': len(df[CASE].drop_duplicates()),
            'Обозначений семейств ткани': df['СемействоТкани'].nunique()}


def main():
    year = pd.read_csv(ROOT / 'data/francuz_year/francuz_clean.csv', encoding='utf-8-sig', dtype=DTYPES)
    df = pd.read_csv(OUT / 'francuz_clean.csv', encoding='utf-8-sig', dtype=DTYPES)
    source = json.loads((OUT / 'source/response.json').read_text(encoding='utf-8'))
    raw = pd.DataFrame(source['rows'], columns=source['columns'])
    raw['IDИзделия'] = raw.order_date + '|' + raw.order_number + '|' + raw.product_line.astype(str)
    old = year.set_index('IDИзделия').sort_index()
    shared = df.loc[df['IDИзделия'].isin(year['IDИзделия'])].set_index('IDИзделия').sort_index()
    pd.testing.assert_frame_equal(old, shared, check_dtype=False)
    assert pd.to_datetime(df['ДатаЗавершения']).between('2023-12-01', '2026-12-01', inclusive='left').all()
    comparison = pd.DataFrame({'За год': diversity(year), 'За три года': diversity(df)})
    comparison['Добавилось'] = comparison['За три года'] - comparison['За год']
    comparison.to_csv(OUT / 'comparison.csv', index_label='Показатель', encoding='utf-8-sig')
    cases = df.groupby(CASE, sort=True).agg(
        Наблюдений=(TARGET, 'size'), РазныхНормативов=(TARGET, 'nunique'),
        НормаМин_погм=(TARGET, 'min'), НормаМакс_погм=(TARGET, 'max'),
        НормаМедиана_погм=(TARGET, 'median')).reset_index()
    cases.insert(0, 'ГруппаВарианта', range(len(cases)))
    cases.to_csv(OUT / 'francuz_unique_cases.csv', index=False, encoding='utf-8-sig')
    dims = df.groupby(DIMS).agg(Наблюдений=(TARGET, 'size')).reset_index()
    previous_dims = set(year[DIMS].itertuples(index=False, name=None))
    dims['НовыйДляГодовойВыборки'] = [r not in previous_dims for r in dims[DIMS].itertuples(index=False, name=None)]
    dims.to_csv(OUT / 'francuz_unique_dimensions.csv', index=False, encoding='utf-8-sig')
    families = df.groupby('СемействоТкани').agg(Наблюдений=(TARGET, 'size')).reset_index()
    families['НовоеОбозначение'] = ~families['СемействоТкани'].isin(year['СемействоТкани'])
    families.to_csv(OUT / 'fabric_families.csv', index=False, encoding='utf-8-sig')

    # Review flags are separate: no automatic change/removal of unusual norms.
    flagged = df.copy()
    flagged['ПричинаПроверки'] = ''
    flagged.loc[flagged[TARGET].le(2), 'ПричинаПроверки'] += 'Норматив не более 2 пог. м; '
    config_path = OUT / 'source/cleaning_config.json'
    config = json.loads(config_path.read_text(encoding='utf-8')) if config_path.exists() else {}
    confirmed = pd.Series(False, index=flagged.index)
    for record in config.get('confirmed_dimension_records', []):
        confirmed |= (flagged['IDИзделия'].eq(record['source_id']) &
                      flagged['Ширина_мм'].eq(record['width_mm']) &
                      flagged['Глубина_мм'].eq(record['depth_mm']) &
                      flagged['Высота_мм'].eq(record['height_mm']))
    flagged.loc[flagged['Глубина_мм'].gt(1500) & ~confirmed, 'ПричинаПроверки'] += 'Глубина более 1500 мм; '
    flagged = flagged.loc[flagged['ПричинаПроверки'].ne('')]
    lookup = raw.loc[raw['IDИзделия'].isin(df['IDИзделия'])]
    assert lookup['IDИзделия'].is_unique
    flagged = flagged.merge(lookup[['IDИзделия', 'order_number', 'order_date', 'product_line',
                                     'characteristic', 'width_raw', 'depth_raw', 'height_raw']],
                            on='IDИзделия', validate='one_to_one')
    flagged.to_csv(OUT / 'source/accepted_needs_check.csv', index=False, encoding='utf-8-sig')
    mismatch = cases.loc[cases['РазныхНормативов'].gt(1), CASE]
    conflicts = df.merge(mismatch, on=CASE, validate='many_to_one')
    conflicts.to_csv(OUT / 'source/conflicting_norms.csv', index=False, encoding='utf-8-sig')
    periods = pd.to_datetime(df['ДатаЗавершения']).dt.strftime('%Y-%m')
    monthly = periods.value_counts().sort_index().rename_axis('Месяц').reset_index(name='Изделий')
    monthly.to_csv(OUT / 'monthly_counts.csv', index=False, encoding='utf-8-sig')
    summary = json.loads((OUT / 'source/summary.json').read_text(encoding='utf-8'))
    summary.update({'diversity': diversity(df), 'previous_year_diversity': diversity(year),
                    'previous_year_rows_unchanged': len(shared),
                    'added_clean_rows': len(df) - len(year),
                    'conflicting_full_configurations': len(mismatch),
                    'accepted_rows_flagged_for_check': len(flagged),
                    'user_confirmed_dimension_rows': int(confirmed.sum()),
                    'actual_clean_first_closed_at': df['ДатаЗавершения'].min(),
                    'actual_clean_last_closed_at': df['ДатаЗавершения'].max(),
                    'fabric_family_labels_not_fully_deduplicated': True,
                    'clean_sha256': hashlib.sha256((OUT / 'francuz_clean.csv').read_bytes()).hexdigest()})
    (OUT / 'source/summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    # CSVs must round-trip with the catalog counts intact.
    assert len(pd.read_csv(OUT / 'francuz_unique_cases.csv', encoding='utf-8-sig')) == len(cases)
    assert len(pd.read_csv(OUT / 'francuz_unique_dimensions.csv', encoding='utf-8-sig')) == len(dims)
    assert cases['Наблюдений'].sum() == dims['Наблюдений'].sum() == len(df)
    print(comparison.to_string())
    print('Conflicting configurations:', len(mismatch), '; review flags:', len(flagged))
    print('Months covered:', len(monthly))


if __name__ == '__main__':
    main()
