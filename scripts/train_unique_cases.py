"""Diagnostic experiment: hold out entire dimension combinations.

No target-based split selection. Keep conflicting observations, weight each full
configuration equally, and remove train rows related to held-out orders/projects.
The earlier temporal experiment is preserved separately.
"""
from pathlib import Path
import hashlib
import json

import joblib
import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.model_selection import GroupKFold, GroupShuffleSplit

from train_first_model import ROOT, DATA, TARGET, FEATURES, read_data, pipeline, metrics

OUT = ROOT / 'outputs/unique_cases_training'
DIMENSIONS = ['Ширина_мм', 'Глубина_мм', 'Высота_мм']
CONSTRUCTION = ['Модель', 'Тип', 'Уровень', 'КоличествоМест'] + DIMENSIONS
CASE = CONSTRUCTION + ['СемействоТкани']
RELATIONS = ['ГруппаЗаказа', 'КодСпецификации', 'project_id_raw', 'design_id_raw']


def prepare_data():
    df = read_data().sort_values('IDИзделия').reset_index(drop=True)
    # Stable lexicographic group numbering, independent of targets or row frequency.
    df['ГруппаРазмеров'] = df.groupby(DIMENSIONS, sort=True).ngroup()
    df['ГруппаВарианта'] = df.groupby(CASE, sort=True).ngroup()
    catalog = df.groupby(['ГруппаВарианта'] + CASE, sort=True).agg(
        Наблюдений=(TARGET, 'size'), РазныхНормативов=(TARGET, 'nunique'),
        НормаМин_погм=(TARGET, 'min'), НормаМакс_погм=(TARGET, 'max'),
        НормаМедиана_погм=(TARGET, 'median')).reset_index()
    catalog['РазбросНормы_погм'] = catalog['НормаМакс_погм'] - catalog['НормаМин_погм']
    dimensions = df.groupby(['ГруппаРазмеров'] + DIMENSIONS, sort=True).agg(
        Наблюдений=(TARGET, 'size'), ПолныхВариантов=('ГруппаВарианта', 'nunique')).reset_index()
    return df, catalog, dimensions


def purge_related(train, held_out):
    reasons = pd.Series('', index=train.index, dtype=str)
    for column in RELATIONS:
        values = set(held_out[column].dropna()) - {''}
        reasons.loc[train[column].isin(values)] += column + '; '
    removed = train.loc[reasons.ne('')].copy()
    removed['ПричинаИсключения'] = reasons.loc[removed.index]
    return train.loc[reasons.eq('')].copy(), removed


def check_disjoint(train, held_out):
    assert len(train) and len(held_out)
    counts = {}
    for column in ['IDИзделия', 'ГруппаРазмеров', 'ГруппаВарианта'] + RELATIONS:
        a = set(train[column].dropna()) - {''}
        b = set(held_out[column].dropna()) - {''}
        counts[column] = len(a & b)
    assert not any(counts.values()), counts
    return counts


def weights(df):
    # Every full configuration has the same total weight, even with multiple norms.
    result = 1.0 / df.groupby('ГруппаВарианта')['IDИзделия'].transform('size')
    return result * len(df) / result.sum()


def fit(estimator, df):
    model = clone(estimator)
    key = 'sample_weight' if isinstance(model, DummyRegressor) else 'model__sample_weight'
    model.fit(df[FEATURES], df[TARGET], **{key: weights(df).to_numpy()})
    return model


def score(df, prediction):
    error = pd.Series(np.abs(df[TARGET].to_numpy() - prediction), index=df.index)
    return {'MAE_по_размерам_м': float(error.groupby(df['ГруппаРазмеров']).mean().mean()),
            'MAE_по_вариантам_м': float(error.groupby(df['ГруппаВарианта']).mean().mean()),
            **metrics(df[TARGET], prediction)}


def candidates():
    result = {'Медиана': DummyRegressor(strategy='median')}
    for label, estimator in [('Ridge', Ridge(alpha=1.0)),
                             ('RandomForest', RandomForestRegressor(
                                 n_estimators=300, min_samples_leaf=3, random_state=42, n_jobs=1))]:
        for seats in [True, False]:
            result[label + (' + места' if seats else ' без мест')] = pipeline(clone(estimator), seats)
    return result


def run_experiment():
    OUT.mkdir(parents=True, exist_ok=True)
    df, catalog, dimensions = prepare_data()
    catalog.to_csv(DATA / 'francuz_unique_cases.csv', index=False, encoding='utf-8-sig')
    dimensions.to_csv(DATA / 'francuz_unique_dimensions.csv', index=False, encoding='utf-8-sig')
    conflict_ids = catalog.loc[catalog['РазныхНормативов'].gt(1), 'ГруппаВарианта']
    conflicts = df.loc[df['ГруппаВарианта'].isin(conflict_ids)]
    conflicts.to_csv(OUT / 'conflicting_norms.csv', index=False, encoding='utf-8-sig')

    # 40% of groups, not rows. Seed and fraction fixed before fitting/scoring.
    train_i, test_i = next(GroupShuffleSplit(n_splits=1, test_size=0.4, random_state=42).split(
        df, groups=df['ГруппаРазмеров']))
    train, excluded = purge_related(df.iloc[train_i], df.iloc[test_i])
    test = df.iloc[test_i].copy()
    split_audit = check_disjoint(train, test)
    assert set(train.index) | set(test.index) | set(excluded.index) == set(df.index)
    assert len(train) + len(test) + len(excluded) == len(df)

    # Select model on training groups only. Validation sizes never occur in its training fold.
    folds, fold_rows = [], []
    for fold, (a, b) in enumerate(GroupKFold(n_splits=3).split(train, groups=train['ГруппаРазмеров']), 1):
        inner_train, inner_excluded = purge_related(train.iloc[a], train.iloc[b])
        inner_valid = train.iloc[b]
        check_disjoint(inner_train, inner_valid)
        folds.append((inner_train, inner_valid))
        fold_rows.append({'Проверка': fold, 'ОбучениеСтрок': len(inner_train),
                          'ПроверкаСтрок': len(inner_valid), 'ИсключеноСвязанных': len(inner_excluded),
                          'ОбучениеРазмеров': inner_train['ГруппаРазмеров'].nunique(),
                          'ПроверкаРазмеров': inner_valid['ГруппаРазмеров'].nunique()})
    cv_rows = []
    estimators = candidates()
    for name, estimator in estimators.items():
        oof = pd.Series(np.nan, index=train.index)
        for inner_train, inner_valid in folds:
            model = fit(estimator, inner_train)
            oof.loc[inner_valid.index] = model.predict(inner_valid[FEATURES])
        assert oof.notna().all()
        cv_rows.append({'Модель': name, **score(train, oof.to_numpy())})
    cv = pd.DataFrame(cv_rows).sort_values('MAE_по_размерам_м', kind='stable').reset_index(drop=True)
    winner = str(cv.iloc[0]['Модель'])
    model = fit(estimators[winner], train)
    baseline = fit(estimators['Медиана'], train)
    prediction = model.predict(test[FEATURES])
    baseline_prediction = baseline.predict(test[FEATURES])
    assert np.isfinite(prediction).all()
    scores = pd.DataFrame([
        {'Модель': winner, **score(test, prediction)},
        {'Модель': 'Медиана', **score(test, baseline_prediction)},
    ]).drop_duplicates('Модель')
    predicted = test.copy()
    predicted['Прогноз_погм'] = prediction
    predicted['ПрогнозМедианы_погм'] = baseline_prediction
    predicted['Ошибка_погм'] = prediction - test[TARGET]
    predicted['АбсолютнаяОшибка_погм'] = predicted['Ошибка_погм'].abs()
    predicted['РазмерыБылиВОбучении'] = predicted['ГруппаРазмеров'].isin(train['ГруппаРазмеров'])
    predicted['ВнеДиапазонаОбучения'] = False
    for col in DIMENSIONS:
        predicted['ВнеДиапазонаОбучения'] |= ~predicted[col].between(train[col].min(), train[col].max())
    assert not predicted['РазмерыБылиВОбучении'].any()
    dimension_scores = predicted.groupby(['ГруппаРазмеров'] + DIMENSIONS).agg(
        Строк=('IDИзделия', 'size'), MAE_м=('АбсолютнаяОшибка_погм', 'mean'),
        МаксОшибка_м=('АбсолютнаяОшибка_погм', 'max')).reset_index()

    manifest = df[['IDИзделия', 'ГруппаРазмеров', 'ГруппаВарианта'] + DIMENSIONS].copy()
    manifest['Часть'] = 'excluded_related'
    manifest.loc[train.index, 'Часть'] = 'train'
    manifest.loc[test.index, 'Часть'] = 'test'
    manifest['ВесВОбучении'] = 0.0
    manifest.loc[train.index, 'ВесВОбучении'] = weights(train)
    total_weights = manifest.loc[train.index].groupby('ГруппаВарианта')['ВесВОбучении'].sum()
    np.testing.assert_allclose(total_weights, total_weights.iloc[0])
    for filename, frame in [('cv_metrics.csv', cv), ('cv_folds.csv', pd.DataFrame(fold_rows)),
                            ('test_metrics.csv', scores), ('test_predictions.csv', predicted),
                            ('test_dimensions.csv', dimension_scores), ('split.csv', manifest),
                            ('excluded_related.csv', excluded)]:
        frame.to_csv(OUT / filename, index=False, encoding='utf-8-sig')
    joblib.dump(model, OUT / 'model.joblib')
    np.testing.assert_allclose(joblib.load(OUT / 'model.joblib').predict(test[FEATURES]), prediction)
    summary = {
        'target': TARGET, 'selected_model': winner, 'seed': 42, 'test_fraction_of_dimension_groups': 0.4,
        'counts': {'rows': len(df), 'dimension_groups': len(dimensions),
                   'construction_groups': len(df[CONSTRUCTION].drop_duplicates()),
                   'full_configurations': len(catalog), 'conflicting_configurations': len(conflict_ids)},
        'split': {name: {'rows': len(frame), 'dimension_groups': int(frame['ГруппаРазмеров'].nunique()),
                         'full_configurations': int(frame['ГруппаВарианта'].nunique())}
                  for name, frame in [('train', train), ('test', test), ('excluded_related', excluded)]},
        'split_audit': split_audit, 'weighting': 'equal total weight per full configuration, recomputed per fit',
        'selection': 'lowest mean per-dimension MAE on grouped 3-fold CV within training only',
        'input_columns': FEATURES, 'dimension_key': DIMENSIONS, 'configuration_key': CASE,
        'cv_metrics': cv.to_dict(orient='records'), 'test_metrics': scores.to_dict(orient='records'),
        'test_max_absolute_error_m': float(predicted['АбсолютнаяОшибка_погм'].max()),
        'test_rows_outside_training_dimension_ranges': int(predicted['ВнеДиапазонаОбучения'].sum()),
        'data_sha256': hashlib.sha256((DATA / 'francuz_clean.csv').read_bytes()).hexdigest(),
        'limitations': ['Diagnostic re-split of previously explored data, not a new independent external test',
                        'Current specification norms, not actual consumption or historical versions',
                        'Only exact dimension tuples held out; individual width/depth values may be familiar',
                        'Only 31 dimension groups; split results may vary; no seed selection by accuracy',
                        'Five full configurations have different norms; all observations retained'],
    }
    (OUT / 'experiment.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    return {'catalog': catalog, 'dimensions': dimensions, 'cv': cv, 'test': scores,
            'predictions': predicted, 'report': summary, 'model': model}


if __name__ == '__main__':
    result = run_experiment()
    print(json.dumps(result['report']['split'], ensure_ascii=False))
    print(result['cv'].round(4).to_string(index=False))
    print(result['test'].round(4).to_string(index=False))
