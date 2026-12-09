"""Three-cell notebook for the saved three-year training experiment."""
from pathlib import Path
import nbformat as nbf

ROOT = Path(__file__).resolve().parents[1]
nb = nbf.v4.new_notebook(cells=[
    nbf.v4.new_markdown_cell('''# Обучение на трёхлетней выборке

**1 005 строк прямых диванов Француз / ДеФранс, завершённых 01.12.2023–30.11.2026.**
Цель — погонные метры обивки по текущей спецификации на одно изделие, не фактическое списание.
Два норматива по 1 м удалены по согласованному правилу. Глубина 2000 мм подтверждена пользователем и сохранена.

Признаки: ширина, глубина, **высота**, уровень, семейство ткани. Дополнительно сравниваем варианты с числом мест.
Название изделия, дата и идентификаторы не подаются модели. Категории кодируются OneHotEncoder;
для неизвестного семейства при прогнозе используется `handle_unknown='ignore'`.
Суммарный вес каждого полного варианта одинаков, чтобы частые изделия не подавляли редкие.

Три ячейки: данные → обучение и внутренний выбор → отдельный тест.
В VS Code: ядро **Python (fabric)** / `.venv`, запуск сверху вниз **Shift+Enter**.
'''),
    nbf.v4.new_code_cell('''from pathlib import Path
import sys
import pandas as pd
from IPython.display import display

ROOT = next(p for p in [Path.cwd(), *Path.cwd().parents]
            if (p / 'data/francuz_three_years/francuz_clean.csv').exists())
if str(ROOT / 'scripts') not in sys.path:
    sys.path.insert(0, str(ROOT / 'scripts'))
from train_three_years import read_data, run_experiment, FEATURES, TARGET

df = read_data()
print(f'Строк: {len(df)}; сочетаний габаритов: {df["ГруппаРазмеров"].nunique()}')
df[FEATURES + [TARGET]].head(8)'''),
    nbf.v4.new_markdown_cell('''**Тест отделён до обучения.** Фиксированный seed=42, 25% групп габаритов в тесте.
Все изделия одного сочетания ширины, глубины и высоты идут в одну часть, независимо от уровня и ткани.
По числу строк доля теста больше: в него попали часто заказываемые размеры.

- Обучение: **486 строк, 35 сочетаний габаритов**.
- Тест: **472 строки, 12 сочетаний габаритов**.
- **47 связанных строк** исключены из этого опыта, чтобы заказы, спецификации и проекты/изделия калькулятора не пересекались.

Разделение и фактические CSV сохранены в `outputs/three_year_training/train.csv`, `test.csv`, `split_lock.json`
до первого обучения. Повторный запуск проверяет тот же состав и SHA-256 исходных данных.

Внутри обучения — четыре проверки по целиком отложенным группам габаритов.
Сравниваем медиану, Ridge и RandomForest; две модели — с местами и без.
Параметры фиксированы заранее. Победитель выбирается по средней ошибке с равным весом каждого размера.
Ни выбор модели, ни преобразования, ни вычисление обучающих весов не используют тестовую часть.
'''),
    nbf.v4.new_code_cell('''experiment = run_experiment()
display(pd.DataFrame(experiment['report']['split']).T.rename(columns={
    'rows': 'Строк', 'dimension_groups': 'Габаритов', 'full_configurations': 'Полных вариантов'}))
print('Сравнение моделей только внутри обучения:')
display(experiment['cv'][['Модель', 'MAE_по_размерам_м', 'MAE_м']].round(3))
print('Выбрана:', experiment['report']['selected_model'])
print('Признаки:', ', '.join(experiment['report']['features_used_by_selected_model']))'''),
    nbf.v4.new_markdown_cell('''**Финальная проверка на сохранённом тесте.**
`MAE_м` — средняя абсолютная ошибка по строкам изделий.
`MAE_по_размерам_м` — средняя по каждому размеру, затем средняя между размерами; редкие размеры имеют равный вес с частыми.
`MAE_по_вариантам_м` — равный вес полного варианта, включая семейство ткани.
Все оценки — в погонных метрах. Метрики с теста не используются для перенастройки модели.
'''),
    nbf.v4.new_code_cell('''display(experiment['test'].round(3))
predictions = experiment['predictions']
print('Ошибок больше 50 см:', experiment['report']['test_errors_above_half_metre'])
print(f'Максимальная ошибка: {experiment["report"]["test_max_absolute_error_m"]:.2f} м')
print('Пересечений между обучением и тестом:', experiment['report']['split_audit'])
print('Подтверждённое изделие глубиной 2000 мм находится в:',
      experiment['report']['confirmed_2000mm_sofa_partition'])
display(predictions.nlargest(5, 'АбсолютнаяОшибка_погм')[
    ['IDИзделия', 'Изделие', 'Ширина_мм', 'Глубина_мм', 'ОбивочнаяТкань', TARGET,
     'Прогноз_погм', 'АбсолютнаяОшибка_погм']
].rename(columns={TARGET: 'Норма_погм'}).round(3))
print('Модель, train.csv, test.csv и прогнозы: outputs/three_year_training')'''),
    nbf.v4.new_markdown_cell('''Оценка относится к **12 отложенным сочетаниям габаритов**, а не 472 независимым конструкциям.
В тесте только высота 850 мм; точность на высоте 800 мм этим тестом не подтверждена.
Часть обозначений семейств ткани ещё требует согласования написаний. Исторические изменения конструкции
и спецификаций отдельно не моделируются. Сам по себе большой остаток не доказывает ошибку в 1С.

Разделение отличается от прошлых экспериментов, поэтому разница в метриках не доказывает эффект только от добавления данных.
Это диагностическая проверка уже изученной выборки; финальную проверку калькулятора следует проводить на новых изделиях.
Модель сохранена после обучения только на 486 обучающих строках — тест не добавлен в обучение.
'''),
], metadata={'kernelspec': {'display_name': 'Python (fabric)', 'language': 'python', 'name': 'fabric'},
             'language_info': {'name': 'python', 'version': '3.12.14'}})
nbf.validate(nb)
nbf.write(nb, ROOT / 'notebooks/06_three_year_training.ipynb')
print('Saved three-year training notebook: 3 code cells')
