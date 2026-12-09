from pathlib import Path
import textwrap
import nbformat as nbf

root = Path(__file__).resolve().parents[1]
cells = []
def md(text): cells.append(nbf.v4.new_markdown_cell(textwrap.dedent(text).strip()))
def code(text): cells.append(nbf.v4.new_code_cell(textwrap.dedent(text).strip()))

md('''
# Изделия и расход ткани: знакомство с данными

Цель проекта — калькулятор ожидаемого расхода ткани по модели изделия, размерам и параметрам ткани.
Сейчас изучаем пробную выгрузку: заказы на производство, перешедшие в «Завершен» **1 октября 2026 года**.
Составы спецификаций извлечены 1 декабря 2026 года и отражают карточки на момент выгрузки.

**Фактического расхода ткани здесь пока нет.** Количество в спецификации — отдельная величина.
Одна строка `products` — строка изделия в производственном заказе, иногда с количеством больше одного.
Это пока не индивидуальное наблюдение о расходе на одну изготовленную единицу.

Запускайте ячейки сверху вниз: **Shift+Enter**. Текстовые ячейки объясняют шаг, код выполняет его,
а результат появляется ниже. Чтобы убедиться, что расчёты воспроизводимы, используйте
**Kernel → Restart Kernel and Run All Cells**. Исходные CSV эта тетрадка не изменяет.
''')
md('''## 1. Загружаем инструменты
`pandas` работает с таблицами (`DataFrame`), `matplotlib` строит графики, `Path` помогает находить файлы.''')
code('''
from pathlib import Path
import re
import pandas as pd
import matplotlib.pyplot as plt
from IPython.display import display

pd.set_option('display.max_columns', 25)
pd.set_option('display.max_colwidth', 110)
roots = [Path.cwd(), *Path.cwd().parents]
ROOT = next(p for p in roots if (p / 'outputs/orders_2026-10-01/products.csv').exists())
DATA = ROOT / 'outputs/orders_2026-10-01'
print('pandas:', pd.__version__)
print('Данные:', DATA)
''')
md('''## 2. Читаем CSV
Сначала читаем все поля как текст: это сохраняет начальные нули в номерах и кодах.
Затем явно преобразуем количества, даты и логические признаки. Пустое поле оставляем пропуском, а не нулём.''')
code('''
products = pd.read_csv(DATA / 'products.csv', encoding='utf-8-sig', dtype='string', keep_default_na=False)
specs = pd.read_csv(DATA / 'specifications.csv', encoding='utf-8-sig', dtype='string', keep_default_na=False)
products = products.replace('', pd.NA)
specs = specs.replace('', pd.NA)
for col in ['product_line', 'product_link_key', 'product_quantity', 'specification_output_quantity']:
    products[col] = pd.to_numeric(products[col], errors='raise')
for col in ['component_line', 'material_quantity', 'output_quantity_basis']:
    specs[col] = pd.to_numeric(specs[col], errors='raise')
for col in ['order_date', 'closed_at']:
    products[col] = pd.to_datetime(products[col], errors='raise')
for col in ['specification_inactive', 'specification_is_template']:
    assert products[col].dropna().isin(['true', 'false']).all()
    products[col] = products[col].map({'true': True, 'false': False}).astype('boolean')
display(products.head())
display(specs.head())
''')
md('''## 3. Проверяем, что получили
`shape` показывает число строк и столбцов, `dtypes` — типы данных, `isna()` — пропуски.
95 строк изделий не означают 95 разных моделей или 95 изготовленных единиц.''')
code('''
summary = pd.Series({
    'Заказов': products[['order_number', 'order_date']].drop_duplicates().shape[0],
    'Строк изделий': len(products),
    'Кодов изделий': products['product_code'].nunique(),
    'Спецификаций': products['specification_code'].nunique(),
    'Строк состава': len(specs),
})
display(summary.to_frame('Количество'))
display(products.dtypes.to_frame('Тип'))
display(products.isna().sum().sort_values(ascending=False).to_frame('Пропуски'))
''')
code('''
product_key = ['order_number', 'order_date', 'product_line']
spec_key = ['specification_code', 'component_line']
assert not products.duplicated(product_key).any(), 'Повторяются ключи изделий'
assert not specs.duplicated(spec_key).any(), 'Повторяются строки состава'
assert products['specification_code'].notna().all(), 'Есть изделия без спецификации'
assert products['specification_code'].isin(specs['specification_code']).all(), 'Есть спецификации без состава'
assert products['closed_at'].between('2026-10-01', '2026-10-02', inclusive='left').all()
assert products['current_status'].eq('Завершен').all()
display(products.groupby('product_unit', dropna=False)['product_quantity'].agg(['count', 'sum']))
print('Проверки ключей, связей и даты пройдены.')
''')
md('''## 4. Смотрим характеристики изделия
Не выбираем ширину и глубину из названия на глаз. Сначала смотрим реальные форматы.
Записи без характеристик тоже сохраняем: это могут быть полуфабрикаты или иные производственные позиции.''')
code('''
display(products[['product_name', 'characteristic']].drop_duplicates().reset_index(drop=True))
''')
md('''## 5. Выделяем явно подписанные размеры
В `width_mm`, `depth_mm`, `height_mm` попадут только значения с явными подписями и единицами «мм».
«Посадка» — отдельный параметр, не общая высота. «Ширина 1600» без единицы и «Размер: 2077/423/50»
оставляем в исходном тексте для проверки с технологом. Не назначаем порядок осей и единицы самостоятельно.
Ткань из характеристики — текстовое описание, которое ещё предстоит связать со справочником материалов.
''')
code(r'''
features = products.copy()
text = features['characteristic'].fillna('')
number = r'(\d+(?:[.,]\d+)?)'
for name, label in {'width_mm': r'(?:ш|ширина)', 'depth_mm': r'(?:г|глубина)',
                    'height_mm': r'(?:в|высота)', 'seat_height_mm': r'посадка'}.items():
    pattern = rf'(?:^|[,;]\s*){label}\s*:?\s*{number}\s*мм\b'
    raw = text.str.extract(pattern, flags=re.IGNORECASE, expand=False)
    features[name] = pd.to_numeric(raw.str.replace(',', '.', regex=False), errors='raise').astype('Float64')
features['fabric_name_from_characteristic'] = text.str.extract(
    r'(?:^|[,;]\s*)Ткань\s*:?\s*([^,;]+)', flags=re.IGNORECASE, expand=False)
features['fabric_color_from_characteristic'] = text.str.extract(
    r'(?:^|[,;]\s*)Цвет\s*:?\s*([^,;]+)', flags=re.IGNORECASE, expand=False)
features['size_text_unresolved'] = text.str.extract(
    r'(?:^|[,;]\s*)Размер\s*:?\s*([^,;]+)', flags=re.IGNORECASE, expand=False)
features['has_explicit_width_depth_mm'] = features[['width_mm', 'depth_mm']].notna().all(axis=1)
features['dimensions_need_review'] = ~features['has_explicit_width_depth_mm'] | features['size_text_unresolved'].notna()
display(features[['product_name', 'characteristic', 'width_mm', 'depth_mm', 'height_mm',
                  'seat_height_mm', 'size_text_unresolved', 'dimensions_need_review']].drop_duplicates())
''')
md('''## 6. Оцениваем полноту размеров
График считает строки продукции, не количество произведённых единиц. Даже когда ширина и глубина найдены,
для калькулятора могут понадобиться высота, форма и детали конструкции.''')
code('''
coverage = features[['width_mm', 'depth_mm', 'height_mm', 'seat_height_mm']].notna().sum()
ax = coverage.rename(index={'width_mm': 'Ширина', 'depth_mm': 'Глубина',
                            'height_mm': 'Высота', 'seat_height_mm': 'Посадка'}).plot.barh(figsize=(8, 3), color='#426D9B')
ax.set_xlabel('Строк изделий с явно указанным размером в мм')
ax.set_title(f'Заполненность размеров: {len(features)} строк продукции')
plt.tight_layout()
plt.show()
display(features.loc[features['dimensions_need_review'], ['product_name', 'characteristic']].drop_duplicates())
''')
md('''## 7. Изучаем состав спецификаций
В составе есть разные материалы: ткань, пена, фурнитура и другие позиции. Единица «м» сама по себе
не доказывает, что строка относится к обивочной ткани. Сначала рассматриваем перечень материалов и единиц.
`material_quantity` и `output_quantity_basis` сохранены без пересчёта на изделие.
''')
code('''
display(specs[['material_code', 'material_name', 'material_unit']].drop_duplicates().sort_values('material_name'))
display(specs.groupby('material_unit', dropna=False).size().to_frame('Строк состава'))
display(specs[['material_name', 'material_quantity', 'material_unit', 'output_quantity_basis', 'quantity_formula']].head(15))
''')
md('''## 8. Соединяем изделие с составом
Ключ — `specification_code`. Одна спецификация используется в нескольких строках изделий и содержит несколько материалов.
Поэтому объединение увеличивает число строк. Количество изделия повторяется на каждой строке состава;
после объединения его нельзя просто суммировать. Для проверки одного изделия используем весь ключ строки.
''')
code('''
detail = features.merge(specs, on='specification_code', how='left',
                        suffixes=('_product', '_spec'), validate='many_to_many', indicator=True)
assert detail['_merge'].eq('both').all()
component_counts = specs.groupby('specification_code').size()
expected_rows = int(features['specification_code'].map(component_counts).sum())
assert len(detail) == expected_rows
print(f'До соединения: {len(features)} строк изделий. После: {len(detail)} строк изделия × материал.')
first = features.iloc[0]
mask = (detail['order_number'].eq(first['order_number']) &
        detail['order_date'].eq(first['order_date']) & detail['product_line'].eq(first['product_line']))
display(detail.loc[mask, ['product_name', 'characteristic', 'product_quantity', 'material_name',
                         'material_quantity', 'material_unit', 'output_quantity_basis']])
''')
md('''## 9. Сохраняем рабочую таблицу признаков
Сохраняем отдельный файл для дальнейшего исследования. Фактический расход и ширину рулона оставляем пустыми:
их ещё нужно получить. Пропуски не заполняем количеством из спецификации.
Строка остаётся строкой производственного документа, а не подтверждённым расходом на одну единицу.
''')
code('''
features['fabric_roll_width_mm'] = pd.Series(pd.NA, index=features.index, dtype='Float64')
features['actual_fabric_consumption_m'] = pd.Series(pd.NA, index=features.index, dtype='Float64')
prepared_dir = ROOT / 'data' / 'processed'
prepared_dir.mkdir(parents=True, exist_ok=True)
prepared_path = prepared_dir / 'product_features_2026-10-01.csv'
features.to_csv(prepared_path, index=False, encoding='utf-8-sig')
print('Сохранено:', prepared_path)
print('Строк с фактическим расходом:', features['actual_fabric_consumption_m'].notna().sum())
''')
md('''## 10. Что выяснить до обучения

1. Где фиксируется фактическое списание ткани и к чему оно привязано: изделию, заказу, партии или раскладке?
2. Что означают оси и единицы в записях «Размер: ...» и размерах без единиц?
3. Как отделить готовую мебель от полуфабрикатов и сопоставить ткани справочнику?
4. Где взять ширину рулона и ограничения раскроя, известные до расчёта?
5. Есть ли историческая версия спецификации и какие параметры менялись после производства?

**Попробуйте сами:** замените `head()` на `head(10)`; найдите изделия без характеристик;
выберите другой ключ строки изделия в шаге 8. После изменений перезапустите ядро и выполните все ячейки.

Документация: [Jupyter](https://jupyter.org/install),
[pandas.read_csv](https://pandas.pydata.org/docs/reference/api/pandas.read_csv.html),
[pandas.merge](https://pandas.pydata.org/docs/reference/api/pandas.merge.html).
''')

notebook = nbf.v4.new_notebook(cells=cells, metadata={
    'kernelspec': {'display_name': 'Python (fabric)', 'language': 'python', 'name': 'fabric'},
    'language_info': {'name': 'python', 'version': '3.12.14'},
})
target = root / 'notebooks/01_explore_products.ipynb'
target.parent.mkdir(exist_ok=True)
nbf.write(notebook, target)
print(target)
