"""Build a three-code-cell notebook for the first training experiment."""
from pathlib import Path
import nbformat as nbf

ROOT = Path(__file__).resolve().parents[1]
nb = nbf.v4.new_notebook(cells=[
    nbf.v4.new_markdown_cell('''# Первое обучение: расход обивки на прямой ДеФранс

**Цель — погонные метры из текущей спецификации на одно изделие.** Это пока не фактический расход.

Название разбито на `Модель`, `Уровень` и `КоличествоМест`. Размеры и число мест — числа;
уровень и семейство ткани автоматически превращаются в отдельные столбцы 0/1 (OneHotEncoder).
Полное название, цвет, коды и номера заказов в модель не поступают.
Модель изделия, тип и высота постоянны: здесь только прямой ДеФранс высотой 850 мм.

Три ячейки: посмотреть данные → обучить и выбрать модель → проверить на отложенных изделиях.
В VS Code выберите ядро **Python (fabric)** / `.venv` и запускайте сверху вниз: **Shift+Enter**.
'''),
    nbf.v4.new_code_cell('''from pathlib import Path
import sys
import pandas as pd
from IPython.display import display

ROOT = next(p for p in [Path.cwd(), *Path.cwd().parents]
            if (p / 'data/francuz_year/francuz_clean.csv').exists())
if str(ROOT / 'scripts') not in sys.path:
    sys.path.insert(0, str(ROOT / 'scripts'))
from train_first_model import run_experiment, TARGET

df = pd.read_csv(ROOT / 'data/francuz_year/francuz_clean.csv', encoding='utf-8-sig',
                 dtype={c: str for c in ['IDИзделия', 'КодТкани', 'Цвет', 'ГруппаЗаказа', 'КодСпецификации']})
print(f'Изделий: {len(df)}; количество мест: {df["КоличествоМест"].value_counts().sort_index().to_dict()}')
df[['Модель', 'Уровень', 'КоличествоМест', 'Ширина_мм', 'Глубина_мм',
    'СемействоТкани', TARGET]].head(8)'''),
    nbf.v4.new_markdown_cell('''**Выбор модели без подсматривания в тест.** Первые 180 строк (декабрь–июнь) служат для
обучения кандидатов, следующие 34 (июль–сентябрь) — для выбора по MAE.
MAE — средняя абсолютная ошибка в метрах; чем меньше, тем лучше.

Сравним медиану (одно и то же число для всех), линейную модель Ridge и случайный лес RandomForest.
Обе модели проверяем с количеством мест и без него. Параметры фиксированы заранее.
Кодирование и масштабирование обучаются только на обучающей части.
Победителя затем обучаем на всех 214 ранних строках. Код эксперимента — `scripts/train_first_model.py`.
'''),
    nbf.v4.new_code_cell('''experiment = run_experiment()
print('Выбор на июле–сентябре:')
display(experiment['validation'].round(3))
print('Выбрана:', experiment['report']['selected_model'])
print('Используемые признаки:', ', '.join(experiment['report']['features_used_by_selected_model']))'''),
    nbf.v4.new_markdown_cell('''**Финальная проверка: 32 изделия за октябрь–ноябрь.** Они не участвуют ни в обучении,
ни в выборе модели. Заказы, спецификации и заполненные коды проектов/изделий калькулятора не пересекаются
между частями; это проверяет скрипт. Одинаковые комбинации размеров, уровня и ткани могут встречаться
в разные даты — их число выводится ниже. Тестовые результаты не используются для перенастройки модели.

В таблице ошибок «норма» — значение спецификации, «прогноз» — ответ модели. RMSE сильнее реагирует на крупные ошибки.
'''),
    nbf.v4.new_code_cell('''display(experiment['test'].round(3))
predictions = experiment['predictions']
print('Повторяющихся конфигураций в тесте:', experiment['report']['test_configurations_seen_in_training'])
print('Строк с новым семейством ткани:', experiment['report']['test_rows_with_unseen_fabric_family'])
print(f'Самая большая ошибка: {predictions["АбсолютнаяОшибка_погм"].max():.2f} м')
print('Пять наибольших ошибок:')
display(predictions.nlargest(5, 'АбсолютнаяОшибка_погм')[
    ['КоличествоМест', 'Уровень', 'Ширина_мм', 'Глубина_мм', TARGET, 'Прогноз_погм', 'АбсолютнаяОшибка_погм']
].rename(columns={TARGET: 'Норма_погм'}).round(3))
print('Модель, прогнозы, разделение и метрики сохранены в outputs/first_training')'''),
    nbf.v4.new_markdown_cell('''Число мест сохранено в CSV, даже если на этой небольшой проверке вариант без него лучше.
Разница в несколько миллиметров MAE сама по себе не доказывает полезность или бесполезность признака.
Четырёхместных диванов всего 10, поэтому отдельную точность для них пока нельзя оценить надёжно.

Это первый эксперимент с нормативом, а не готовый производственный калькулятор.
Не проверены другие модели мебели, высоты, ширина рулона и раскладка кроя.
Также источник не гарантирует историческую версию спецификации на дату завершения.

Методика: [разделение данных и Pipeline](https://scikit-learn.org/stable/common_pitfalls.html),
[кодирование категорий](https://scikit-learn.org/stable/modules/generated/sklearn.preprocessing.OneHotEncoder.html).
'''),
], metadata={'kernelspec': {'display_name': 'Python (fabric)', 'language': 'python', 'name': 'fabric'},
             'language_info': {'name': 'python', 'version': '3.12.14'}})
nbf.validate(nb)
nbf.write(nb, ROOT / 'notebooks/03_first_training.ipynb')
print('Saved training notebook: 3 code cells')
