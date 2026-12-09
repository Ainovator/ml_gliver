"""Three-year experiment with a saved, disjoint test set of dimension groups.

Fixed models and split; selection uses only grouped CV within the training set.
All target values are current specification norms, not actual material consumption.
"""
from pathlib import Path
import hashlib
import json

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.base import clone
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.model_selection import GroupKFold, GroupShuffleSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from train_unique_cases import DIMENSIONS, CASE, RELATIONS, purge_related, check_disjoint, weights, score

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data/francuz_three_years'
OUT = ROOT / 'outputs/three_year_training'
TARGET = 'РасходПоСпецификации_погм'
NUMERIC = DIMENSIONS + ['КоличествоМест']
CATEGORICAL = ['Уровень', 'СемействоТкани']
FEATURES = NUMERIC + CATEGORICAL
SEED = 42
TEST_FRACTION = 0.25
CV_FOLDS = 4


def read_data():
    df = pd.read_csv(DATA / 'francuz_clean.csv', encoding='utf-8-sig',
                     dtype={c: str for c in ['IDИзделия', 'КодТкани', 'Цвет', 'ГруппаЗаказа', 'КодСпецификации']},
                     parse_dates=['ДатаЗавершения']).sort_values('IDИзделия').reset_index(drop=True)
    assert df['IDИзделия'].is_unique
    assert not df[FEATURES + [TARGET, 'КодТкани', 'ОбивочнаяТкань']].isna().any().any()
    assert df[NUMERIC + [TARGET]].gt(0).all().all()
    assert not (df['Ширина_мм'].ge(1000) & df[TARGET].le(2)).any()
    source = json.loads((DATA / 'source/response.json').read_text(encoding='utf-8'))
    raw = pd.DataFrame(source['rows'], columns=source['columns'])
    raw['IDИзделия'] = raw.order_date + '|' + raw.order_number + '|' + raw.product_line.astype(str)
    lookup = raw.loc[raw['IDИзделия'].isin(df['IDИзделия']), ['IDИзделия', 'project_id_raw', 'design_id_raw']]
    df = df.merge(lookup, on='IDИзделия', how='left', validate='one_to_one')
    df['ГруппаРазмеров'] = df.groupby(DIMENSIONS, sort=True).ngroup()
    df['ГруппаВарианта'] = df.groupby(CASE, sort=True).ngroup()
    return df


def candidates():
    result = {'Медиана': DummyRegressor(strategy='median')}
    for label, estimator in [('Ridge', Ridge(alpha=1.0)),
                             ('RandomForest', RandomForestRegressor(
                                 n_estimators=300, min_samples_leaf=3, random_state=SEED, n_jobs=1))]:
        for seats in [True, False]:
            numeric = NUMERIC if seats else DIMENSIONS
            preprocess = ColumnTransformer([
                ('numbers', StandardScaler(), numeric),
                ('categories', OneHotEncoder(handle_unknown='ignore', sparse_output=False), CATEGORICAL),
            ], remainder='drop')
            name = label + (' + места' if seats else ' без мест')
            result[name] = Pipeline([('preprocessing', preprocess), ('model', clone(estimator))])
    return result


def fit(estimator, df):
    model = clone(estimator)
    key = 'sample_weight' if isinstance(model, DummyRegressor) else 'model__sample_weight'
    model.fit(df[FEATURES], df[TARGET], **{key: weights(df).to_numpy()})
    return model


def save_csv(frame, filename):
    frame.to_csv(OUT / filename, index=False, encoding='utf-8-sig')


def run_experiment():
    OUT.mkdir(parents=True, exist_ok=True)
    df = read_data()
    train_i, test_i = next(GroupShuffleSplit(n_splits=1, test_size=TEST_FRACTION, random_state=SEED).split(
        df, groups=df['ГруппаРазмеров']))
    train, excluded = purge_related(df.iloc[train_i], df.iloc[test_i])
    test = df.iloc[test_i].copy()
    audit = check_disjoint(train, test)
    assert len(train) + len(test) + len(excluded) == len(df)
    assert set(train.index) | set(test.index) | set(excluded.index) == set(df.index)
    fingerprint = hashlib.sha256((DATA / 'francuz_clean.csv').read_bytes()).hexdigest()
    lock = {'data_sha256': fingerprint, 'random_state': SEED, 'test_fraction_of_groups': TEST_FRACTION,
            'group_columns': DIMENSIONS, 'cv_folds': CV_FOLDS,
            'candidate_parameters': {'Ridge': {'alpha': 1.0}, 'RandomForest': {
                'n_estimators': 300, 'min_samples_leaf': 3, 'random_state': SEED, 'n_jobs': 1}},
            'train_ids': train['IDИзделия'].tolist(), 'test_ids': test['IDИзделия'].tolist(),
            'excluded_ids': excluded['IDИзделия'].tolist()}
    lock_path = OUT / 'split_lock.json'
    if lock_path.exists():
        assert json.loads(lock_path.read_text(encoding='utf-8')) == lock, 'Data or split changed: create a new experiment'
    else:
        lock_path.write_text(json.dumps(lock, ensure_ascii=False, indent=2), encoding='utf-8')

    # Freeze and export actual train/test CSVs BEFORE fitting any model.
    save_csv(train, 'train.csv')
    save_csv(test, 'test.csv')
    save_csv(excluded, 'excluded_related.csv')
    manifest = df[['IDИзделия', 'ГруппаРазмеров', 'ГруппаВарианта'] + DIMENSIONS].copy()
    manifest['Часть'] = 'excluded_related'
    manifest.loc[train.index, 'Часть'] = 'train'
    manifest.loc[test.index, 'Часть'] = 'test'
    manifest['ВесВОбучении'] = 0.0
    manifest.loc[train.index, 'ВесВОбучении'] = weights(train)
    totals = manifest.loc[train.index].groupby('ГруппаВарианта')['ВесВОбучении'].sum()
    np.testing.assert_allclose(totals, totals.iloc[0])
    save_csv(manifest, 'split.csv')

    folds, fold_stats, fold_ids = [], [], []
    for fold, (a, b) in enumerate(GroupKFold(n_splits=CV_FOLDS).split(train, groups=train['ГруппаРазмеров']), 1):
        inner_train, inner_excluded = purge_related(train.iloc[a], train.iloc[b])
        inner_valid = train.iloc[b]
        check_disjoint(inner_train, inner_valid)
        folds.append((inner_train, inner_valid))
        fold_stats.append({'Проверка': fold, 'ОбучениеСтрок': len(inner_train),
                           'ПроверкаСтрок': len(inner_valid), 'ИсключеноСвязанных': len(inner_excluded),
                           'ОбучениеРазмеров': inner_train['ГруппаРазмеров'].nunique(),
                           'ПроверкаРазмеров': inner_valid['ГруппаРазмеров'].nunique()})
        for part, frame in [('train', inner_train), ('validation', inner_valid), ('excluded', inner_excluded)]:
            fold_ids.extend({'Проверка': fold, 'Часть': part, 'IDИзделия': sid} for sid in frame['IDИзделия'])
    estimators = candidates()
    cv_rows, cv_predictions = [], []
    for name, estimator in estimators.items():
        oof = pd.Series(np.nan, index=train.index)
        for inner_train, inner_valid in folds:
            fitted = fit(estimator, inner_train)
            oof.loc[inner_valid.index] = fitted.predict(inner_valid[FEATURES])
        assert oof.notna().all()
        cv_rows.append({'Модель': name, **score(train, oof.to_numpy())})
        pred = train[['IDИзделия', 'ГруппаРазмеров', TARGET]].copy()
        pred['Модель'] = name
        pred['Прогноз_погм'] = oof
        cv_predictions.append(pred)
    cv = pd.DataFrame(cv_rows).sort_values('MAE_по_размерам_м', kind='stable').reset_index(drop=True)
    winner = str(cv.iloc[0]['Модель'])
    model = fit(estimators[winner], train)
    baseline = fit(estimators['Медиана'], train)
    # Test targets have no role in selecting, tuning or fitting the winner.
    prediction = model.predict(test[FEATURES])
    baseline_prediction = baseline.predict(test[FEATURES])
    assert np.isfinite(prediction).all() and (prediction > 0).all()
    scores = pd.DataFrame([
        {'Модель': winner, **score(test, prediction)},
        {'Модель': 'Медиана', **score(test, baseline_prediction)},
    ]).drop_duplicates('Модель')
    predicted = test.copy()
    predicted['Прогноз_погм'] = prediction
    predicted['ПрогнозМедианы_погм'] = baseline_prediction
    predicted['Ошибка_погм'] = prediction - test[TARGET]
    predicted['АбсолютнаяОшибка_погм'] = predicted['Ошибка_погм'].abs()
    predicted['НовоеСемействоТкани'] = ~predicted['СемействоТкани'].isin(train['СемействоТкани'])
    predicted['ВнеДиапазонаОбучения'] = False
    for column in DIMENSIONS:
        predicted['ВнеДиапазонаОбучения'] |= ~predicted[column].between(train[column].min(), train[column].max())
    dimension_scores = predicted.groupby(['ГруппаРазмеров'] + DIMENSIONS).agg(
        Строк=('IDИзделия', 'size'), MAE_м=('АбсолютнаяОшибка_погм', 'mean'),
        МаксОшибка_м=('АбсолютнаяОшибка_погм', 'max')).reset_index()
    groups = []
    for column in ['Уровень', 'КоличествоМест', 'Высота_мм', 'НовоеСемействоТкани', 'ВнеДиапазонаОбучения']:
        for value, group in predicted.groupby(column):
            groups.append({'Признак': column, 'Значение': str(value), 'Строк': len(group),
                           **score(group, group['Прогноз_погм'].to_numpy()),
                           'МаксОшибка_м': float(group['АбсолютнаяОшибка_погм'].max())})
    for filename, frame in [('cv_metrics.csv', cv), ('cv_folds.csv', pd.DataFrame(fold_stats)),
                            ('cv_split.csv', pd.DataFrame(fold_ids)), ('cv_predictions.csv', pd.concat(cv_predictions)),
                            ('test_metrics.csv', scores), ('test_predictions.csv', predicted),
                            ('largest_errors.csv', predicted.nlargest(10, 'АбсолютнаяОшибка_погм')),
                            ('test_dimensions.csv', dimension_scores), ('test_groups.csv', pd.DataFrame(groups))]:
        save_csv(frame, filename)
    joblib.dump(model, OUT / 'model.joblib')
    np.testing.assert_allclose(joblib.load(OUT / 'model.joblib').predict(test[FEATURES]), prediction)
    used = (DIMENSIONS if winner.endswith('без мест') else NUMERIC) + CATEGORICAL
    if winner == 'Медиана':
        used = []
    confirmed_id = '2025-12-15T08:56:27|000000017904|1'
    confirmed_part = str(manifest.loc[manifest['IDИзделия'].eq(confirmed_id), 'Часть'].iloc[0])
    report = {
        'target': TARGET, 'selected_model': winner, 'input_columns': FEATURES,
        'features_used_by_selected_model': used, 'seed': SEED,
        'test_fraction_of_dimension_groups': TEST_FRACTION, 'cv_folds': CV_FOLDS,
        'split': {name: {'rows': len(frame), 'dimension_groups': int(frame['ГруппаРазмеров'].nunique()),
                         'full_configurations': int(frame['ГруппаВарианта'].nunique())}
                  for name, frame in [('train', train), ('test', test), ('excluded_related', excluded)]},
        'split_audit': audit, 'selection': 'lowest grouped out-of-fold mean-per-dimension MAE on training only',
        'weighting': 'equal total weight per full configuration, recomputed per fit',
        'cv_metrics': cv.to_dict(orient='records'), 'test_metrics': scores.to_dict(orient='records'),
        'test_max_absolute_error_m': float(predicted['АбсолютнаяОшибка_погм'].max()),
        'test_errors_above_half_metre': int(predicted['АбсолютнаяОшибка_погм'].gt(0.5).sum()),
        'test_errors_above_one_metre': int(predicted['АбсолютнаяОшибка_погм'].gt(1).sum()),
        'test_unseen_fabric_rows': int(predicted['НовоеСемействоТкани'].sum()),
        'train_numeric_ranges': train[NUMERIC].agg(['min', 'max']).to_dict(),
        'train_height_counts': {str(k): int(v) for k, v in train['Высота_мм'].value_counts().items()},
        'test_height_counts': {str(k): int(v) for k, v in test['Высота_мм'].value_counts().items()},
        'confirmed_2000mm_sofa_partition': confirmed_part,
        'data_sha256': fingerprint,
        'versions': {'pandas': pd.__version__, 'numpy': np.__version__, 'scikit-learn': sklearn.__version__},
        'limitations': ['Current specification norm, not actual or guaranteed historical consumption',
                        'Diagnostic experiment on already explored data; not a new external prospective test',
                        'Only exact dimension tuples held out; individual width/depth values may be familiar',
                        'Fabric-family spelling aliases are not fully reconciled',
                        'Historical construction versions and changes in norms are not modelled',
                        '47 dimension groups; test uncertainty is driven by groups, not 472 independent designs'],
    }
    (OUT / 'experiment.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return {'cv': cv, 'test': scores, 'predictions': predicted, 'report': report, 'model': model}


if __name__ == '__main__':
    result = run_experiment()
    print(json.dumps(result['report']['split'], ensure_ascii=False))
    print(result['cv'].round(4).to_string(index=False))
    print(result['test'].round(4).to_string(index=False))
    print('Maximum error:', result['report']['test_max_absolute_error_m'])
