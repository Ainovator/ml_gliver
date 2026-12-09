"""Ridge plus CatBoost residual correction, on the frozen purged grouped folds.

Both stages fit only the fold's training rows. Residual targets are in-sample
Ridge residuals (sequential additive fitting, not stacking OOF predictions).
The previously examined test is read for scoring only after selection is saved.
"""
from pathlib import Path
import hashlib
import itertools
import json

import catboost
from catboost import CatBoostRegressor
import joblib
import numpy as np
import pandas as pd

from train_three_years import candidates, fit, FEATURES, TARGET, DIMENSIONS
from train_unique_cases import check_disjoint, weights
from train_catboost import estimator, columns, extended_score

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'outputs/three_year_training'
BOOST = ROOT / 'outputs/catboost_training'
OUT = ROOT / 'outputs/residual_boost_training'
ID = 'IDИзделия'
CHECKPOINTS = [200, 600]

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def read(path):
    return pd.read_csv(path, encoding='utf-8-sig', dtype={ID: str})

def save(frame, name):
    frame.to_csv(OUT / name, index=False, encoding='utf-8-sig')

def write_json(name, data):
    (OUT / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')

def fit_correction(config, frame, residual, iterations):
    w = weights(frame)
    totals = w.groupby(frame['ГруппаВарианта']).sum()
    np.testing.assert_allclose(totals, totals.iloc[0])
    model = estimator(config, iterations)
    model.fit(frame[columns(config['seats'])], residual, sample_weight=w.to_numpy())
    return model

def run_experiment():
    OUT.mkdir(exist_ok=True, parents=True)
    protected = [BASE / name for name in ['split_lock.json', 'cv_split.csv', 'train.csv',
                 'test.csv', 'model.joblib', 'cv_predictions.csv', 'test_predictions.csv']]
    protected += [BOOST / 'model.cbm', BOOST / 'test_predictions.csv']
    before = {str(p.relative_to(ROOT)): sha(p) for p in protected}
    lock = json.loads((BASE / 'split_lock.json').read_text(encoding='utf-8'))
    assert sha(ROOT / 'data/francuz_three_years/francuz_clean.csv') == lock['data_sha256']
    train = read(BASE / 'train.csv')
    assert train[ID].is_unique and set(train[ID]) == set(lock['train_ids'])
    manifest = read(BASE / 'cv_split.csv')
    ridge_template = candidates()['Ridge без мест']
    folds, validation_ids = [], []
    base_oof = pd.Series(np.nan, index=train.index)
    # Fit the linear stage once per fold; reuse it for all residual candidates.
    for fold_id, group in manifest.groupby('Проверка', sort=True):
        a = train[train[ID].isin(group.loc[group['Часть'].eq('train'), ID])].copy()
        b = train[train[ID].isin(group.loc[group['Часть'].eq('validation'), ID])].copy()
        check_disjoint(a, b)
        ridge = fit(ridge_template, a)
        residual = a[TARGET].to_numpy() - ridge.predict(a[FEATURES])
        base_prediction = ridge.predict(b[FEATURES])
        base_oof.loc[b.index] = base_prediction
        validation_ids.extend(b[ID])
        folds.append((int(fold_id), a, b, residual, base_prediction))
    assert len(validation_ids) == len(set(validation_ids)) == len(train)
    assert set(validation_ids) == set(train[ID])
    previous_cv = read(BASE / 'cv_predictions.csv')
    previous_cv = previous_cv[previous_cv['Модель'].eq('Ridge без мест')].set_index(ID)
    np.testing.assert_allclose(base_oof, previous_cv.loc[train[ID], 'Прогноз_погм'], atol=1e-10)
    configs = [dict(depth=d, l2_leaf_reg=l2, seats=seats)
               for d, l2, seats in itertools.product([2, 4], [3, 10], [False, True])]
    plan = {'data_sha256': lock['data_sha256'], 'source_hashes': before,
            'configs': configs, 'iterations': CHECKPOINTS, 'learning_rate': .05,
            'ridge': 'Existing Ridge alpha=1, no seats, refitted inside every fold',
            'residual_target': 'target minus in-sample Ridge prediction on fold training only',
            'features': 'Ridge: dimensions + comfort + fabric family; correction: optionally seats',
            'sample_weight': 'Equal total weight per full configuration, recomputed per fit for both stages',
            'selection': 'Minimum mean per-dimension absolute error on saved training CV folds',
            'loss': 'RMSE for correction, symmetric errors', 'random_seed': 42,
            'catboost_version': catboost.__version__, 'test_used_for_selection': False}
    if (OUT / 'plan.json').exists():
        assert json.loads((OUT / 'plan.json').read_text(encoding='utf-8')) == plan
    else:
        write_json('plan.json', plan)
    scores, predictions, fold_scores = [], [], []
    for i, config in enumerate(configs, 1):
        oof = {n: pd.Series(np.nan, index=train.index) for n in CHECKPOINTS}
        for fold_id, a, b, residual, base_prediction in folds:
            correction = fit_correction(config, a, residual, max(CHECKPOINTS))
            for n in CHECKPOINTS:
                p = base_prediction + correction.predict(b[columns(config['seats'])], ntree_end=n)
                oof[n].loc[b.index] = p
                fold_scores.append({**config, 'iterations': n, 'fold': fold_id, **extended_score(b, p)})
        for n in CHECKPOINTS:
            p = oof[n]
            assert p.notna().all() and (p > 0).all()
            name = f"Ridge+CatBoost d={config['depth']} l2={config['l2_leaf_reg']} seats={config['seats']} trees={n}"
            scores.append({'Модель': name, **config, 'iterations': n, **extended_score(train, p.to_numpy())})
            frame = train[[ID, 'ГруппаРазмеров', TARGET]].copy()
            frame['Модель'], frame['Прогноз_погм'] = name, p
            predictions.append(frame)
        print(f'CV {i}/{len(configs)}: {config}', flush=True)
    cv = pd.DataFrame(scores).sort_values('MAE_по_размерам_м', kind='stable').reset_index(drop=True)
    best = cv.iloc[0]
    selected = {'depth': int(best['depth']), 'l2_leaf_reg': int(best['l2_leaf_reg']), 'seats': bool(best['seats'])}
    n = int(best['iterations'])
    write_json('selection.json', {'config': selected, 'iterations': n,
                                 'cv_MAE_per_dimension': float(best['MAE_по_размерам_м'])})
    save(cv, 'cv_metrics.csv')
    save(pd.DataFrame(fold_scores), 'cv_fold_metrics.csv')
    save(pd.concat(predictions, ignore_index=True), 'cv_predictions.csv')
    # The model and its choice are frozen before test targets are loaded.
    ridge = fit(ridge_template, train)
    correction = fit_correction(selected, train, train[TARGET].to_numpy() - ridge.predict(train[FEATURES]), n)
    joblib.dump(ridge, OUT / 'ridge.joblib')
    correction.save_model(str(OUT / 'correction.cbm'))
    test = read(BASE / 'test.csv')
    assert test[ID].is_unique and set(test[ID]) == set(lock['test_ids'])
    audit = check_disjoint(train, test)
    base_p = ridge.predict(test[FEATURES])
    correction_p = correction.predict(test[columns(selected['seats'])])
    p = base_p + correction_p
    assert np.isfinite(p).all() and (p > 0).all()
    restored = CatBoostRegressor()
    restored.load_model(str(OUT / 'correction.cbm'))
    np.testing.assert_allclose(p, joblib.load(OUT / 'ridge.joblib').predict(test[FEATURES]) +
                               restored.predict(test[columns(selected['seats'])]), atol=1e-12)
    saved_test = read(BOOST / 'test_predictions.csv').set_index(ID).loc[test[ID]]
    np.testing.assert_allclose(base_p, saved_test['ПрогнозRidge_погм'], atol=1e-10)
    pred = test.copy()
    pred['ПрогнозRidge_погм'] = base_p
    pred['ПрогнозCatBoost_погм'] = saved_test['ПрогнозCatBoost_погм'].to_numpy()
    pred['Поправка_погм'] = correction_p
    pred['ПрогнозГибрид_погм'] = p
    pred['ОшибкаГибрид_погм'] = p - test[TARGET].to_numpy()
    pred['АбсолютнаяОшибкаГибрид_погм'] = np.abs(pred['ОшибкаГибрид_погм'])
    save(pred, 'test_predictions.csv')
    save(pred.nlargest(15, 'АбсолютнаяОшибкаГибрид_погм'), 'largest_errors.csv')
    test_metrics = pd.DataFrame([{'Модель': name, **extended_score(test, prediction)}
                                for name, prediction in [('Ridge', base_p),
                                ('CatBoost', pred['ПрогнозCatBoost_погм'].to_numpy()), ('Гибрид', p)]])
    save(test_metrics, 'test_metrics.csv')
    boost_cv = read(BOOST / 'cv_metrics.csv').iloc[0]
    boost_oof = read(BOOST / 'cv_predictions.csv')
    boost_oof = boost_oof[boost_oof['Модель'].eq(boost_cv['Модель'])].set_index(ID).loc[train[ID], 'Прогноз_погм']
    hybrid_oof = pd.concat(predictions)
    hybrid_oof = hybrid_oof[hybrid_oof['Модель'].eq(best['Модель'])].set_index(ID).loc[train[ID], 'Прогноз_погм']
    comparison = pd.DataFrame([{'Модель': name, **extended_score(train, values)}
                              for name, values in [('Ridge', base_oof.to_numpy()),
                              ('CatBoost', boost_oof.to_numpy()), ('Гибрид', hybrid_oof.to_numpy())]])
    save(comparison, 'cv_comparison.csv')
    selected_rows = train.copy()
    for name, values in [('Ridge', base_oof.to_numpy()), ('CatBoost', boost_oof.to_numpy()), ('Гибрид', hybrid_oof.to_numpy())]:
        selected_rows[f'Прогноз{name}_погм'] = values
    save(selected_rows, 'selected_cv_predictions.csv')
    dimensions = []
    for part, frame in [('CV', selected_rows), ('test', pred)]:
        for key, group in frame.groupby(DIMENSIONS):
            for name in ['Ridge', 'CatBoost', 'Гибрид']:
                dimensions.append({'Часть': part, **dict(zip(DIMENSIONS, key)), 'Модель': name,
                                   'Строк': len(group), **extended_score(group, group[f'Прогноз{name}_погм'].to_numpy())})
    save(pd.DataFrame(dimensions), 'dimension_comparison.csv')
    assert all(sha(ROOT / path) == digest for path, digest in before.items())
    report = {'selected': {'config': selected, 'iterations': n}, 'split_audit': audit,
              'train_rows': len(train), 'test_rows': len(test), 'cv_comparison': comparison.to_dict('records'),
              'test_metrics': test_metrics.to_dict('records'),
              'cv_preferred_model': comparison.sort_values('MAE_по_размерам_м').iloc[0]['Модель'],
              'source_files_unchanged': True, 'deployed_model_changed': False,
              'limitations': ['Current specification norms, not actual consumption',
                              'Reused explored CV and holdout; not independent prospective confirmation',
                              'Only 35 training and 12 test dimension tuples',
                              'No manual width threshold, construction version or fabric roll width',
                              'In-sample residuals fit sequentially within each fold; no validation targets used to fit either stage']}
    write_json('experiment.json', report)
    print('\nCV comparison\n' + comparison.round(4).to_string(index=False), flush=True)
    print('\nTest comparison\n' + test_metrics.round(4).to_string(index=False), flush=True)
    print('Preferred by CV:', report['cv_preferred_model'], flush=True)
    return report

if __name__ == '__main__':
    run_experiment()
