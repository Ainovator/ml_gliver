"""CatBoost comparison using the frozen three-year split and purged CV folds.

No network, no changes to the deployed Ridge model. Hyperparameters selected
only by grouped training CV; the reused holdout is a diagnostic comparison.
"""
from pathlib import Path
import hashlib
import json
import itertools

import catboost
from catboost import CatBoostRegressor
import joblib
import numpy as np
import pandas as pd

from train_three_years import read_data, TARGET, FEATURES, CATEGORICAL, DIMENSIONS
from train_unique_cases import check_disjoint, weights, score

ROOT = Path(__file__).resolve().parents[1]
PREVIOUS = ROOT / 'outputs/three_year_training'
OUT = ROOT / 'outputs/catboost_training'
CHECKPOINTS = [200, 600]


def csv(frame, name):
    frame.to_csv(OUT / name, index=False, encoding='utf-8-sig')


def columns(seats):
    return DIMENSIONS + (['КоличествоМест'] if seats else []) + CATEGORICAL


def estimator(config, iterations):
    return CatBoostRegressor(
        iterations=iterations, depth=config['depth'],
        l2_leaf_reg=config['l2_leaf_reg'], learning_rate=0.05,
        loss_function='RMSE', cat_features=CATEGORICAL,
        random_seed=42, thread_count=4, verbose=False,
        allow_writing_files=False, task_type='CPU',
    )


def fit(config, frame, iterations):
    sample_weights = weights(frame)
    totals = sample_weights.groupby(frame['ГруппаВарианта']).sum()
    np.testing.assert_allclose(totals, totals.iloc[0])
    model = estimator(config, iterations)
    model.fit(frame[columns(config['seats'])], frame[TARGET],
              sample_weight=sample_weights.to_numpy())
    return model


def extended_score(frame, prediction):
    errors = np.asarray(prediction) - frame[TARGET].to_numpy()
    assert np.isfinite(errors).all()
    return {**score(frame, prediction),
            'MAPE_%': float(np.mean(np.abs(errors) / frame[TARGET].to_numpy()) * 100),
            'МаксОшибка_м': float(np.max(np.abs(errors))),
            'ДоляЗанижений_%': float(np.mean(errors < 0) * 100),
            'СредняяНедооценка_м': float(np.maximum(-errors, 0).mean()),
            'СредняяПереоценка_м': float(np.maximum(errors, 0).mean()),
            'ОшибокБольше0.5м': int(np.sum(np.abs(errors) > 0.5))}


def run_experiment():
    OUT.mkdir(parents=True, exist_ok=True)
    source_lock = json.loads((PREVIOUS / 'split_lock.json').read_text(encoding='utf-8'))
    digest = hashlib.sha256((ROOT / 'data/francuz_three_years/francuz_clean.csv').read_bytes()).hexdigest()
    assert digest == source_lock['data_sha256'], 'Source data changed'
    data = read_data()
    train = data.loc[data['IDИзделия'].isin(source_lock['train_ids'])].copy()
    test = data.loc[data['IDИзделия'].isin(source_lock['test_ids'])].copy()
    assert set(train['IDИзделия']) == set(source_lock['train_ids'])
    assert set(test['IDИзделия']) == set(source_lock['test_ids'])
    audit = check_disjoint(train, test)
    fold_manifest = pd.read_csv(PREVIOUS / 'cv_split.csv', encoding='utf-8-sig')
    folds = []
    validation_ids = []
    for fold_id, manifest in fold_manifest.groupby('Проверка', sort=True):
        a = train.loc[train['IDИзделия'].isin(manifest.loc[manifest['Часть'].eq('train'), 'IDИзделия'])]
        b = train.loc[train['IDИзделия'].isin(manifest.loc[manifest['Часть'].eq('validation'), 'IDИзделия'])]
        check_disjoint(a, b)
        folds.append((int(fold_id), a, b))
        validation_ids.extend(b['IDИзделия'])
    assert len(validation_ids) == len(set(validation_ids)) == len(train)
    assert set(validation_ids) == set(train['IDИзделия'])
    configs = [dict(depth=d, l2_leaf_reg=l2, seats=seats)
               for d, l2, seats in itertools.product([2, 4, 6], [3, 10], [True, False])]
    plan = {'data_sha256': digest, 'split_sha256': hashlib.sha256((PREVIOUS / 'split_lock.json').read_bytes()).hexdigest(),
            'folds_sha256': hashlib.sha256((PREVIOUS / 'cv_split.csv').read_bytes()).hexdigest(),
            'configs': configs, 'iterations': CHECKPOINTS, 'learning_rate': 0.05,
            'loss_function': 'RMSE', 'selection': 'lowest grouped OOF mean-per-dimension MAE',
            'sample_weight': 'equal total weight per full configuration, recomputed per fit',
            'catboost_version': catboost.__version__, 'random_seed': 42,
            'train_ids': source_lock['train_ids'], 'test_ids': source_lock['test_ids']}
    plan_file = OUT / 'plan.json'
    if plan_file.exists():
        assert json.loads(plan_file.read_text(encoding='utf-8')) == plan, 'Use a new experiment directory'
    else:
        plan_file.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding='utf-8')
    cv_rows, all_predictions, fold_rows = [], [], []
    for i, config in enumerate(configs, 1):
        predictions = {n: pd.Series(np.nan, index=train.index) for n in CHECKPOINTS}
        for fold_id, a, b in folds:
            model = fit(config, a, max(CHECKPOINTS))
            for n in CHECKPOINTS:
                p = model.predict(b[columns(config['seats'])], ntree_end=n)
                predictions[n].loc[b.index] = p
                fold_rows.append({**config, 'iterations': n, 'fold': fold_id, **extended_score(b, p)})
        for n in CHECKPOINTS:
            p = predictions[n]
            assert p.notna().all()
            name = f"CatBoost d={config['depth']} l2={config['l2_leaf_reg']} seats={config['seats']} trees={n}"
            cv_rows.append({'Модель': name, **config, 'iterations': n, **extended_score(train, p.to_numpy())})
            frame = train[['IDИзделия', 'ГруппаРазмеров', TARGET]].copy()
            frame['Модель'] = name
            frame['Прогноз_погм'] = p
            all_predictions.append(frame)
        print(f"CV {i}/{len(configs)}: {config}", flush=True)
    cv = pd.DataFrame(cv_rows).sort_values('MAE_по_размерам_м', kind='stable').reset_index(drop=True)
    best = cv.iloc[0]
    selected = {'depth': int(best['depth']), 'l2_leaf_reg': int(best['l2_leaf_reg']), 'seats': bool(best['seats'])}
    iterations = int(best['iterations'])
    # Freeze choice before evaluating the heldout test.
    selection = {'config': selected, 'iterations': iterations, 'cv_MAE_per_dimension': float(best['MAE_по_размерам_м'])}
    (OUT / 'selection.json').write_text(json.dumps(selection, indent=2), encoding='utf-8')
    csv(cv, 'cv_metrics.csv')
    csv(pd.DataFrame(fold_rows), 'cv_fold_metrics.csv')
    csv(pd.concat(all_predictions, ignore_index=True), 'cv_predictions.csv')
    model = fit(selected, train, iterations)
    model.save_model(str(OUT / 'model.cbm'))
    prediction = model.predict(test[columns(selected['seats'])])
    restored = CatBoostRegressor()
    restored.load_model(str(OUT / 'model.cbm'))
    np.testing.assert_allclose(prediction, restored.predict(test[columns(selected['seats'])]), atol=1e-12)
    ridge = joblib.load(PREVIOUS / 'model.joblib')
    ridge_prediction = ridge.predict(test[FEATURES])
    saved = pd.read_csv(PREVIOUS / 'test_predictions.csv', encoding='utf-8-sig').set_index('IDИзделия')
    np.testing.assert_allclose(ridge_prediction, saved.loc[test['IDИзделия'], 'Прогноз_погм'], atol=1e-10)
    metrics = pd.DataFrame([{'Модель': name, **extended_score(test, p)}
                            for name, p in [('Ridge', ridge_prediction), ('CatBoost', prediction)]])
    predicted = test.copy()
    predicted['ПрогнозCatBoost_погм'] = prediction
    predicted['ПрогнозRidge_погм'] = ridge_prediction
    predicted['ОшибкаCatBoost_погм'] = prediction - test[TARGET].to_numpy()
    predicted['АбсолютнаяОшибкаCatBoost_погм'] = np.abs(prediction - test[TARGET].to_numpy())
    predicted['АбсолютнаяОшибкаRidge_погм'] = np.abs(ridge_prediction - test[TARGET].to_numpy())
    predicted['УлучшениеCatBoost_м'] = predicted['АбсолютнаяОшибкаRidge_погм'] - predicted['АбсолютнаяОшибкаCatBoost_погм']
    dimension_rows = []
    for key, group in predicted.groupby(DIMENSIONS):
        for name in ['Ridge', 'CatBoost']:
            dimension_rows.append(dict(zip(DIMENSIONS, key)) | {'Модель': name, 'Строк': len(group),
                                  **extended_score(group, group[f'Прогноз{name}_погм'].to_numpy())})
    bands = {'Ширина <= 2050': test['Ширина_мм'].le(2050),
             'Ширина > 2050': test['Ширина_мм'].gt(2050),
             'Ширина 1950–2150': test['Ширина_мм'].between(1950, 2150)}
    band_rows = []
    for band, mask in bands.items():
        for name, p in [('Ridge', ridge_prediction), ('CatBoost', prediction)]:
            frame = test.loc[mask]
            band_rows.append({'Диапазон': band, 'Модель': name, 'Строк': len(frame),
                              'Габаритов': frame['ГруппаРазмеров'].nunique(),
                              **(extended_score(frame, p[mask.to_numpy()]) if len(frame) else {})})
    support = pd.concat([train.assign(Часть='train'), test.assign(Часть='test')]).groupby(
        ['Часть', 'Ширина_мм']).agg(Строк=('IDИзделия', 'size'), Габаритов=('ГруппаРазмеров', 'nunique'),
                                  НормаМин=(TARGET, 'min'), НормаМакс=(TARGET, 'max')).reset_index()
    for name, frame in [('test_metrics.csv', metrics), ('test_predictions.csv', predicted),
                        ('test_dimensions.csv', pd.DataFrame(dimension_rows)), ('test_width_bands.csv', pd.DataFrame(band_rows)),
                        ('width_support.csv', support), ('largest_errors.csv', predicted.nlargest(10, 'АбсолютнаяОшибкаCatBoost_погм'))]:
        csv(frame, name)
    importance = pd.DataFrame({'Признак': columns(selected['seats']), 'Важность_%': model.feature_importances_})
    csv(importance.sort_values('Важность_%', ascending=False), 'feature_importance.csv')
    old_cv = pd.read_csv(PREVIOUS / 'cv_metrics.csv', encoding='utf-8-sig')
    ridge_cv = float(old_cv.loc[old_cv['Модель'].eq('Ridge без мест'), 'MAE_по_размерам_м'].iloc[0])
    report = {'selected_catboost': selection, 'features': columns(selected['seats']), 'split_audit': audit,
              'train_rows': len(train), 'test_rows': len(test), 'train_dimensions': train['ГруппаРазмеров'].nunique(),
              'test_dimensions': test['ГруппаРазмеров'].nunique(), 'cv_ridge_MAE_per_dimension': ridge_cv,
              'cv_preferred_model': 'CatBoost' if best['MAE_по_размерам_м'] < ridge_cv else 'Ridge',
              'test_metrics': metrics.to_dict('records'), 'width_bands': band_rows,
              'target': TARGET, 'site_model_changed': False,
              'limitations': ['Reused previously explored holdout; diagnostic, not new independent confirmation',
                              'Current specification norms, not actual consumption',
                              'Only 12 heldout dimension tuples; no manual 2050 threshold in model',
                              'No asymmetric loss; both error directions penalized equally',
                              'No historical construction version or fabric roll width feature']}
    (OUT / 'experiment.json').write_text(json.dumps(report, ensure_ascii=False, indent=2, default=int), encoding='utf-8')
    print(metrics.round(4).to_string(index=False), flush=True)
    print('CV preferred:', report['cv_preferred_model'], flush=True)
    return report


if __name__ == '__main__':
    run_experiment()
