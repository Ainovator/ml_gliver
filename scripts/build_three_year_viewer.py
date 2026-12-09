"""Build a short viewer for the three-year extraction, without model training."""
from pathlib import Path
import nbformat as nbf

ROOT = Path(__file__).resolve().parents[1]
nb = nbf.v4.new_notebook(cells=[
    nbf.v4.new_markdown_cell('''# Прямые Француз / ДеФранс: три года

**Завершение производства: 01.12.2023–30.11.2026. Комфорт и Премиум, только диваны.**

Учтены старые названия «Француз 2-местный», «ДеФранс (Француз) 3-местный» и другие явные варианты
наименований диванов. Кресла, пуфы, Стандарт и угловые исключены. Исходные названия сохранены в `Изделие`.
Список старых названий и точный запрос находятся в `data/francuz_three_years/source`.

Выгрузка: 1 181 строка материалов для 1 176 строк продукции. После очистки осталось 1 005 строк,
171 изделие исключено: в основном неполные размеры или несопоставленные ткани, а также два норматива по 1 м.
Все 246 строк годовой выборки присутствуют без изменений.

**Цель — норматив текущей спецификации на одно изделие, не фактическое списание.**
Обучение на этой выборке находится в `06_three_year_training.ipynb`. Три ячейки ниже показывают данные и проверки.
'''),
    nbf.v4.new_code_cell('''from pathlib import Path
import pandas as pd
from IPython.display import display

ROOT = next(p for p in [Path.cwd(), *Path.cwd().parents]
            if (p / 'data/francuz_three_years/francuz_clean.csv').exists())
DATA = ROOT / 'data/francuz_three_years'
df = pd.read_csv(DATA / 'francuz_clean.csv', encoding='utf-8-sig',
                 dtype={c: str for c in ['IDИзделия', 'КодТкани', 'Цвет', 'ГруппаЗаказа', 'КодСпецификации']},
                 parse_dates=['ДатаЗавершения'])
display(pd.read_csv(DATA / 'comparison.csv', encoding='utf-8-sig'))
df[['ДатаЗавершения', 'Изделие', 'КоличествоМест', 'Ширина_мм', 'Глубина_мм',
    'Высота_мм', 'ОбивочнаяТкань', 'РасходПоСпецификации_погм']].head(8)'''),
    nbf.v4.new_markdown_cell('''**Новое разнообразие.** Полный вариант — габариты, модель, тип, уровень, количество мест
и семейство ткани. Каталог `francuz_unique_cases.csv` содержит 490 вариантов и диапазоны их нормативов.

106 обозначений семейств ткани — ещё не гарантированно 106 разных семейств: среди новых значений есть
варианты латиницей/кириллицей, например `trend` / `тренд`. Перед обучением их нужно согласовать.
Высота теперь не постоянна: встречаются 800 и 850 мм. Старый код обучения предполагал только 850 мм.
'''),
    nbf.v4.new_code_cell('''dimensions = pd.read_csv(DATA / 'francuz_unique_dimensions.csv', encoding='utf-8-sig')
print('Сочетания габаритов, которых не было в годовой выборке:')
display(dimensions.loc[dimensions['НовыйДляГодовойВыборки']])
print('Состав по уровню и местам:')
display(df.groupby(['Уровень', 'КоличествоМест']).size().unstack(fill_value=0))'''),
    nbf.v4.new_markdown_cell('''**Перед следующим обучением проверить подозрительные значения.**
Два норматива по 1 м исключены по правилу: ширина от 1000 мм и расход до 2 м включительно.
Правило применяется к единственной строке обивки в п/м на одно изделие, не к отдельным частям многоцветной обивки.
Пять изделий без подходящей обивочной ткани уже исключены на предыдущем этапе.
Список этих семи изделий — `source/excluded_missing_or_low_fabric.csv`. Исходные данные сохранены.
Глубина 2000 мм для заказа 000000017904 подтверждена пользователем как корректная; изделие сохранено.
У 19 полных вариантов есть разные нормы при одинаковых записанных признаках;
наблюдения сохранены в `source/conflicting_norms.csv`.

В `source/needs_review.csv` находится 171 изделие, которое не прошло правила очистки.
Неполные размеры не угадывались; «Эконом» не приравнивался автоматически к конкретной коллекции ткани.
'''),
    nbf.v4.new_code_cell('''review = pd.read_csv(DATA / 'source/accepted_needs_check.csv', encoding='utf-8-sig',
                     dtype={'order_number': str, 'КодСпецификации': str})
display(review[['order_number', 'Изделие', 'Ширина_мм', 'Глубина_мм', 'ОбивочнаяТкань',
                'РасходПоСпецификации_погм', 'КодСпецификации', 'ПричинаПроверки']])
print('Покрытие по году завершения (2023 — декабрь, 2026 — январь–ноябрь):')
display(df.groupby(df['ДатаЗавершения'].dt.year).size().rename('Изделий'))'''),
], metadata={'kernelspec': {'display_name': 'Python (fabric)', 'language': 'python', 'name': 'fabric'},
             'language_info': {'name': 'python', 'version': '3.12.14'}})
nbf.validate(nb)
nbf.write(nb, ROOT / 'notebooks/05_three_year_dataset.ipynb')
print('Saved three-year dataset viewer: 3 code cells')
