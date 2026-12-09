from pathlib import Path
import textwrap
import nbformat as nbf

root = Path(__file__).resolve().parents[1]
cells = []
def md(text): cells.append(nbf.v4.new_markdown_cell(textwrap.dedent(text).strip()))
def code(text): cells.append(nbf.v4.new_code_cell(textwrap.dedent(text).strip()))

md('''
# Француз / ДеФранс: изделие, размеры и основная обивка

Отбор для калькулятора: диваны, диванные модули и кресла линейки «Француз / ДеФранс»,
уровень **Комфорт** или **Премиум**. Стандарт, полуфабрикаты, другие линейки и технические ткани исключаем.
В текущей выгрузке нужная линейка названа «ДеФранс»; сопоставление с пользовательским названием «Француз»
задаётся явно в настройке ниже. Диваны и кресла изучаем вместе как группу «диван-кресло»,
сохраняя отдельную категорию каждого изделия. Пуфы пока исключены.
Категория берётся из названия в 1С, а ширина остаётся числовым признаком.
Пороги 900/1200 мм не установлены как правило. Одинаковая конструкция и высота ещё требуют проверки;
в частности, угловой модуль нельзя считать просто расширенным креслом без подтверждения.

Основная ткань определяется совпадением семейства и цвета с характеристикой изделия.
Цен в исходных данных нет: **ранжирование по дороговизне не выполняется**. Не выбираем ткань по максимальному количеству.
Oxford, спанбонд и антислик исключаются до сопоставления.

Количество ткани взято из текущей спецификации, не из фактического списания.
Все шаги запускаются сверху вниз (`Shift+Enter`); исходные CSV и первая тетрадка сохраняются.
''')
md('''## 1. Читаем исходные таблицы
Тетрадка самостоятельная: запускать первую перед ней не нужно. Номера и коды читаем как текст.''')
code('''
from pathlib import Path
import re
import pandas as pd
from IPython.display import display

ROOT = next(p for p in [Path.cwd(), *Path.cwd().parents]
            if (p / 'outputs/orders_2026-10-01/products.csv').exists())
DATA = ROOT / 'outputs/orders_2026-10-01'
OUT = ROOT / 'data/processed/francuz_2026-10-01'
pd.set_option('display.max_columns', 25)
pd.set_option('display.max_colwidth', 110)
products = pd.read_csv(DATA / 'products.csv', encoding='utf-8-sig', dtype='string', keep_default_na=False).replace('', pd.NA)
specs = pd.read_csv(DATA / 'specifications.csv', encoding='utf-8-sig', dtype='string', keep_default_na=False).replace('', pd.NA)
for col in ['product_line', 'product_quantity', 'specification_output_quantity']:
    products[col] = pd.to_numeric(products[col], errors='raise')
for col in ['component_line', 'material_quantity', 'output_quantity_basis']:
    specs[col] = pd.to_numeric(specs[col], errors='raise')
products['source_row_id'] = products['order_date'] + '|' + products['order_number'] + '|' + products['product_line'].astype('string')
assert products['source_row_id'].is_unique
assert not specs.duplicated(['specification_code', 'component_line']).any()
print(f'Исходные данные: {len(products)} строк изделий, {len(specs)} строк состава.')
''')
md('''## 2. Задаём границы выборки
Меняйте только параметры, затем выполняйте все следующие ячейки.
`ALLOWED_CATEGORIES = ['Диван', 'Кресло']` определяет категории текущего этапа.
Пуфы распознаются как отдельная категория, но не включаются в результат.
Уровень берём из **названия изделия**, а не из примечаний характеристики про нагрузку.
''')
code(r'''
ALLOWED_CATEGORIES = ['Диван', 'Кресло']
MODEL_PATTERN = r'\b(?:француз|де\s*франс)\b'
ALLOWED_LEVELS = ['Комфорт', 'Премиум']

audit = products.copy()
name = audit['product_name'].fillna('')
audit['comfort_level'] = name.str.extract(r'\b(комфорт|премиум)\b', flags=re.I, expand=False).str.capitalize()
audit['in_family'] = name.str.contains(MODEL_PATTERN, case=False, regex=True, na=False)
audit['is_standard'] = name.str.contains(r'\bстандарт\b', case=False, na=False)
audit['is_part'] = name.str.contains(r'деталь|полуфабрикат', case=False, na=False)
category_patterns = {'Диван': r'\bдиван\b', 'Кресло': r'\bкресло\b', 'Пуф': r'\bпуф\b',
                     'Матрас': r'\bматрас\b', 'Подушка': r'\bподушка\b'}
category_matches = pd.DataFrame({category: name.str.contains(pattern, case=False, na=False)
                                 for category, pattern in category_patterns.items()})
audit['product_category'] = category_matches.idxmax(axis=1).astype('string')
audit.loc[category_matches.sum(axis=1).eq(0), 'product_category'] = 'Другое'
audit.loc[category_matches.sum(axis=1).gt(1), 'product_category'] = 'Требует уточнения'
audit.loc[audit['is_part'], 'product_category'] = 'Деталь / полуфабрикат'
audit['selection_reason'] = 'включено'
audit.loc[~audit['product_category'].isin(ALLOWED_CATEGORIES), 'selection_reason'] = 'категория вне выбранного охвата'
audit.loc[~audit['comfort_level'].isin(ALLOWED_LEVELS), 'selection_reason'] = 'нет уровня Комфорт/Премиум в названии'
audit.loc[audit['is_part'], 'selection_reason'] = 'деталь / полуфабрикат'
audit.loc[audit['is_standard'], 'selection_reason'] = 'Стандарт'
audit.loc[~audit['in_family'], 'selection_reason'] = 'другая линейка'
selected = audit.loc[audit['selection_reason'].eq('включено')].copy()
display(audit.groupby('selection_reason').size().to_frame('Строк'))
display(audit.groupby('product_category').size().to_frame('Строк до отбора'))
display(selected[['product_name', 'product_category', 'comfort_level', 'characteristic', 'product_quantity']])
''')
md('''## 3. Разбираем размеры и описание ткани
Размеры принимаем только с явными подписями и «мм». Высоту не заменяем глубиной или высотой посадки.
Пропуски остаются пропусками. Проверка обязательных размеров пока требует ширину и глубину;
достаточность этих двух размеров для модели ещё не установлена.
''')
code(r'''
text = selected['characteristic'].fillna('')
for column, label in {'width_mm': r'(?:ш|ширина)', 'depth_mm': r'(?:г|глубина)',
                      'height_mm': r'(?:в|высота)'}.items():
    raw = text.str.extract(rf'(?:^|[,;]\s*){label}\s*:?\s*(\d+(?:[.,]\d+)?)\s*мм\b', flags=re.I, expand=False)
    selected[column] = pd.to_numeric(raw.str.replace(',', '.', regex=False), errors='raise').astype('Float64')
selected['fabric_in_characteristic'] = text.str.extract(r'(?:^|[,;]\s*)Ткань\s*:?\s*([^,;]+)', flags=re.I, expand=False)
selected['fabric_color'] = text.str.extract(r'(?:^|[,;]\s*)Цвет\s*:?\s*([^,;]+)', flags=re.I, expand=False).str.strip()
display(selected[['product_name', 'comfort_level', 'width_mm', 'depth_mm', 'height_mm',
                  'fabric_in_characteristic', 'fabric_color']])
''')
md('''## 4. Сопоставляем обивочную ткань
Словарь ниже — явные проверяемые названия семейств, а не нестрогое сравнение любых похожих слов.
Для новых тканей добавляйте варианты написания после просмотра справочника.
В пробной выборке «Эликсир иск. замша, цвет 130» соответствует материалу «Ткань Иск.замш. Эликсир 130».
Одинаковый материал не означает одинаковый расход: количество читаем из спецификации конкретного изделия.
''')
code(r'''
FABRIC_FAMILIES = {
    'Эликсир': r'\bэликсир\b',
    'Грейс': r'\b(?:грейс|грэйс|grace)\b',
    'Велутто': r'\b(?:велутто|velutto)\b',
    'Тедди': r'\b(?:тедди|teddy)\b',
    'Кома': r'\b(?:кома|coma)\b',
    'Бостон': r'\b(?:бостон|boston)\b',
}
TECHNICAL_FABRICS = r'оксфорд|oxford|спанбонд|антислик'

def fabric_family(value):
    if pd.isna(value):
        return pd.NA
    found = [family for family, pattern in FABRIC_FAMILIES.items() if re.search(pattern, str(value), re.I)]
    return found[0] if len(found) == 1 else pd.NA

def same_color(color, material_name, material_characteristic):
    if pd.isna(color):
        return False
    color_text = str(color).strip().casefold()
    haystack = ' '.join(str(v) for v in [material_name, material_characteristic] if pd.notna(v)).casefold()
    return bool(re.search(r'(?<!\w)' + re.escape(color_text) + r'(?!\w)', haystack))

selected['fabric_family'] = selected['fabric_in_characteristic'].map(fabric_family).astype('string')
candidates = selected.merge(specs, on='specification_code', how='left', suffixes=('_product', '_spec'), validate='many_to_many')
candidates['is_technical'] = candidates['material_name'].str.contains(TECHNICAL_FABRICS, case=False, na=False)
candidates['is_fabric'] = candidates['material_name'].str.contains(r'\bткань\b', case=False, na=False)
candidates['material_family'] = candidates['material_name'].map(fabric_family).astype('string')
candidates['family_matches'] = candidates['fabric_family'].eq(candidates['material_family']).fillna(False)
candidates['color_matches'] = pd.Series([
    same_color(row.fabric_color, row.material_name, row.material_characteristic)
    for row in candidates.itertuples()
], index=candidates.index, dtype=bool)
candidates['is_primary_match'] = candidates['is_fabric'] & ~candidates['is_technical'] & candidates['family_matches'] & candidates['color_matches']
display(candidates.loc[candidates['is_fabric'], ['product_name', 'material_name', 'material_quantity',
                   'material_unit', 'is_technical', 'family_matches', 'color_matches', 'is_primary_match']])
''')
md('''## 5. Отделяем однозначные совпадения от спорных
Если найдено несколько подходящих строк ткани, ни одну не выбираем произвольно: изделие попадает в проверку.
Также проверяем единицы, положительное количество, отсутствие формулы и базу количества продукции 1.
Это проверка структуры спецификации; она не подтверждает фактический расход.
''')
code('''
primary = candidates.loc[candidates['is_primary_match']].copy()
counts = primary.groupby('source_row_id').size()
selected['primary_match_count'] = selected['source_row_id'].map(counts).fillna(0).astype(int)
unique_ids = selected.loc[selected['primary_match_count'].eq(1), 'source_row_id']
one = primary.loc[primary['source_row_id'].isin(unique_ids)].copy()
one['spec_basis_checked'] = (one['output_quantity_basis'].eq(1) & one['specification_output_quantity'].eq(1)
                             & one['quantity_formula'].isna() & one['material_unit'].eq('п/м')
                             & one['material_quantity'].gt(0)).fillna(False)
one['dimensions_checked'] = (one['width_mm'].gt(0) & one['depth_mm'].gt(0)).fillna(False)
ready = one.loc[one['spec_basis_checked'] & one['dimensions_checked']].copy()
review = selected.loc[~selected['source_row_id'].isin(ready['source_row_id'])].copy()
review['review_reason'] = 'Проверить размеры, единицы, базу количества или формулу'
review.loc[review['primary_match_count'].eq(0), 'review_reason'] = 'Нет однозначного совпадения семейства и цвета ткани'
review.loc[review['primary_match_count'].gt(1), 'review_reason'] = 'Несколько строк основной ткани; проверить вручную'
assert len(ready) + len(review) == len(selected)
display(review[['product_name', 'characteristic', 'primary_match_count', 'review_reason']])
print(f'Однозначно сопоставлено: {len(ready)}. На проверку: {len(review)}.')
''')
md('''## 6. Получаем компактную таблицу
`ТканьПоСпецификации_погм` — исходная величина для базы количества продукции 1.
Не умножаем её на количество изделий в заказе. Колонка фактического расхода пока пустая.
Вид изделия сохраняется полностью: угловой и прямой модуль нельзя незаметно объединять в один тип.
''')
code('''
clean = ready[['product_name', 'product_category', 'comfort_level', 'width_mm', 'depth_mm', 'height_mm',
               'material_name', 'fabric_color', 'material_quantity']].rename(columns={
    'product_name': 'Изделие', 'product_category': 'Категория', 'comfort_level': 'УровеньКомфортности', 'width_mm': 'Ширина_мм',
    'depth_mm': 'Глубина_мм', 'height_mm': 'Высота_мм', 'material_name': 'ОбивочнаяТкань',
    'fabric_color': 'Цвет', 'material_quantity': 'ТканьПоСпецификации_погм'
}).reset_index(drop=True)
clean.insert(0, 'IDСтрокиИсточника', ready['source_row_id'].reset_index(drop=True))
clean['ФактическийРасход_погм'] = pd.Series(pd.NA, index=clean.index, dtype='Float64')
assert clean['IDСтрокиИсточника'].is_unique
assert not clean['ОбивочнаяТкань'].str.contains(TECHNICAL_FABRICS, case=False, na=False).any()
assert clean['УровеньКомфортности'].isin(ALLOWED_LEVELS).all()
assert clean['Категория'].isin(ALLOWED_CATEGORIES).all()
display(clean)
print('Уровни в результате:', clean['УровеньКомфортности'].value_counts().to_dict())
''')
md('''## 7. Сохраняем результат и объяснение отбора
Главная таблица компактная. Для каждой её строки сохраняем исходные коды и ссылки в отдельной таблице происхождения.
Причины исключения изделий и проверки тканей также сохраняются: фильтр можно проверить и изменить.
При повторном запуске перезаписываются только результаты этой тетрадки.
''')
code('''
OUT.mkdir(parents=True, exist_ok=True)
clean.to_csv(OUT / 'francuz_upholstery.csv', index=False, encoding='utf-8-sig')
audit.to_csv(OUT / 'product_selection_audit.csv', index=False, encoding='utf-8-sig')
candidates.to_csv(OUT / 'material_selection_audit.csv', index=False, encoding='utf-8-sig')
review.to_csv(OUT / 'needs_review.csv', index=False, encoding='utf-8-sig')
ready[['source_row_id', 'order_number', 'order_date', 'closed_at', 'product_line', 'product_code', 'product_category',
       'product_quantity', 'product_unit', 'characteristic', 'specification_code', 'component_line',
       'material_code', 'material_quantity', 'material_unit', 'output_quantity_basis',
       'specification_output_quantity']].to_csv(OUT / 'provenance.csv', index=False, encoding='utf-8-sig')
roundtrip = pd.read_csv(OUT / 'francuz_upholstery.csv', encoding='utf-8-sig', dtype={'IDСтрокиИсточника': 'string'})
assert len(roundtrip) == len(clean)
print('Готово:', OUT / 'francuz_upholstery.csv')
''')
md('''## Что означает результат

Это очищенная выборка для исследования обивки, пока не обучающий набор фактического расхода.
В выборке за один день может не оказаться Премиума и может остаться лишь несколько изделий.
Не ослабляем фильтр ради увеличения числа строк: для обучения потребуется более широкий период.
Высота и ширина рулона остаются неизвестными, если источник их не содержит.
Текущая спецификация может отличаться от использованной при производстве.

Если нужен именно критерий «самая дорогая ткань», нужно отдельно получить цены, вид цены, дату и единицу сравнения.
Для текущей задачи выбран проверяемый критерий: основная обивка, указанная в характеристике изделия.
''')

nb = nbf.v4.new_notebook(cells=cells, metadata={
    'kernelspec': {'display_name': 'Python (fabric)', 'language': 'python', 'name': 'fabric'},
    'language_info': {'name': 'python', 'version': '3.12.14'},
})
path = root / 'notebooks/02_clean_francuz_upholstery.ipynb'
nbf.write(nb, path)
print(path.name)
