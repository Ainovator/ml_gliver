"""Small reproducible experiment on specification norms, not actual consumption.

Run directly or call run_experiment() from the notebook. No network access.
Candidate parameters and date boundaries are fixed before evaluating the test set.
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
from sklearn.metrics import mean_absolute_error, root_mean_squared_error
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data/francuz_year'
OUT = ROOT / 'outputs/first_training'
TARGET = 'РасходПоСпецификации_погм'
NUMERIC = ['Ширина_мм', 'Глубина_мм', 'КоличествоМест']
CATEGORICAL = ['Уровень', 'СемействоТкани']
FEATURES = NUMERIC + CATEGORICAL
VALID_FROM = pd.Timestamp('2026-07-01')
TEST_FROM = pd.Timestamp('2026-10-01')


def pipeline(estimator, with_seats=True):
    numeric = NUMERIC if with_seats else NUMERIC[:-1]
    preprocessing = ColumnTransformer([
        ('sizes', StandardScaler(), numeric),
        ('categories', OneHotEncoder(handle_unknown='ignore', sparse_output=False), CATEGORICAL),
    ], remainder='drop')
    return Pipeline([('preprocessing', preprocessing), ('model', estimator)])


def metrics(actual, predicted):
    errors = np.abs(np.asarray(actual) - np.asarray(predicted))
    return {'MAE_м': float(mean_absolute_error(actual, predicted)),
            'RMSE_м': float(root_mean_squared_error(actual, predicted)),
            'В_пределах_0.5м_%': float(100 * np.mean(errors <= 0.5))}


def read_data():
    df = pd.read_csv(DATA / 'francuz_clean.csv', encoding='utf-8-sig',
                     dtype={c: str for c in ['IDИзделия', 'КодТкани', 'Цвет',
                                             'ГруппаЗаказа', 'КодСпецификации']},
                     parse_dates=['ДатаЗавершения'])
    assert df['IDИзделия'].is_unique
    assert not df[FEATURES + [TARGET]].isna().any().any()
    assert df[NUMERIC + [TARGET]].gt(0).all().all()
    assert df['Тип'].eq('Диван прямой').all() and df['Модель'].eq('ДеФранс').all()
    # Height is constant here: do not claim a learned effect for other heights.
    assert df['Высота_мм'].eq(850).all()
    source = json.loads((DATA / 'source/response.json').read_text(encoding='utf-8'))
    raw = pd.DataFrame(source['rows'], columns=source['columns'])
    raw['IDИзделия'] = raw.order_date + '|' + raw.order_number + '|' + raw.product_line.astype(str)
    lookup = raw.drop_duplicates('IDИзделия').set_index('IDИзделия')
    return df.join(lookup[['project_id_raw', 'design_id_raw']], on='IDИзделия', validate='one_to_one')


def check_split(left, right):
    assert len(left) and len(right)
    assert left['ДатаЗавершения'].max() < right['ДатаЗавершения'].min()
    result = {}
    for column in ['IDИзделия', 'ГруппаЗаказа', 'КодСпецификации', 'project_id_raw', 'design_id_raw']:
        a = set(left[column].dropna()) - {''}
        b = set(right[column].dropna()) - {''}
        result[column] = len(a & b)
    assert not any(result.values()), f'Related products cross date boundary: {result}'
    return result


def run_experiment():
    OUT.mkdir(parents=True, exist_ok=True)
    df = read_data().sort_values(['ДатаЗавершения', 'IDИзделия']).reset_index(drop=True)
    train = df.loc[df['ДатаЗавершения'] < VALID_FROM]
    valid = df.loc[df['ДатаЗавершения'].between(VALID_FROM, TEST_FROM, inclusive='left')]
    development = df.loc[df['ДатаЗавершения'] < TEST_FROM]
    test = df.loc[df['ДатаЗавершения'] >= TEST_FROM]
    split_audit = {'train_validation': check_split(train, valid),
                   'development_test': check_split(development, test)}

    baseline_name = 'Медиана'
    candidates = {baseline_name: DummyRegressor(strategy='median')}
    for label, estimator in [('Ridge', Ridge(alpha=1.0)),
                             ('RandomForest', RandomForestRegressor(
                                 n_estimators=300, min_samples_leaf=3, random_state=42, n_jobs=1))]:
        for with_seats in [True, False]:
            name = label + (' + места' if with_seats else ' без мест')
            candidates[name] = pipeline(clone(estimator), with_seats)

    validation_rows = []
    for name, candidate in candidates.items():
        candidate.fit(train[FEATURES], train[TARGET])
        prediction = candidate.predict(valid[FEATURES])
        validation_rows.append({'Модель': name, **metrics(valid[TARGET], prediction)})
    validation = pd.DataFrame(validation_rows).sort_values('MAE_м', kind='stable').reset_index(drop=True)
    selected_name = str(validation.iloc[0]['Модель'])
    # Select only using July–September validation; then refit on all pre-October rows.
    selected = clone(candidates[selected_name]).fit(development[FEATURES], development[TARGET])
    used_features = (NUMERIC[:-1] if selected_name.endswith('без мест') else NUMERIC) + CATEGORICAL
    if selected_name == baseline_name:
        used_features = []
    baseline = clone(candidates[baseline_name]).fit(development[FEATURES], development[TARGET])
    prediction = selected.predict(test[FEATURES])
    baseline_prediction = baseline.predict(test[FEATURES])
    assert np.isfinite(prediction).all() and (prediction > 0).all()
    scores = pd.DataFrame([
        {'Модель': selected_name, **metrics(test[TARGET], prediction)},
        {'Модель': baseline_name, **metrics(test[TARGET], baseline_prediction)},
    ]).drop_duplicates('Модель')

    predictions = test.drop(columns=['project_id_raw', 'design_id_raw']).copy()
    predictions['Прогноз_погм'] = prediction
    predictions['ПрогнозМедианы_погм'] = baseline_prediction
    predictions['Ошибка_погм'] = prediction - test[TARGET]
    predictions['АбсолютнаяОшибка_погм'] = predictions['Ошибка_погм'].abs()
    # Repeated configurations are possible even when orders/specifications are disjoint.
    seen = set(development[used_features].itertuples(index=False, name=None)) if used_features else {()}
    predictions['КонфигурацияБылаВОбучении'] = [
        row in seen for row in test[used_features].itertuples(index=False, name=None)] if used_features else True
    unseen_fabric = ~test['СемействоТкани'].isin(development['СемействоТкани'])
    predictions['НовоеСемействоТкани'] = unseen_fabric
    groups = []
    for column in ['Уровень', 'КоличествоМест', 'КонфигурацияБылаВОбучении', 'НовоеСемействоТкани']:
        for value, group in predictions.groupby(column):
            groups.append({'Признак': column, 'Значение': str(value), 'Строк': len(group),
                           **metrics(group[TARGET], group['Прогноз_погм']),
                           'МаксОшибка_м': float(group['АбсолютнаяОшибка_погм'].max())})

    split = df[['IDИзделия', 'ДатаЗавершения', 'ГруппаЗаказа', 'КодСпецификации']].copy()
    split['Часть'] = np.where(df['ДатаЗавершения'] < VALID_FROM, 'train',
                             np.where(df['ДатаЗавершения'] < TEST_FROM, 'validation', 'test'))
    for filename, frame in [('validation_metrics.csv', validation), ('test_metrics.csv', scores),
                            ('test_predictions.csv', predictions), ('split.csv', split),
                            ('test_groups.csv', pd.DataFrame(groups))]:
        frame.to_csv(OUT / filename, index=False, encoding='utf-8-sig')
    joblib.dump(selected, OUT / 'model.joblib')
    np.testing.assert_allclose(joblib.load(OUT / 'model.joblib').predict(test[FEATURES]), prediction)

    report = {
        'target': TARGET, 'selected_model': selected_name,
        'input_columns': FEATURES, 'features_used_by_selected_model': used_features,
        'selection': 'lowest validation MAE, then refit on train + validation; test used only for evaluation',
        'validation_from': str(VALID_FROM.date()), 'test_from': str(TEST_FROM.date()),
        'rows': {'train': len(train), 'validation': len(valid), 'final_train': len(development), 'test': len(test)},
        'split_audit': split_audit,
        'test_configurations_seen_in_training': int(predictions['КонфигурацияБылаВОбучении'].sum()),
        'test_rows_with_unseen_fabric_family': int(unseen_fabric.sum()),
        'seats_counts': {str(k): int(v) for k, v in df['КоличествоМест'].value_counts().sort_index().items()},
        'test_seats_counts': {str(k): int(v) for k, v in test['КоличествоМест'].value_counts().sort_index().items()},
        'validation_metrics': validation.to_dict(orient='records'),
        'test_metrics': scores.to_dict(orient='records'),
        'train_numeric_ranges': development[NUMERIC].agg(['min', 'max']).to_dict(),
        'constant_height_mm': 850,
        'data_sha256': hashlib.sha256((DATA / 'francuz_clean.csv').read_bytes()).hexdigest(),
        'versions': {'pandas': pd.__version__, 'numpy': np.__version__, 'scikit-learn': sklearn.__version__},
        'limitations': ['Current specification norm, not actual or guaranteed historical consumption',
                        'Small temporal test; repeated configurations are retained and flagged',
                        'Only straight DeFrance sofas, comfort/premium, height 850 mm',
                        'No roll width, cutting layout or historical specification snapshot'],
    }
    (OUT / 'experiment.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return {'validation': validation, 'test': scores, 'predictions': predictions,
            'model': selected, 'report': report}


if __name__ == '__main__':
    result = run_experiment()
    print('Validation:')
    print(result['validation'].round(4).to_string(index=False))
    print('Test:')
    print(result['test'].round(4).to_string(index=False))
    print('Rows:', result['report']['rows'])
