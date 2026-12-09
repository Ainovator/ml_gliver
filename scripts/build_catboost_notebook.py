"""Compact, executed notebook showing the saved CatBoost comparison."""
from pathlib import Path
import json
import os

ROOT = Path(__file__).resolve().parents[1]
for variable, relative in {'JUPYTER_CONFIG_DIR': '.jupyter',
                           'JUPYTER_DATA_DIR': '.venv/share/jupyter',
                           'JUPYTER_RUNTIME_DIR': '.cache/jupyter_runtime',
                           'IPYTHONDIR': '.cache/ipython',
                           'MPLCONFIGDIR': '.cache/matplotlib'}.items():
    os.environ.setdefault(variable, str(ROOT / relative))

import nbformat as nbf
from nbclient import NotebookClient
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import pandas as pd

OUT = ROOT / 'outputs/catboost_training'
report = json.loads((OUT / 'experiment.json').read_text(encoding='utf-8'))
dimensions = pd.read_csv(OUT / 'test_dimensions.csv', encoding='utf-8-sig')
dimensions['Габариты'] = dimensions[['Ширина_мм', 'Глубина_мм', 'Высота_мм']].astype(int).astype(str).agg(' × '.join, axis=1)
table = dimensions.pivot(index='Габариты', columns='Модель', values='MAE_м')
fig, ax = plt.subplots(figsize=(11, 6))
table[['Ridge', 'CatBoost']].plot.barh(ax=ax, color=['#4779ba', '#e38a35'], width=.75)
ax.set_xlabel('Средняя абсолютная ошибка, пог. м')
ax.set_ylabel('Габариты, мм')
ax.set_title('Проверка на 12 сочетаниях размеров, отсутствующих в обучении')
ax.grid(axis='x', alpha=.2)
ax.set_axisbelow(True)
fig.tight_layout()
fig.savefig(OUT / 'errors_by_dimensions.png', dpi=150)
plt.close(fig)

nb = nbf.v4.new_notebook(cells=[
    nbf.v4.new_markdown_cell('''# CatBoost и Ridge: одинаковые данные, веса и тест

Цель — расход основной обивки **по текущей спецификации 1С**, в погонных метрах на изделие.
Обучение: **486 изделий / 35 сочетаний габаритов**. Тест: **472 изделия / 12 сочетаний**.
Ещё 47 связанных строк исключены. Повторы не удалены: каждая полная конфигурация имеет одинаковый суммарный вес.

CatBoost: глубины 2, 4, 6; L2 3 или 10; с местами и без; 200 или 600 деревьев.
Итого 24 варианта, четыре сохранённых проверки по группам размеров для каждого.
Скорость обучения 0,05, seed 42, симметричная функция потерь RMSE.
Категории передаются CatBoost напрямую, без ручного кодирования. Порог 2050 мм не задан модели.
Настройки выбираются по средней ошибке с равным весом каждого размера **только внутри обучения**.
Ни ранняя остановка, ни обучение, ни подбор настроек не используют отложенный тест.

Это диагностическое сравнение на уже изученном тесте, не новая независимая оценка.
Сайт продолжает использовать прежнюю модель; модель CatBoost сохранена отдельно.

Три ячейки показывают готовый результат и не запускают обучение заново.
Повторить обучение: `.venv\\Scripts\\python.exe scripts/train_catboost.py` из корня проекта.
Документация: [веса и категориальные признаки](https://catboost.ai/docs/en/concepts/python-reference_catboostregressor_fit),
[параметры обучения](https://catboost.ai/docs/en/references/training-parameters/common).
'''),
    nbf.v4.new_code_cell('''from pathlib import Path
import json
import pandas as pd
from IPython.display import display, Image

ROOT = next(p for p in [Path.cwd(), *Path.cwd().parents]
            if (p / 'outputs/catboost_training/experiment.json').exists())
OUT = ROOT / 'outputs/catboost_training'
report = json.loads((OUT / 'experiment.json').read_text(encoding='utf-8'))
print('Выбранный CatBoost:', report['selected_catboost'])
print('Предпочтение по внутренней проверке:', report['cv_preferred_model'])
print('Ridge: ошибка по размерам на внутренней проверке =', round(report['cv_ridge_MAE_per_dimension'], 3), 'м')
metrics = pd.read_csv(OUT / 'test_metrics.csv', encoding='utf-8-sig')
display(metrics[['Модель', 'MAE_м', 'MAPE_%', 'MAE_по_размерам_м', 'MAE_по_вариантам_м',
                 'МаксОшибка_м', 'ОшибокБольше0.5м']].round(3))
print('MAE_м — среднее по изделиям; MAE_по_размерам_м — равный вес каждого размера.')
print('MAPE — среднее абсолютной ошибки в процентах от норматива каждого изделия.')'''),
    nbf.v4.new_markdown_cell('''## Широкие диваны и отдельные размеры
Диапазоны вокруг 2050 мм используются только для анализа результатов.
Они не доказывают, что у всех тканей и конструкций существует один порог расхода.
В таблице указано количество строк и разных габаритов, чтобы не путать повторы с разнообразием.
'''),
    nbf.v4.new_code_cell('''bands = pd.read_csv(OUT / 'test_width_bands.csv', encoding='utf-8-sig')
display(bands[['Диапазон', 'Модель', 'Строк', 'Габаритов', 'MAE_м', 'MAPE_%', 'МаксОшибка_м']].round(3))
display(Image(filename=str(OUT / 'errors_by_dimensions.png')))
print('Состав по ширине:')
display(pd.read_csv(OUT / 'width_support.csv', encoding='utf-8-sig'))'''),
    nbf.v4.new_markdown_cell('''## Где CatBoost ошибся сильнее всего
Сравниваем ошибки обеих моделей на тех же изделиях. Большое расхождение само по себе
не является основанием удалять строку или объявлять спецификацию ошибочной.
'''),
    nbf.v4.new_code_cell('''errors = pd.read_csv(OUT / 'largest_errors.csv', encoding='utf-8-sig')
display(errors[['IDИзделия', 'Ширина_мм', 'Глубина_мм', 'Высота_мм', 'Уровень', 'СемействоТкани',
                'РасходПоСпецификации_погм', 'ПрогнозCatBoost_погм', 'ПрогнозRidge_погм',
                'АбсолютнаяОшибкаCatBoost_погм']].round(3))
print('Влияние признаков внутри CatBoost (не причинный эффект):')
display(pd.read_csv(OUT / 'feature_importance.csv', encoding='utf-8-sig').round(2))
assert not any(report['split_audit'].values())
print('Пересечений обучающей и тестовой частей по проверенным ключам нет.')'''),
    nbf.v4.new_markdown_cell('''Ограничения: в тесте только 12 сочетаний габаритов и высота 850 мм.
Ширина рулона и версия конструкции отсутствуют; исторические изменения спецификаций отдельно не моделируются.
Более сильный штраф за недооценку пока не применялся: сначала сравниваем алгоритмы с одинаковым отношением к знаку ошибки.
Новые закрытые изделия нужны для дальнейшей независимой проверки.
'''),
], metadata={'kernelspec': {'display_name': 'Python (fabric)', 'language': 'python', 'name': 'fabric'},
             'language_info': {'name': 'python', 'version': '3.12.14'}})
nbf.validate(nb)
NotebookClient(nb, timeout=90, startup_timeout=30, resources={'metadata': {'path': str(ROOT)}}, kernel_name='fabric').execute()
nbf.write(nb, ROOT / 'notebooks/07_catboost_comparison.ipynb')
print('Saved executed notebook: 07_catboost_comparison.ipynb')
