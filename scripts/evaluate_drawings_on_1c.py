"""Frozen drawing model vs the saved 1C test; no fitting or target-based selection."""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import html
import json
from pathlib import Path
import re

import joblib
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'outputs/drawing_1c_evaluation'
TEST=ROOT/'outputs/three_year_training/test.csv'
LOCK=ROOT/'outputs/three_year_training/split_lock.json'
DRAWINGS=ROOT/'data/yandex_drawings/verified/dataset.json'
STUDY=ROOT/'outputs/drawing_study/report.json'
TARGET='РасходПоСпецификации_погм'
EXCLUDE=re.compile(r'комбо|комбин|детск|углов|оттоман|эркер|образ|пуф|кресло|каркас|подуш|подлок|слим|озон|стандарт',re.I)


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def read(path):return json.loads(path.read_text(encoding='utf-8'))
def save(name,value):(OUT/name).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')


def evaluate_rows(rows):
    if not rows:return None
    error=np.array([r['difference_m'] for r in rows]);absolute=np.abs(error)
    dimensions={}
    for r in rows:dimensions.setdefault((r['width_mm'],r['depth_mm']),[]).append(abs(r['difference_m']))
    return dict(n=len(rows),dimension_groups=len(dimensions),mae_m=float(absolute.mean()),
        dimension_balanced_mae_m=float(np.mean([np.mean(v) for v in dimensions.values()])),
        rmse_m=float(np.sqrt(np.mean(error**2))),bias_m=float(error.mean()),max_error_m=float(absolute.max()),
        median_error_m=float(np.median(absolute)),within_020_fraction=float(np.mean(absolute<=.2)),
        within_040_fraction=float(np.mean(absolute<=.4)),within_050_fraction=float(np.mean(absolute<=.5)),
        below_norm_count=int(np.sum(error<0)),above_norm_count=int(np.sum(error>0)))


def eligibility(row,limits):
    reasons=[]
    if row['Тип']!='Диван прямой' or row['Модель'] not in ('Француз','ДеФранс'):
        reasons.append('Другая линейка или тип изделия')
    if EXCLUDE.search(row['Изделие']):reasons.append('В названии указана другая конструкция или исполнение')
    for source in ('Ширина_мм','Глубина_мм',TARGET):
        try:value=float(row[source])
        except (ValueError,TypeError):value=float('nan')
        if not np.isfinite(value) or value<=0:reasons.append('Некорректное значение: '+source)
    if reasons:return 'excluded',reasons
    outside=[]
    for source,feature in [('Ширина_мм','width_mm'),('Глубина_мм','depth_mm')]:
        low,high=limits[feature]
        if not low<=float(row[source])<=high:outside.append(f'{source}: вне {low:g}–{high:g} мм')
    return ('outside_range',outside) if outside else ('within_range',[])


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    study=read(STUDY);data=read(DRAWINGS)
    assert study['source_dataset_hash']==data['dataset_hash']
    cohort=next(c for c in study['cohorts'] if c['key']==study['primary_cohort'])
    name=cohort['selected'];model_path=ROOT/'outputs/drawing_study'/cohort['key']/f'{name}.joblib'
    # Freeze the previously selected CAD model and evaluation policy BEFORE loading test targets.
    plan=dict(model_key=name,model_label=cohort['scores'][name]['description']['label'],
        model_path=str(model_path.relative_to(ROOT)),model_sha256=sha(model_path),training_rows=cohort['rows'],
        drawing_dataset_hash=data['dataset_hash'],training_report_sha256=sha(STUDY),
        test_path=str(TEST.relative_to(ROOT)),test_sha256=sha(TEST),lock_sha256=sha(LOCK),limits=cohort['limits'],
        policy_version=1,exclusion_name_pattern=EXCLUDE.pattern,
        selection='Модель уже выбрана по чертежам; по результатам 1С не выбирается и не дообучается.',
        primary_scope='Прямые Француз / ДеФранс по выгрузке, без явных исключённых исполнений в названии, внутри диапазонов длины и глубины.',
        outside_scope='Все корректные строки за пределами диапазонов прогнозируются отдельно как экстраполяция.',
        target='Норматив сохранённой спецификации 1С, пог. м на изделие; не фактическое списание.',
        weighting='Показать среднюю ошибку по строкам и среднее из MAE отдельных пар длина/глубина.')
    if (OUT/'plan.json').exists():
        assert read(OUT/'plan.json')==plan,'Model or input changed: archive the previous evaluation before a new run'
    else:save('plan.json',plan)
    frame=pd.read_csv(TEST,encoding='utf-8-sig',dtype=str,keep_default_na=False)
    lock=read(LOCK)
    assert frame['IDИзделия'].is_unique
    ids=set(frame['IDИзделия']);assert ids==set(lock['test_ids'])
    assert not ids & (set(lock['train_ids'])|set(lock['excluded_ids']))
    if (ROOT/'test.csv').exists():assert sha(ROOT/'test.csv')==plan['test_sha256']
    model=joblib.load(model_path)
    training=[r for r in data['rows'] if r['id'] in cohort['ids']]
    training_pairs={(r['width_mm'],r['depth_mm']) for r in training}
    predictions=[];excluded=[]
    for row in frame.to_dict('records'):
        status,reasons=eligibility(row,cohort['limits'])
        if status=='excluded':
            excluded.append(dict(id=row['IDИзделия'],product=row['Изделие'],reasons=reasons));continue
        w,d=float(row['Ширина_мм']),float(row['Глубина_мм'])
        value=float(model.predict(pd.DataFrame([dict(width_mm=w,depth_mm=d)]))[0]);norm=float(row[TARGET])
        assert np.isfinite(value) and value>0
        predictions.append(dict(id=row['IDИзделия'],product=row['Изделие'],specification=row['КодСпецификации'],
            width_mm=w,depth_mm=d,height_mm=float(row['Высота_мм']) if row['Высота_мм'] else None,
            seats=int(float(row['КоличествоМест'])) if row['КоличествоМест'] else None,
            comfort=row['Уровень'],fabric=row['ОбивочнаяТкань'],closed_at=row['ДатаЗавершения'],
            norm_m=norm,prediction_m=value,difference_m=value-norm,status=status,reasons=reasons,
            dimensions_seen_in_drawing_training=(w,d) in training_pairs,
            construction_revision_verified=False,fabric_roll_width_verified=False,execution_verified=False))
    within=[r for r in predictions if r['status']=='within_range'];outside=[r for r in predictions if r['status']=='outside_range']
    grouped=[]
    for w,d in sorted({(r['width_mm'],r['depth_mm']) for r in predictions}):
        rs=[r for r in predictions if (r['width_mm'],r['depth_mm'])==(w,d)]
        grouped.append(dict(width_mm=w,depth_mm=d,status=rs[0]['status'],rows=len(rs),
            norm_min_m=min(r['norm_m'] for r in rs),norm_max_m=max(r['norm_m'] for r in rs),
            norm_median_m=float(np.median([r['norm_m'] for r in rs])),prediction_m=rs[0]['prediction_m'],
            seen_in_drawing_training=rs[0]['dimensions_seen_in_drawing_training'],metrics=evaluate_rows(rs)))
    report=dict(evaluated_at=datetime.now(timezone.utc).isoformat(),plan=plan,total_rows=len(frame),
        evaluated_rows=len(predictions),excluded_rows=len(excluded),within_range=evaluate_rows(within),
        outside_range=evaluate_rows(outside),all_rows=evaluate_rows(predictions),groups=grouped,
        by_comfort={level:evaluate_rows([r for r in within if r['comfort']==level]) for level in sorted({r['comfort'] for r in within})},
        unseen_dimensions=evaluate_rows([r for r in within if not r['dimensions_seen_in_drawing_training']]),
        seen_dimensions=evaluate_rows([r for r in within if r['dimensions_seen_in_drawing_training']]),
        largest_errors=sorted(within,key=lambda r:abs(r['difference_m']),reverse=True)[:20],
        limitations=[
            'Это внешнее сравнение с нормативами 1С. Сумма полотен чертежа и норматив спецификации не обязательно описывают одинаковый состав обивки.',
            'Все строки теста сохранены: значения расхода не исправлялись и выбросы по величине ошибки не удалялись.',
            'Тип прямого изделия принят из сохранённой выгрузки. Полная исходная выгрузка материалов здесь отсутствует; ширина рулона, отсутствие скрытого комбо и редакция конструкции не подтверждены.',
            'Модель обучалась на чертежах без данных этого теста 1С. Однако прежние данные 1С уже просматривались; надёжного соответствия заказов и редакций чертежей нет, поэтому полную независимость источников подтвердить нельзя.',
            'Совпадающие размеры с обучающими чертежами отмечены отдельно. Много строк одного размера не равно большому числу разных конструкций.',
            'Внутри диапазона означает только попадание в интервалы размеров, а не подтверждённое соответствие комплектации.',
            'Модель линейная по длине; глубина используется для проверки области применения. Комфортность и ткань не входят в её признаки; их влияние этот тест не доказывает.'
        ],excluded=excluded)
    assert len(predictions)+len(excluded)==len(frame)
    for path,expected in [(model_path,plan['model_sha256']),(TEST,plan['test_sha256']),(LOCK,plan['lock_sha256']),(STUDY,plan['training_report_sha256'])]:assert sha(path)==expected
    save('predictions.json',predictions);save('report.json',report)
    plot(grouped);write_html(report,predictions)
    print(json.dumps({k:report[k] for k in ('total_rows','evaluated_rows','excluded_rows','within_range','outside_range','unseen_dimensions','seen_dimensions')},ensure_ascii=False))


def plot(groups):
    fig,ax=plt.subplots(figsize=(13,5.8))
    x=np.arange(len(groups));y=np.array([g['norm_median_m'] for g in groups]);low=np.array([g['norm_min_m'] for g in groups]);high=np.array([g['norm_max_m'] for g in groups])
    ax.errorbar(x,y,yerr=[y-low,high-y],fmt='o',color='#4277c4',capsize=5,label='1С: медиана и диапазон норм')
    for status,color,label in [('within_range','#d77822','Прогноз в диапазоне обучения'),('outside_range','#858d97','Прогноз вне диапазона')]:
        selected=[i for i,g in enumerate(groups) if g['status']==status]
        ax.scatter(selected,[groups[i]['prediction_m'] for i in selected],color=color,marker='D',s=45,label=label,zorder=3)
    ax.set_xticks(x,[f"{g['width_mm']:g} × {g['depth_mm']:g}\nn={g['rows']}" for g in groups],rotation=35,ha='right')
    ax.set_ylabel('Расход ткани, пог. м');ax.set_xlabel('Длина × глубина, мм; число строк 1С')
    ax.set_title('Модель по чертежам и нормативы 1С по каждому размеру')
    ax.grid(axis='y',alpha=.2);ax.legend(loc='upper left');fig.tight_layout()
    fig.savefig(OUT/'comparison.png',dpi=150);plt.close(fig)


def write_html(report,rows):
    esc=html.escape;f=lambda v:f'{v:.3f}'.rstrip('0').rstrip('.').replace('.',',')
    m=report['within_range'];o=report['outside_range']
    blocks=['<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Проверка по нормативам 1С</title><link rel="stylesheet" href="/style.css"><link rel="stylesheet" href="/charts.css"><link rel="stylesheet" href="/verified-drawings.css"></head><body><main>',
        '<nav class="site-nav"><a href="/verified-drawings">← Проверенные чертежи</a></nav><section class="intro"><div><h1>Проверка по нормативам 1С</h1>',
        f'<p>Тест: {report["total_rows"]} записей 1С · обучение: {report["plan"]["training_rows"]} чертежей</p></div></section><section class="chart-panel">',
        f'<h2>В диапазоне обучения: {m["n"]} изделий / {m["dimension_groups"]} размеров</h2><div class="verified-metrics">']
    for label,value in [('Среднее отклонение от 1С',f(m['mae_m'])+' м'),('Среднее по размерам',f(m['dimension_balanced_mae_m'])+' м'),('Максимальное отклонение',f(m['max_error_m'])+' м'),('Отклонение до 0,4 м',f(m['within_040_fraction']*100)+'%')]:
        blocks.append(f'<article><span>{esc(label)}</span><strong>{esc(value)}</strong></article>')
    blocks.append(f'</div><p>Смещение прогноза: {f(m["bias_m"])} м</p>')
    if o:blocks.append(f'<p>Вне диапазона обучения: {o["n"]} записей · {o["dimension_groups"]} размера · среднее отклонение {f(o["mae_m"])} м · максимум {f(o["max_error_m"])} м</p>')
    blocks.append(f'<div class="chart-scroll"><img src="/verified-drawings/one-c-comparison.png" width="1300" alt="Сравнение модели и диапазонов нормативов 1С для всех размеров"></div></section><section class="chart-panel"><h2>Размеры</h2><div class="table-scroll"><table class="verified-table"><thead><tr><th>Длина × глубина, мм</th><th>Строк</th><th>Норма 1С: мин–макс, м</th><th>Прогноз, м</th><th>Среднее отклонение, м</th><th>Область</th></tr></thead><tbody>')
    for g in report['groups']:
        scope='В диапазоне' if g['status']=='within_range' else 'Экстраполяция'
        blocks.append(f'<tr><td>{g["width_mm"]:g} × {g["depth_mm"]:g}</td><td>{g["rows"]}</td><td>{f(g["norm_min_m"])}–{f(g["norm_max_m"])}</td><td>{f(g["prediction_m"])}</td><td>{f(g["metrics"]["mae_m"])}</td><td>{esc(scope)}</td></tr>')
    blocks.append('</tbody></table></div></section><section class="chart-panel"><h2>Отклонения в диапазоне обучения</h2>')
    def table(items):
        result=['<div class="table-scroll"><table class="verified-table"><thead><tr><th>Изделие / заказ</th><th>Габариты, мм</th><th>Норма 1С, м</th><th>Прогноз, м</th><th>Δ, м</th><th>Спецификация / ткань</th></tr></thead><tbody>']
        for r in items:
            result.append(f'<tr><td>{esc(r["product"])}<small>{esc(r["id"])}</small></td><td>{r["width_mm"]:g} × {r["depth_mm"]:g}</td><td>{f(r["norm_m"])}</td><td>{f(r["prediction_m"])}</td><td>{f(r["difference_m"])}</td><td>{esc(r["specification"])}<small>{esc(r["fabric"])}</small></td></tr>')
        result.append('</tbody></table></div>');return ''.join(result)
    blocks.append(table(report['largest_errors']))
    blocks.append('<details><summary>Все прогнозы</summary>'+table(rows)+'</details></section></main></body></html>')
    (OUT/'report.html').write_text(''.join(blocks),encoding='utf-8')


if __name__=='__main__':main()
