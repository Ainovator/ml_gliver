"""Three-cell notebook: diversity, grouped model selection, unseen-size test."""
from pathlib import Path
import nbformat as nbf

ROOT = Path(__file__).resolve().parents[1]
nb = nbf.v4.new_notebook(cells=[
    nbf.v4.new_markdown_cell('''# Проверка на новых размерах диванов

В первом опыте тестом были последние два месяца: 32 из 246 строк.
Теперь проверяем другой вопрос: **сможем ли предсказать норматив для сочетания габаритов,
которого не было в обучении?** Старый опыт остаётся в тетрадке 03.

Уникальность считаем на трёх уровнях:
- габариты: ширина + глубина + высота;
- конструкция: габариты + модель + тип + комфортность + число мест;
- полный вариант: конструкция + семейство обивки. Цвет не включаем.

Один вариант может иметь несколько наблюдений. Их сохраняем: повторные значения помогают увидеть разброс.
В обучении **суммарный вес каждого полного варианта одинаков**, чтобы частые заказы не подавляли редкие.
Цель по-прежнему — текущий норматив спецификации, а не фактическое списание.
'''),
    nbf.v4.new_code_cell('''from pathlib import Path
import sys
import pandas as pd
from IPython.display import display

ROOT = next(p for p in [Path.cwd(), *Path.cwd().parents]
            if (p / 'data/francuz_year/francuz_clean.csv').exists())
if str(ROOT / 'scripts') not in sys.path:
    sys.path.insert(0, str(ROOT / 'scripts'))
from train_unique_cases import prepare_data, run_experiment, CONSTRUCTION, TARGET

df, cases, dimensions = prepare_data()
print(f'Строк: {len(df)}; габаритов: {len(dimensions)}; '
      f'конструкций: {len(df[CONSTRUCTION].drop_duplicates())}; полных вариантов: {len(cases)}')
print('Самые частые габариты:')
display(dimensions.nlargest(5, 'Наблюдений'))
print('Одинаковые записанные признаки, но разные нормы — требуют проверки:')
display(cases.loc[cases['РазныхНормативов'] > 1,
    ['Уровень', 'КоличествоМест', 'Ширина_мм', 'Глубина_мм', 'СемействоТкани',
     'Наблюдений', 'НормаМин_погм', 'НормаМакс_погм']])'''),
    nbf.v4.new_markdown_cell('''**Разделяем по габаритам, а не по отдельным строкам.**
Все изделия одного размера попадают в одну часть, независимо от ткани и комфортности.
Фиксированное случайное разделение выделяет 40% групп размеров в тест. Это не обязательно 40% строк.
Поэтому ровно 150 обучающих строк не требуется: важнее сохранить целостность групп и разнообразие.
Из обучения дополнительно убираем строки, связанные с тестом через заказ, спецификацию или проект/изделие калькулятора.

Только внутри обучения трижды меняем проверяемые группы размеров и сравниваем те же модели, что раньше.
Выбираем модель по ошибке, усреднённой сначала внутри каждого размера, потом между размерами.
Преобразования и веса рассчитываются отдельно для каждой обучающей части.
Скрипт: `scripts/train_unique_cases.py`. Никаких настроек по финальному тесту.
'''),
    nbf.v4.new_code_cell('''experiment = run_experiment()
display(pd.DataFrame(experiment['report']['split']).T.rename(columns={
    'rows': 'Строк', 'dimension_groups': 'Габаритов', 'full_configurations': 'Полных вариантов'}))
print('Сравнение моделей только внутри обучения:')
display(experiment['cv'][['Модель', 'MAE_по_размерам_м', 'MAE_м']].round(3))
print('Выбрана:', experiment['report']['selected_model'])
print('Пересечений между обучением и тестом:', experiment['report']['split_audit'])'''),
    nbf.v4.new_markdown_cell('''**Тест на целиком отложенных размерах.**
`MAE_м` — средняя абсолютная ошибка по строкам изделий.
`MAE_по_размерам_м` — каждый размер имеет одинаковый вес, даже если его заказали всего один раз.
`MAE_по_вариантам_м` — одинаковый вес каждого полного варианта, включая семейство ткани.
Все три оценки в метрах; меньшие значения лучше.
'''),
    nbf.v4.new_code_cell('''display(experiment['test'].round(3))
predictions = experiment['predictions']
print('Знакомых сочетаний габаритов в тесте:', int(predictions['РазмерыБылиВОбучении'].sum()))
print('Изделий за диапазонами обучающих размеров:', int(predictions['ВнеДиапазонаОбучения'].sum()))
print('Пять наибольших ошибок:')
display(predictions.nlargest(5, 'АбсолютнаяОшибка_погм')[
    ['Уровень', 'КоличествоМест', 'Ширина_мм', 'Глубина_мм', TARGET, 'Прогноз_погм', 'АбсолютнаяОшибка_погм']
].rename(columns={TARGET: 'Норма_погм'}).round(3))
print('Каталоги уникальных случаев: data/francuz_year/francuz_unique_cases.csv и francuz_unique_dimensions.csv')
print('Результаты и исключённые строки: outputs/unique_cases_training')'''),
    nbf.v4.new_markdown_cell('''Ровно совпадающих габаритов между частями нет, но отдельные значения ширины или глубины
могут быть знакомы модели. Это проверка новых сочетаний, а не гарантия работы при любой новой ширине.
Тест мал: во всей выборке лишь 31 сочетание габаритов. Смена разделения может изменить результат.

Это диагностическое повторное разделение уже изученных данных, не новая внешняя выборка.
Окончательную проверку нужно будет провести на новых изделиях. Пять вариантов с разными нормами сохранены
в `conflicting_norms.csv`; медиана в каталоге служит сводкой и не заменяет исходные цели при обучении.

Метод разделения: [GroupShuffleSplit](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.GroupShuffleSplit.html).
Внутренняя проверка: [GroupKFold](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.GroupKFold.html).
'''),
], metadata={'kernelspec': {'display_name': 'Python (fabric)', 'language': 'python', 'name': 'fabric'},
             'language_info': {'name': 'python', 'version': '3.12.14'}})
nbf.validate(nb)
nbf.write(nb, ROOT / 'notebooks/04_unique_cases_training.ipynb')
print('Saved unique cases notebook: 3 code cells')
