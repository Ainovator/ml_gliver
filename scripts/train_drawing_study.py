"""Fixed alternatives, common grouped folds, nested selection; exploratory after CAD review."""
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
from sklearn.linear_model import Ridge, HuberRegressor
from sklearn.model_selection import GroupKFold
from sklearn.neighbors import KNeighborsRegressor
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler, PolynomialFeatures
from sklearn.svm import SVR
from train_drawing_model import leakage_groups, metrics

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'outputs/drawing_study'
DESCRIPTIONS={
 'width_ridge':dict(label='Линейная · только длина',features=['width_mm'],how='Подбирает прямую: расход = постоянная + коэффициент × длина. Ridge ограничивает слишком большие коэффициенты.',use='Простой ориентир для изделий одной конструкции. Глубину не учитывает; это проверка полезности глубины, а не утверждение, что она не влияет.',params='Ridge, alpha=0.1; масштабирование по обучающей части'),
 'ridge':dict(label='Линейная · длина и глубина',features=['width_mm','depth_mm'],how='Подбирает отдельные коэффициенты для длины и глубины. Эффект каждого размера считается постоянным.',use='Понятный базовый прогноз внутри изученных размеров. Переход на дополнительное полотно может давать скачок, который прямая сгладит.',params='Ridge, alpha=0.1; масштабирование по обучающей части'),
 'quadratic':dict(label='Квадратичная Ridge',features=['width_mm','depth_mm'],how='Добавляет квадраты размеров и произведение длины на глубину. Зависимость может изгибаться.',use='Для плавной нелинейной зависимости. На малом наборе и за пределами размеров может давать нестабильный прогноз.',params='PolynomialFeatures degree=2; Ridge alpha=1'),
 'huber':dict(label='Устойчивая регрессия Huber',features=['width_mm','depth_mm'],how='Строит линейную зависимость, ослабляя влияние больших отклонений. Записи при этом не удаляются.',use='Для проверки чувствительности к необычным раскладкам. Большое отклонение может быть правильным особым изделием, а не ошибкой данных.',params='Huber epsilon=1.35, alpha=0.0001, max_iter=1000'),
 'neighbors':dict(label='Три ближайших аналога',features=['width_mm','depth_mm'],how='Ищет три ближайших размера в обучающей выборке и усредняет их расход; более близкие получают больший вес.',use='Когда есть действительно похожие изделия. Не умеет надёжно продолжать зависимость за пределами известных размеров.',params='KNeighborsRegressor n_neighbors=3, weights=distance; стандартный масштаб размеров'),
 'forest':dict(label='Случайный лес',features=['width_mm','depth_mm'],how='Усредняет 120 деревьев с правилами вида «длина больше порога». Может описывать ступенчатые изменения.',use='Для разных режимов раскроя при достаточном числе примеров. На редких крайних размерах часто тянет прогноз к середине.',params='120 деревьев, max_depth=5, min_samples_leaf=2, seed=42'),
 'svr':dict(label='SVR · плавная нелинейная',features=['width_mm','depth_mm'],how='Подбирает гладкую поверхность с помощью RBF-ядра; небольшие отклонения внутри заданной полосы не штрафуются.',use='Для интерполяции между близкими изученными размерами. Параметры фиксированы заранее; за границами данных прогноз не подтверждён.',params='SVR kernel=rbf, C=10, epsilon=0.05, gamma=scale'),
 'median':dict(label='Медиана · контрольный ориентир',features=['width_mm','depth_mm'],how='Всегда возвращает медианный расход обучающей части. Размеры не использует.',use='Показывает, насколько модели полезнее одного постоянного значения.',params='DummyRegressor strategy=median')}


def candidates():
    def pipe(model, columns=('width_mm','depth_mm'), quadratic=False):
        steps=[ColumnTransformer([('sizes',StandardScaler(),list(columns))])]
        if quadratic: steps.append(PolynomialFeatures(2,include_bias=False))
        return make_pipeline(*steps,model)
    return dict(width_ridge=pipe(Ridge(alpha=.1),('width_mm',)),ridge=pipe(Ridge(alpha=.1)),
        quadratic=pipe(Ridge(alpha=1),quadratic=True),huber=pipe(HuberRegressor(max_iter=1000)),
        neighbors=pipe(KNeighborsRegressor(n_neighbors=3,weights='distance')),
        forest=pipe(RandomForestRegressor(n_estimators=120,max_depth=5,min_samples_leaf=2,random_state=42,n_jobs=2)),
        svr=pipe(SVR(C=10,epsilon=.05)),median=pipe(DummyRegressor(strategy='median')))


def splits(frame, groups, n=5):
    return list(GroupKFold(n_splits=min(n,len(set(groups)))).split(frame,groups=groups))


def assert_disjoint(rows, tr, va):
    source=lambda indices:{s['sha256'] for i in indices for s in rows[i]['sources']}
    configs=lambda indices:{(rows[i]['form_code'],rows[i]['width_mm'],rows[i]['depth_mm']) for i in indices}
    assert not source(tr)&source(va) and not configs(tr)&configs(va)


def evaluate(name,label,rows):
    frame=pd.DataFrame(rows)[['width_mm','depth_mm']]; y=np.array([r['usage_m'] for r in rows])
    groups=leakage_groups(rows); models=candidates(); folds=splits(frame,groups)
    oof={key:np.full(len(rows),np.nan) for key in models}; nested=np.full(len(rows),np.nan)
    selection=[]; fold_manifest=[]
    for fold,(tr,va) in enumerate(folds):
        assert_disjoint(rows,tr,va)
        fold_manifest.append(dict(fold=fold,train_ids=[rows[i]['id'] for i in tr],validation_ids=[rows[i]['id'] for i in va]))
        inner_scores={}
        for key,pipeline in models.items():
            fitted=clone(pipeline).fit(frame.iloc[tr],y[tr]); oof[key][va]=fitted.predict(frame.iloc[va])
            if key=='median': continue
            inner=np.full(len(tr),np.nan)
            for a,b in splits(frame.iloc[tr],groups[tr],4):
                assert_disjoint(rows,tr[a],tr[b])
                inner[b]=clone(pipeline).fit(frame.iloc[tr[a]],y[tr[a]]).predict(frame.iloc[tr[b]])
            inner_scores[key]=float(np.mean(np.abs(inner-y[tr])))
        chosen=min(inner_scores,key=inner_scores.get)
        nested[va]=oof[chosen][va]
        selection.append(dict(fold=fold,selected=chosen,inner_mae=inner_scores))
    scores={}
    artifact_dir=OUT/name; artifact_dir.mkdir(parents=True,exist_ok=True)
    for key,pipeline in models.items():
        assert np.isfinite(oof[key]).all()
        result=metrics(y,oof[key]); result['p90_error_m']=float(np.quantile(np.abs(y-oof[key]),.9))
        result['within_020_fraction']=float(np.mean(np.abs(y-oof[key])<=.2))
        result['within_040_fraction']=float(np.mean(np.abs(y-oof[key])<=.4))
        result['fold_mae_m']=[float(np.mean(np.abs(y[va]-oof[key][va]))) for _,va in folds]
        result['description']=DESCRIPTIONS[key]
        scores[key]=result
        fitted=clone(pipeline).fit(frame,y)
        joblib.dump(fitted,artifact_dir/f'{key}.joblib')
        assert np.allclose(fitted.predict(frame),joblib.load(artifact_dir/f'{key}.joblib').predict(frame))
    selected=min((k for k in models if k!='median'),key=lambda k:scores[k]['mae_m'])
    predictions=[dict(id=r['id'],width_mm=r['width_mm'],depth_mm=r['depth_mm'],actual_m=r['usage_m'],
        predictions={k:float(v[i]) for k,v in oof.items()},nested_prediction_m=float(nested[i])) for i,r in enumerate(rows)]
    result=dict(key=name,label=label,rows=len(rows),groups=len(set(groups)),folds=len(folds),scores=scores,
        selected=selected,nested_selection=metrics(y,nested),inner_selection=selection,
        limits={k:[min(r[k] for r in rows),max(r[k] for r in rows)] for k in ('width_mm','depth_mm')},
        ids=[r['id'] for r in rows],group_by_id={r['id']:int(groups[i]) for i,r in enumerate(rows)},
        predictions=predictions,fold_manifest=fold_manifest,
        cohort_hash=hashlib.sha256(json.dumps(rows,sort_keys=True,ensure_ascii=False).encode()).hexdigest())
    (artifact_dir/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    return result


def main():
    data=json.loads((ROOT/'data/yandex_drawings/verified/dataset.json').read_text(encoding='utf-8'))
    audit=json.loads((OUT/'audit.json').read_text(encoding='utf-8'))
    assert audit['source_dataset_hash']==data['dataset_hash']
    base=[r for r in data['rows'] if r['form_code'] in ('straight','elongated_unknown') and r['style']=='Основное']
    cohorts=[('catalog','Прямые по каталогу · все глубины',[r for r in base]),
        ('limited','Прямые по каталогу · глубина до 1300 мм',[r for r in base if r['depth_mm']<=1300]),
        ('depth1200','Проверка ограничения · глубина до 1200 мм',[r for r in base if r['depth_mm']<=1200]),
        ('sofas','Двух- и трёхместные · глубина до 1300 мм',[r for r in base if r['depth_mm']<=1300 and (r['seats'] or 0)>=2])]
    results=[]
    for key,label,rows in cohorts:
        result=evaluate(key,label,rows); results.append(result)
        print(json.dumps(dict(cohort=key,rows=len(rows),best=result['selected'],mae=result['scores'][result['selected']]['mae_m'],nested=result['nested_selection']['mae_m'])),flush=True)
    report=dict(trained_at=datetime.now(timezone.utc).isoformat(),source_dataset_hash=data['dataset_hash'],
        sklearn_version=sklearn.__version__,primary_cohort='limited',cohorts=results,
        protocol='Одинаковые 5 групповых разбиений для всех методов внутри каждой выборки. Общий исходник или одинаковые форма/размеры всегда в одной части. Во вложенной проверке метод выбирается только на 4 внутренних разбиениях, затем оценивается на внешней части. Все методы после проверки сохранены обученными на полной своей выборке.',
        limitations=[
            'Это исследование после просмотра прежних ошибок. Новый независимый тест не появился; даже вложенная проверка не устраняет влияние уже просмотренных данных на выбор признаков и состава выборки.',
            'Названия прямых взяты из каталога, а не из сборочных видов. Ни для одного из 38 таких модулей явная подпись «прямой» не найдена. Обучение на гарантированно прямых изделиях пока невозможно подтвердить.',
            'Ограничение глубины 1300 мм — консервативная область эксперимента, не доказательство формы. Отдельно проверена чувствительность к 1200 мм; порог не выбирался по минимальной ошибке.',
            'Использовано только основное исполнение, рулон 1400 мм. Не применять к оттоманкам, углам, пуфам, Слим, Озон или другим комплектам.',
            'Сравнивайте методы внутри одной выборки. Разные выборки имеют разные изделия и разбиения: снижение MAE между ними не доказывает улучшение на тех же заказах.',
            'Средняя ошибка не является гарантией для каждого изделия. Максимум и доля ошибок до 0,2 / 0,4 м показаны отдельно. Малый набор требует новой проверки на ранее не просмотренных заказах.',
            'Цель — сумма подписанных полотен, не фактическое списание. Прогноз не добавляет технические ткани, припуски или резерв.'
        ],recommendations=[
            'Если чертёж уже есть — проверять комплект и складывать подписанные полотна. ML нужен прежде всего для нового размера без готовой раскладки.',
            'До расширения модели подтвердить по сборочным видам форму, число модулей, подлокотники и состав подушек. Эти признаки получать до раскроя.',
            'Собирать отдельные семейства прямых диванов, угловых модулей и оттоманок. Для каждой конструкции проверять одинаковую комплектацию и редакцию лекал.',
            'Следующую проверку провести на новых чертежах или заказах, зафиксировав правила отбора и модели до просмотра расхода. Оценивать абсолютную ошибку, недооценку и допустимый производством предел.',
            'При накоплении данных проверить отдельные модели по конструктивным семействам или прогноз площади деталей с последующей реальной упаковкой в рулон. Площадь сама по себе не равна погонажу.'
        ])
    (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')


if __name__=='__main__': main()
