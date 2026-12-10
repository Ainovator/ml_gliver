"""Train a separate model only on the strict drawing dataset, with grouped evaluation."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.base import clone
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import GroupKFold, GroupShuffleSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, PolynomialFeatures, StandardScaler

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'outputs/drawing_model'
FEATURES = ['width_mm', 'depth_mm', 'form_code', 'style']


def leakage_groups(rows):
    """Connected components: shared source file OR same shape/dimensions stay together."""
    parents = list(range(len(rows)))
    def find(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]; i = parents[i]
        return i
    keys = {}
    for i, row in enumerate(rows):
        identities = [('source',s['sha256']) for s in row['sources']]
        identities.append(('configuration',row['form_code'],row['width_mm'],row['depth_mm']))
        for key in identities:
            if key in keys: parents[find(i)] = find(keys[key])
            else: keys[key] = i
    return np.array([find(i) for i in range(len(rows))])


def metrics(actual, predicted):
    return dict(n=len(actual), mae_m=float(mean_absolute_error(actual,predicted)),
                rmse_m=float(np.sqrt(mean_squared_error(actual,predicted))),
                r2=float(r2_score(actual,predicted)) if len(actual)>1 else None,
                max_error_m=float(np.max(np.abs(actual-predicted))))


def known_categories(frame, train, test):
    return np.array([i for i in test if all(frame.iloc[i][k] in set(frame.iloc[train][k])
                                          for k in ('form_code','style'))], dtype=int)


def train():
    data = json.loads((ROOT/'data/yandex_drawings/verified/dataset.json').read_text(encoding='utf-8'))
    rows = data['rows']; frame = pd.DataFrame([{k:r[k] for k in FEATURES} for r in rows])
    target = np.array([r['usage_m'] for r in rows]); groups = leakage_groups(rows)
    if len(rows)<20 or len(set(groups))<8: raise ValueError('Недостаточно независимых данных для обучения и проверки')
    # Select a split on features/group structure only, never on targets or test scores.
    splits = []
    for seed in range(100):
        tr,te = next(GroupShuffleSplit(n_splits=1,test_size=.2,random_state=seed).split(frame,groups=groups))
        counts = Counter(frame.iloc[tr]['form_code'])
        if all(counts[f]>=2 for f in set(frame['form_code'])) and len(known_categories(frame,tr,te))==len(te):
            splits.append((abs(len(te)-len(rows)*.2),seed,tr,te))
    if not splits: raise ValueError('Невозможно разделить источники с сохранением известных форм в обучении')
    _,seed,train_idx,test_idx = min(splits,key=lambda x:(x[0],x[1]))
    def preprocessing():
        return ColumnTransformer([('sizes',StandardScaler(),['width_mm','depth_mm']),
            ('categories',OneHotEncoder(handle_unknown='ignore',sparse_output=False),['form_code','style'])])
    candidates = {
        'ridge_linear':Pipeline([('features',preprocessing()),('model',Ridge(alpha=1.0))]),
        'ridge_quadratic':Pipeline([('features',preprocessing()),('interactions',PolynomialFeatures(degree=2,include_bias=False)),('model',Ridge(alpha=3.0))]),
        'random_forest':Pipeline([('features',preprocessing()),('model',RandomForestRegressor(n_estimators=300,max_depth=6,min_samples_leaf=2,random_state=42,n_jobs=2))])}
    labels = {'ridge_linear':'Линейная регрессия Ridge','ridge_quadratic':'Ridge с квадратами и взаимодействиями признаков','random_forest':'Случайный лес'}
    folds = list(GroupKFold(n_splits=min(5,len(set(groups[train_idx])))).split(frame.iloc[train_idx],groups=groups[train_idx]))
    scores = {}; cv_predictions = {}
    for name,pipeline in candidates.items():
        values = []
        for fold,(local_tr,local_val) in enumerate(folds):
            tr,va = train_idx[local_tr],train_idx[local_val]
            eligible = known_categories(frame,tr,va)
            model = clone(pipeline).fit(frame.iloc[tr],target[tr])
            predictions = model.predict(frame.iloc[eligible]) if len(eligible) else []
            for idx,prediction in zip(eligible,predictions):
                values.append(dict(id=rows[idx]['id'], index=int(idx), fold=fold, actual_m=float(target[idx]), prediction_m=float(prediction)))
        if not values: raise ValueError('Нет независимых известных категорий для перекрёстной проверки')
        result = metrics(np.array([v['actual_m'] for v in values]),np.array([v['prediction_m'] for v in values]))
        result.update(label=labels[name], omitted_unseen_categories=len(train_idx)-len(values))
        scores[name]=result; cv_predictions[name]=values
    selected = min(scores,key=lambda key:scores[key]['mae_m'])
    evaluation_model = clone(candidates[selected]).fit(frame.iloc[train_idx],target[train_idx])
    predictions = evaluation_model.predict(frame.iloc[test_idx])
    baseline = DummyRegressor(strategy='median').fit(frame.iloc[train_idx],target[train_idx])
    baseline_predictions = baseline.predict(frame.iloc[test_idx])
    holdout = metrics(target[test_idx],predictions)
    holdout_predictions = [dict(id=rows[i]['id'],form_label=rows[i]['form_label'],width_mm=rows[i]['width_mm'],depth_mm=rows[i]['depth_mm'],
                                actual_m=float(target[i]), prediction_m=float(p), error_m=float(p-target[i])) for i,p in zip(test_idx,predictions)]
    per_form = []
    for form in sorted(set(r['form_label'] for r in rows)):
        sample = [p for p in holdout_predictions if p['form_label']==form]
        per_form.append(dict(form=form, train=sum(rows[i]['form_label']==form for i in train_idx),test=len(sample),
                             metrics=metrics(np.array([p['actual_m'] for p in sample]),np.array([p['prediction_m'] for p in sample])) if sample else None))
    train_sources = {s['sha256'] for i in train_idx for s in rows[i]['sources']}
    test_sources = {s['sha256'] for i in test_idx for s in rows[i]['sources']}
    train_configs = {(rows[i]['form_code'],rows[i]['width_mm'],rows[i]['depth_mm']) for i in train_idx}
    test_configs = {(rows[i]['form_code'],rows[i]['width_mm'],rows[i]['depth_mm']) for i in test_idx}
    assert not train_sources & test_sources and not train_configs & test_configs
    final_model = clone(candidates[selected]).fit(frame,target)
    OUT.mkdir(parents=True,exist_ok=True)
    joblib.dump(final_model,OUT/'model.joblib')
    joblib.dump(evaluation_model,OUT/'evaluation_model.joblib')
    assert np.allclose(joblib.load(OUT/'evaluation_model.joblib').predict(frame.iloc[test_idx]),predictions)
    report = dict(trained_at=datetime.now(timezone.utc).isoformat(),dataset_hash=data['dataset_hash'],
        selected_model=selected,model_label=labels[selected],features=FEATURES,target='Расход подписанных полотен, пог. м; рулон 1400 мм',
        rows=len(rows),independent_groups=len(set(groups)),train_rows=len(train_idx),test_rows=len(test_idx),
        final_fit_rows=len(rows),split_seed=seed,cv=scores,holdout=holdout,baseline=metrics(target[test_idx],baseline_predictions),
        per_form=per_form,source_overlap=0,configuration_overlap=0,sklearn_version=sklearn.__version__,
        limitations=['Небольшой набор чертежей; результат экспериментальный.',
                    'Оценка относится к отдельным группам источников, указанным в тесте; формы без тестовых примеров не проверены независимо.',
                    'На перекрёстной проверке исключены категории, отсутствовавшие в обучающей части соответствующего разбиения.',
                    'Цель — расход по подписям чертежа, а не фактическое списание. Расчётные глубины и данные 1С не используются.',
                    'Не применять к П-образным, эркерным и другим формам вне набора, и за пределами исследованных размеров.'],
        ranges={form:{'width_mm':[min(r['width_mm'] for r in rows if r['form_code']==form),max(r['width_mm'] for r in rows if r['form_code']==form)],
                      'depth_mm':[min(r['depth_mm'] for r in rows if r['form_code']==form),max(r['depth_mm'] for r in rows if r['form_code']==form)]} for form in set(r['form_code'] for r in rows)})
    split = dict(dataset_hash=data['dataset_hash'], train_ids=[rows[i]['id'] for i in train_idx],test_ids=[rows[i]['id'] for i in test_idx],
                 groups={rows[i]['id']:int(groups[i]) for i in range(len(rows))},
                 policy='Связные группы по общему SHA256 источника или одинаковым форме/габаритам. Тест не использовался при выборе модели.')
    for name,value in [('report',report),('split',split),('holdout_predictions',holdout_predictions),('cv_predictions',cv_predictions),('dataset',data)]:
        (OUT/f'{name}.json').write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    print(json.dumps({k:report[k] for k in ('model_label','rows','train_rows','test_rows','holdout','baseline','per_form')},ensure_ascii=False))


if __name__ == '__main__':
    train()
