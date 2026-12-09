"""Build the compact dataset viewer. Cleaning is performed by prepare_francuz_year.py."""
from pathlib import Path
import nbformat as nbf

root = Path(__file__).resolve().parents[1]
nb = nbf.v4.new_notebook(cells=[
    nbf.v4.new_markdown_cell('''# Прямые диваны Француз / ДеФранс

**Период завершения: 01.12.2025–30.11.2026. Только диваны, Комфорт и Премиум.**

Исходная выгрузка: `data/francuz_year/francuz_raw.csv`. Очищенная: `francuz_clean.csv` в той же папке.
В результате 246 строк изделий с размерами и одной сопоставленной обивочной тканью.
Угловые, П-образные, кресла, пуфы, Стандарт и технические ткани исключены.

**РасходПоСпецификации_погм — норматив из текущей спецификации, не фактическое списание.**
Размеры приведены к мм. Одна строка — строка изготовленного изделия из производственного документа;
количество ткани относится к базе спецификации 1 изделие. ID и коды нужны для проверки и группировки, не как признаки модели.

Три ячейки ниже: загрузить, посмотреть, проверить состав. Запуск — **Shift+Enter**.
'''),
    nbf.v4.new_code_cell('''from pathlib import Path
import pandas as pd

ROOT = next(p for p in [Path.cwd(), *Path.cwd().parents]
            if (p / 'data/francuz_year/francuz_clean.csv').exists())
DATA = ROOT / 'data/francuz_year'
df = pd.read_csv(DATA / 'francuz_clean.csv', encoding='utf-8-sig',
                 dtype={c: 'string' for c in ['IDИзделия', 'КодТкани', 'Цвет', 'ГруппаЗаказа', 'КодСпецификации']},
                 parse_dates=['ДатаЗавершения'])
print(f'{len(df)} строк, {df.shape[1]} столбцов')'''),
    nbf.v4.new_code_cell('''df[['ДатаЗавершения', 'Модель', 'Уровень', 'КоличествоМест', 'Ширина_мм', 'Глубина_мм',
    'Высота_мм', 'ОбивочнаяТкань', 'Цвет', 'РасходПоСпецификации_погм']].head(15)'''),
    nbf.v4.new_code_cell('''df.groupby('Уровень').agg(
    Изделий=('IDИзделия', 'size'),
    ШиринаМин_мм=('Ширина_мм', 'min'),
    ШиринаМакс_мм=('Ширина_мм', 'max'),
    С=('ДатаЗавершения', 'min'),
    По=('ДатаЗавершения', 'max'),
)'''),
    nbf.v4.new_markdown_cell('''Первый эксперимент находится в `03_first_training.ipynb`: обучение на ранних датах
и тест на октябре–ноябре 2026 года (214 и 32 строки соответственно).
Цель эксперимента — прогноз норматива по спецификации. Для фактического расхода ещё нужны списания.

Причины исключения 20 изделий и точный запрос 1С сохранены в `data/francuz_year/source`.
Правила очистки находятся в `scripts/prepare_francuz_year.py`; тетрадка только показывает готовый CSV.
'''),
], metadata={'kernelspec': {'display_name': 'Python (fabric)', 'language': 'python', 'name': 'fabric'},
             'language_info': {'name':'python', 'version':'3.12.14'}})
nbf.write(nb, root / 'notebooks/02_clean_francuz_upholstery.ipynb')
print('Saved compact notebook: 3 code cells')
