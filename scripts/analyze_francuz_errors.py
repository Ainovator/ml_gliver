"""Read-only diagnostic of saved predictions; no fitting or split changes."""
from pathlib import Path
import hashlib
import json
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'outputs/francuz_error_review'
BASE = ROOT / 'outputs/three_year_training'
BOOST = ROOT / 'outputs/catboost_training'
ID = 'IDИзделия'
Y = 'РасходПоСпецификации_погм'
DIMS = ['Ширина_мм', 'Глубина_мм', 'Высота_мм']
INPUTS = DIMS + ['Уровень', 'СемействоТкани']

def read(path):
    return pd.read_csv(path, encoding='utf-8-sig', dtype={ID: str})

def save(frame, name):
    frame.to_csv(OUT / name, index=False, encoding='utf-8-sig')

def metrics(g):
    e = g['Ошибка_м']
    return {'Строк': len(g), 'Габаритов': g['ГруппаРазмеров'].nunique(),
            'Конфигураций': g['ГруппаВарианта'].nunique(),
            'MAE_м': e.abs().mean(), 'MAE_равный_вес_габарита_м':
            g.groupby('ГруппаРазмеров')['АбсОшибка_м'].mean().mean(),
            'MAE_равный_вес_конфигурации_м':
            g.groupby('ГруппаВарианта')['АбсОшибка_м'].mean().mean(),
            'Смещение_м': e.mean(), 'МаксОшибка_м': e.abs().max(),
            'Занижений': int((e < -1e-8).sum()),
            'Занижений_более_0.5м': int((e < -0.5).sum()),
            'Среднее_при_занижении_м': -e[e < -1e-8].mean(),
            'Ошибок_более_0.5м': int((e.abs() > 0.5).sum())}

def aggregate(frame, keys):
    rows = []
    for key, g in frame.groupby(keys, dropna=False, sort=True):
        if not isinstance(key, tuple):
            key = (key,)
        rows.append(dict(zip(keys, key)) | metrics(g))
    return pd.DataFrame(rows)

def main():
    OUT.mkdir(exist_ok=True, parents=True)
    train, test = read(BASE / 'train.csv'), read(BASE / 'test.csv')
    folds = read(BASE / 'cv_split.csv')
    support = []
    for fold, manifest in folds.groupby('Проверка'):
        fit = train[train[ID].isin(manifest.loc[manifest['Часть'].eq('train'), ID])]
        valid = train[train[ID].isin(manifest.loc[manifest['Часть'].eq('validation'), ID])]
        for _, row in valid.iterrows():
            support.append(support_row(row, fit) | {ID: row[ID], 'Проверка': fold})
    cv_support = pd.DataFrame(support)
    assert cv_support[ID].is_unique and set(cv_support[ID]) == set(train[ID])
    test_support = pd.DataFrame([support_row(row, train) | {ID: row[ID], 'Проверка': 0}
                                 for _, row in test.iterrows()])
    selected = read(BOOST / 'cv_metrics.csv').iloc[0]['Модель']
    frames = []
    for model, folder, selection in [('Ridge', BASE, 'Ridge без мест'), ('CatBoost', BOOST, selected)]:
        cv = read(folder / 'cv_predictions.csv')
        cv = cv[cv['Модель'].eq(selection)]
        assert cv[ID].is_unique and set(cv[ID]) == set(train[ID])
        cv = train.merge(cv[[ID, 'Прогноз_погм']], on=ID, validate='one_to_one')
        cv = cv.merge(cv_support, on=ID, validate='one_to_one')
        held = read(BOOST / 'test_predictions.csv')
        held = test.merge(held[[ID, f'Прогноз{model}_погм']].rename(
            columns={f'Прогноз{model}_погм': 'Прогноз_погм'}), on=ID, validate='one_to_one')
        held = held.merge(test_support, on=ID, validate='one_to_one')
        for part, frame in [('CV', cv), ('test', held)]:
            frame['Часть'] = part
            frame['Метод'] = model
            frame['Ошибка_м'] = frame['Прогноз_погм'] - frame[Y]
            frame['АбсОшибка_м'] = frame['Ошибка_м'].abs()
            frame['ГодЗавершения'] = pd.to_datetime(frame['ДатаЗавершения']).dt.year
            assert np.isfinite(frame['Ошибка_м']).all()
            frames.append(frame)
    all_rows = pd.concat(frames, ignore_index=True)
    summary = aggregate(all_rows, ['Часть', 'Метод'])
    save(summary, 'metrics.csv')
    for keys, name in [(DIMS, 'dimensions'), (['Ширина_мм'], 'width'),
                       (['Уровень'], 'comfort'), (['СемействоТкани'], 'fabric'),
                       (['КоличествоМест'], 'seats'), (['ГодЗавершения'], 'year'),
                       (['ВнеДиапазонаОбучения'], 'extrapolation')]:
        save(aggregate(all_rows, ['Часть', 'Метод'] + keys), name + '.csv')
    save(all_rows, 'all_errors.csv')
    top = all_rows.sort_values('АбсОшибка_м', ascending=False).groupby(
        ['Часть', 'Метод'], sort=False).head(15)
    save(top, 'largest_errors.csv')
    # Conflicting targets are inspected separately within each fixed partition.
    conflict_rows, conflict_groups = [], []
    for part, data in [('train', train), ('test', test)]:
        for key, g in data.groupby(INPUTS):
            if g[Y].round(6).nunique() > 1:
                conflict_groups.append(dict(zip(INPUTS, key)) | {'Часть': part,
                    'Строк': len(g), 'РазныхНорм': g[Y].round(6).nunique(),
                    'Разброс_м': g[Y].max() - g[Y].min(),
                    'Нормы': '; '.join(str(v) for v in sorted(g[Y].unique()))})
                conflict_rows.append(g.assign(Часть=part))
    save(pd.DataFrame(conflict_groups), 'conflicting_inputs.csv')
    save(pd.concat(conflict_rows).sort_values(INPUTS + ['ДатаЗавершения']), 'conflicting_rows.csv')
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.7), sharey=True)
    for ax, part in zip(axes, ['CV', 'test']):
        for model, color in [('Ridge', '#2563eb'), ('CatBoost', '#e67928')]:
            g = all_rows[all_rows['Часть'].eq(part) & all_rows['Метод'].eq(model)]
            widths = g.groupby('Ширина_мм')['АбсОшибка_м'].mean()
            ax.plot(widths.index, widths.values, 'o-', color=color, label=model, markersize=4)
        ax.set_title('Проверки внутри обучения (CV)' if part == 'CV' else 'Отложенная выборка (test)')
        ax.set_xlabel('Ширина изделия, мм')
        ax.grid(alpha=.2)
        ax.legend()
    axes[0].set_ylabel('Средняя абсолютная ошибка, п.м')
    fig.suptitle('Ошибки по наблюдаемой ширине — без заданного порога')
    fig.text(.5, .01, 'Состав конфигураций и число строк различаются. Это диагностика, а не зависимость расхода от ширины.', ha='center', fontsize=9)
    fig.tight_layout(rect=(0, .04, 1, 1))
    fig.savefig(OUT / 'errors_by_width.png', dpi=150)
    plt.close(fig)
    sources = [BASE / 'train.csv', BASE / 'test.csv', BASE / 'cv_predictions.csv',
               BASE / 'cv_split.csv', BASE / 'split_lock.json', BOOST / 'cv_predictions.csv',
               BOOST / 'test_predictions.csv', BOOST / 'cv_metrics.csv']
    audit = {'sources_sha256': {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                               for p in sources},
             'selected_catboost': selected, 'models_retrained': False, 'test_split_changed': False,
             'target': Y, 'error_sign': 'prediction minus specification norm',
             'limitations': ['CV used for model selection, not nested unbiased evaluation',
                             'Previously examined holdout, not independent final confirmation',
                             'Current norms, no historical specification version',
                             '2050 was illustrative; no threshold is imposed']}
    (OUT / 'audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding='utf-8')
    print(summary.round(4).to_string(index=False))
    print('\nEXTRAPOLATION\n', aggregate(all_rows, ['Часть', 'Метод', 'ВнеДиапазонаОбучения']).round(4).to_string(index=False))
    print('\nTOP DIMENSIONS CV\n', aggregate(all_rows[all_rows['Часть'].eq('CV')], ['Метод'] + DIMS).sort_values('MAE_м', ascending=False).head(12).round(3).to_string(index=False))
    print('\nCONFLICTS\n', pd.DataFrame(conflict_groups).to_string(index=False))

def support_row(row, fit):
    outside = [col for col in DIMS if not fit[col].min() <= row[col] <= fit[col].max()]
    return {'ВнеДиапазонаОбучения': bool(outside), 'ПараметрыВнеДиапазона': '; '.join(outside),
            'ШиринаОбученияМин': fit['Ширина_мм'].min(), 'ШиринаОбученияМакс': fit['Ширина_мм'].max(),
            'ТканьНовая': row['СемействоТкани'] not in set(fit['СемействоТкани'])}

if __name__ == '__main__':
    main()
