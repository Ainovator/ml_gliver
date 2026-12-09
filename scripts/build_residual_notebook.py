"""Compact executed notebook for the saved residual-boosting experiment."""
from pathlib import Path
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

OUT = ROOT / 'outputs/residual_boost_training'
fig, axes = plt.subplots(1, 2, figsize=(10, 4), sharey=True)
colors = ['#4779ba', '#e38a35', '#218763']
for ax, name, title in zip(axes, ['cv_comparison.csv', 'test_metrics.csv'],
                           ['Внутренние проверки (CV)', 'Отложенная выборка (test)']):
    table = pd.read_csv(OUT / name, encoding='utf-8-sig')
    values = table['MAE_по_размерам_м'] * 100
    ax.bar(table['Модель'], values, color=colors)
    for i, value in enumerate(values):
        ax.text(i, value + .5, f'{value:.1f}', ha='center')
    ax.set_title(title)
    ax.grid(axis='y', alpha=.2)
    ax.set_axisbelow(True)
axes[0].set_ylabel('Средняя ошибка при равном весе габарита, см')
axes[0].set_ylim(0, 35)
fig.suptitle('Ridge + CatBoost: сравнение на неизменных разбиениях')
fig.tight_layout()
fig.savefig(OUT / 'comparison.png', dpi=150)
plt.close(fig)

nb = nbf.v4.new_notebook(cells=[
    nbf.v4.new_markdown_cell('''# Линейная модель + бустинг поправок

Прогноз = Ridge + поправка CatBoost. Сначала Ridge обучается на норме ткани,
затем CatBoost — на разности между нормой и прогнозом Ridge на тех же обучающих строках.
Это последовательное обучение остаткам. В каждой из четырёх проверок обе части
обучаются заново без доступа к проверочным изделиям.

Обучение: 486 строк / 35 габаритов. Отложенная выборка: 472 строки / 12 габаритов.
Связанные заказы, спецификации и проекты разделены согласно прежнему разбиению.
Обе части дают одинаковый суммарный вес каждой полной конфигурации.

Ridge: alpha=1, без количества мест. Для поправки проверены глубины 2/4,
L2 3/10, 200/600 деревьев, с количеством мест и без — 16 вариантов.
Выбор по средней абсолютной ошибке с равным весом габарита только на CV.
Скорость обучения 0.05, seed=42, RMSE; ручных порогов ширины нет.

Три ячейки ниже показывают готовый результат, не запускают обучение.
Повтор эксперимента из корня: `.venv/Scripts/python.exe scripts/train_residual_boost.py`.
'''),
    nbf.v4.new_code_cell('''from pathlib import Path
import json
import pandas as pd
from IPython.display import display, Image

ROOT = next(p for p in [Path.cwd(), *Path.cwd().parents]
            if (p / 'outputs/residual_boost_training/experiment.json').exists())
OUT = ROOT / 'outputs/residual_boost_training'
report = json.loads((OUT / 'experiment.json').read_text(encoding='utf-8'))
print('Выбранные параметры:', report['selected'])
print('Лучший метод по CV:', report['cv_preferred_model'])
cols = ['Модель', 'MAE_м', 'MAE_по_размерам_м', 'MAE_по_вариантам_м',
        'MAPE_%', 'МаксОшибка_м', 'ДоляЗанижений_%', 'ОшибокБольше0.5м']
for label, name in [('Внутренние проверки', 'cv_comparison.csv'), ('Отложенная выборка', 'test_metrics.csv')]:
    print(label)
    display(pd.read_csv(OUT / name)[cols].round(4))
display(Image(filename=str(OUT / 'comparison.png')))
print('MAE_м: среднее по строкам; MAE_по_размерам_м: сначала внутри габарита, затем между габаритами.')'''),
    nbf.v4.new_markdown_cell('''## Крупные размеры и устойчивость между проверками
В проверке №3 ширины 2800–3000 мм отсутствовали в обучении, максимум был 2600 мм.
Показываем их отдельно, потому что предыдущий разбор выявил здесь слабость CatBoost.
Это диагностический срез, а не новый независимый тест.
'''),
    nbf.v4.new_code_cell('''dims = pd.read_csv(OUT / 'dimension_comparison.csv')
display(dims[(dims['Часть'] == 'CV') & (dims['Ширина_мм'] >= 2800)][
    ['Ширина_мм', 'Глубина_мм', 'Высота_мм', 'Модель', 'Строк', 'MAE_м', 'МаксОшибка_м']].round(3))
folds = pd.read_csv(OUT / 'cv_fold_metrics.csv')
config = report['selected']['config']
chosen = folds[(folds['depth'] == config['depth']) & (folds['l2_leaf_reg'] == config['l2_leaf_reg']) &
               (folds['seats'] == config['seats']) & (folds['iterations'] == report['selected']['iterations'])]
display(chosen[['fold', 'MAE_м', 'MAE_по_размерам_м', 'МаксОшибка_м']].round(3))'''),
    nbf.v4.new_markdown_cell('''## Оставшиеся ошибки
Средняя ошибка снизилась, однако это не означает улучшения каждой строки.
Отдельно проверяем максимум и частоту занижений; большой расход не удаляем автоматически.
'''),
    nbf.v4.new_code_cell('''errors = pd.read_csv(OUT / 'largest_errors.csv')
display(errors.head(10)[['IDИзделия', 'Ширина_мм', 'Глубина_мм', 'Высота_мм', 'Уровень',
                       'СемействоТкани', 'РасходПоСпецификации_погм', 'ПрогнозRidge_погм',
                       'ПрогнозCatBoost_погм', 'ПрогнозГибрид_погм', 'ОшибкаГибрид_погм']].round(3))
assert not any(report['split_audit'].values())
assert report['source_files_unchanged'] and not report['deployed_model_changed']
print('Исходные данные и разбиение сохранены. Сайт продолжает использовать прежнюю модель.')'''),
    nbf.v4.new_markdown_cell('''Обучаемся на текущих нормах спецификаций, не на фактическом списании.
Версия конструкции и ширина рулона неизвестны. CV использовался для выбора параметров,
а отложенная выборка уже изучалась — окончательное подтверждение требует новых изделий.
Повышенного штрафа за занижение в этом эксперименте нет.
''')
], metadata={'kernelspec': {'display_name': 'Python (fabric)', 'language': 'python', 'name': 'fabric'},
             'language_info': {'name': 'python'}})
nbf.validate(nb)
NotebookClient(nb, timeout=90, startup_timeout=30,
               resources={'metadata': {'path': str(ROOT)}}, kernel_name='fabric').execute()
target = ROOT / 'notebooks/08_residual_boost_comparison.ipynb'
nbf.write(nb, target)
assert all(c.get('execution_count') is not None for c in nb.cells if c.cell_type == 'code')
assert not any(o.output_type == 'error' for c in nb.cells if c.cell_type == 'code' for o in c.outputs)
print('Saved executed notebook:', target.name)
