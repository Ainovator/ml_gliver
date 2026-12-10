"""Audit residuals against immutable CAD evidence; never infer a shape from depth."""
import json
import math
from pathlib import Path
import sys
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'outputs/drawing_study'


def load(path):
    return json.loads((ROOT/path).read_text(encoding='utf-8'))


def sampled(entity):
    kind = entity.get('entity')
    if kind == 'LINE': return [entity['start'][:2], entity['end'][:2]]
    if kind == 'ARC':
        c, r = entity['center'], entity['radius']
        a = entity['start_angle']; sweep = (entity['end_angle']-a) % math.tau
        return [(c[0]+r*math.cos(a+sweep*i/60), c[1]+r*math.sin(a+sweep*i/60)) for i in range(61)]
    if kind != 'LWPOLYLINE': return []
    pts=entity.get('points',[]); result=[]; bulges=entity.get('bulges',[])
    edges=list(zip(pts,pts[1:]+pts[:1])) if entity.get('flag',0)&512 else list(zip(pts,pts[1:]))
    for i,(a,b) in enumerate(edges):
        bulge=bulges[i] if i<len(bulges) else 0
        if abs(bulge)<1e-10: result.extend([a[:2],b[:2]]); continue
        chord=math.dist(a[:2],b[:2]); offset=(1-bulge*bulge)/(4*bulge)
        c=((a[0]+b[0])/2-(b[1]-a[1])*offset,(a[1]+b[1])/2+(b[0]-a[0])*offset)
        radius=chord*(1+bulge*bulge)/(4*abs(bulge)); angle=math.atan2(a[1]-c[1],a[0]-c[0]); sweep=4*math.atan(bulge)
        result.extend((c[0]+radius*math.cos(angle+sweep*j/40),c[1]+radius*math.sin(angle+sweep*j/40)) for j in range(41))
    return result


def proof(rows, filename):
    fig,axes=plt.subplots(len(rows),1,figsize=(15,len(rows)*2.65),squeeze=False)
    for ax,row in zip(axes[:,0],rows):
        sha=row['sources'][0]['sha256']
        raw=load(Path('data/yandex_drawings/blobs')/sha/'dwg.json')
        objects={str(o.get('handle',[None])[-1]):o for o in raw['OBJECTS']}
        offset=0
        for panel in sorted(row['evidence']['layouts'],key=lambda p:p['panel'] or 0):
            paths=[sampled(objects[h]) for h in panel['outline_handles'] if h in objects]
            points=[p for path in paths for p in path]
            if not points: continue
            left=min(p[0] for p in points); bottom=min(p[1] for p in points)
            cloth=panel['cloth'][0]; length=cloth['length_m']*1000
            ax.add_patch(Rectangle((offset,0),length,1400,fill=False,edgecolor='#d17824',linestyle='--'))
            for path in paths:
                if path: ax.plot([p[0]-left+offset for p in path],[p[1]-bottom for p in path],color='#244564',linewidth=.65)
            ax.text(offset+length/2,-170,f"П{panel['panel'] or '—'} · {cloth['length_m']:g} м",ha='center',fontsize=9)
            offset+=length+220
        ax.set_title(f"{row['label']} — {row['usage_m']:g} м",loc='left',fontsize=11)
        ax.set_xlim(-50,offset); ax.set_ylim(-250,1550); ax.set_aspect('equal'); ax.axis('off')
    fig.suptitle('Контуры из DWG и подписанные полотна 1400 мм; масштаб между строками различается',fontsize=12)
    fig.tight_layout(); fig.savefig(OUT/filename,dpi=140); plt.close(fig)


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    data=load('data/yandex_drawings/verified/dataset.json'); rows={r['id']:r for r in data['rows']}
    old=load('outputs/drawing_model/report.json')
    predictions=load('outputs/drawing_model/holdout_predictions.json')
    cv=load('outputs/drawing_model/cv_predictions.json')[old['selected_model']]
    historical={r['id']:r for r in load('outputs/drawing_model/dataset.json')['rows']}
    for r in data['rows']:
        assert all(r[k]==historical[r['id']][k] for k in ('width_mm','depth_mm','usage_m')), 'Historical residuals need a fresh reconciliation'
    selected=[dict(p,evaluation='Исходный отложенный тест') for p in predictions]
    selected += [dict(p,evaluation='Исходная перекрёстная проверка',error_m=p['prediction_m']-p['actual_m'])
                 for p in sorted(cv,key=lambda p:abs(p['prediction_m']-p['actual_m']),reverse=True)[:6]]
    study_path=OUT/'report.json'
    if study_path.exists():
        study=json.loads(study_path.read_text(encoding='utf-8'))
        if study['source_dataset_hash']==data['dataset_hash']:
            limited=next(c for c in study['cohorts'] if c['key']=='limited')
            for p in sorted(limited['predictions'],key=lambda p:abs(p['nested_prediction_m']-p['actual_m']),reverse=True)[:5]:
                selected.append(dict(id=p['id'],prediction_m=p['nested_prediction_m'],
                    error_m=p['nested_prediction_m']-p['actual_m'],evaluation='Новая вложенная проверка · глубина до 1300'))
    cases=[]
    for p in selected:
        r=rows[p['id']]; panels=sorted(r['evidence']['layouts'],key=lambda p:p['panel'] or 0)
        # Recheck source caption handles and exact source allocations, not just model export.
        raw=load(Path('data/yandex_drawings/blobs')/r['sources'][0]['sha256']/'dwg.json')
        objects={str(o.get('handle',[None])[-1]):o for o in raw['OBJECTS']}
        assert all(panel['title_handle'] in objects and all(c['handle'] in objects for c in panel['cloth']) for panel in panels)
        assert abs(sum(c['length_m'] for panel in panels for c in panel['cloth'])-r['usage_m'])<1e-8
        cases.append(dict(id=r['id'],label=r['label'],width_mm=r['width_mm'],depth_mm=r['depth_mm'],
            form=r['form_label'],sources=r['sources'],actual_m=r['usage_m'],prediction_m=p['prediction_m'],
            error_m=p['error_m'],evaluation=p['evaluation'],panels=[dict(number=t['panel'],length_m=t['cloth'][0]['length_m'],
            title_handle=t['title_handle'],cloth_handle=t['cloth'][0]['handle'],outline_entities=len(t['outline_handles'])) for t in panels]))
    reviews=[]
    for r in data['rows']:
        if r['form_code'] not in ('straight','elongated_unknown'): continue
        explicit=r['form_basis']=='Подпись изделия в чертеже'
        risk=r['depth_mm']>1300 and not explicit
        reviews.append(dict(id=r['id'],source_sha256=[s['sha256'] for s in r['sources']],
            code='elongated_unknown' if risk else 'straight_candidate',
            label='Удлинённый модуль · форма не установлена' if risk else 'Прямой по каталогу · форма не подтверждена',
            reason='В подписи нет явного названия формы. Папка не доказывает прямую конструкцию. Порог 1300 мм — ограничение эксперимента, не правило распознавания оттоманки.',
            eligible_depth_1300=not risk))
    notes=[
        '1100 × 900: три полотна 1,6 + 1,6 + 2,0 = 5,2 м. При 900 × 900 — два полотна 2,6 + 1,75 = 4,35 м. Переход раскладки подтверждён; линейная зависимость не обязана воспроизводить скачок.',
        '800 × 1800: 2,5 + 2,2 = 4,7 м. Подписанная оттоманка 900 × 1800: 2,7 + 2,2 = 4,9 м. Обе раскладки содержат 6 и 14 геометрических объектов в соответствующих полотнах. Это сходство раскроя, но не доказательство одинаковой формы готового изделия.',
        '900 × 2000: три полотна 2,7 + 1,75 + 1,4 = 5,85 м; 1100 × 2000: четыре полотна 1,6 + 1,97 + 1,6 + 1,6 = 6,77 м. Названия формы в подписи нет; автоматически называть их прямыми или оттоманками нельзя.',
        'Угловой 1500 × 1500: четыре полотна 2,6 + 2,6 + 1,83 + 1,83 = 8,86 м. В исходном тесте недооценка 1,304 м; угловой 2600 × 1700 на перекрёстной проверке недооценён на 2,782 м. Одна общая поправка на форму не описывает все угловые раскладки.',
        '700 × 1000: два полотна 2,25 + 2,05 = 4,3 м, тогда как 700 × 900 и 700 × 1200 имеют 2,45 + 1,2 = 3,65 м. Сумма подтверждается подписями, но равенство комплектации разных редакций не доказано. Исправлять это значение ради гладкой зависимости нельзя.',
        '1900 × 1200 и 1900 × 1300 дают одинаковые 7,47 м; 2100 × 1000 и 2100 × 1200 — одинаковые 8,05 м. Увеличение глубины не всегда увеличивает погонаж: детали могут помещаться в те же полотна.',
        'Число полотен и их длины не включены в прогноз по габаритам: они известны после раскладки и напрямую определяют целевую величину. Для готового чертежа надёжнее проверяемое суммирование полотен, чем ML.'
    ]
    notes.append('После отдельного обучения остаётся недооценка двухместных 1400 × 1200 и 1400 × 1300. Подписи дают 2,5 + 2,0 + 1,92 = 6,42 м и 2,52 + 2,0 + 1,92 = 6,44 м. У 1600 × 1200 те же три номера полотен, но длины 2,7 + 2,2 + 2,12 = 7,02 м. По контурам у этих трёх раскладок похожее расположение деталей; у 1500 × 1000 оно другое. Это наблюдение о раскрое, а не установленная причина ошибки. Размеры и суммы исправлять оснований нет.')
    result=dict(source_dataset_hash=data['dataset_hash'],historical_report=old,cases=cases,form_reviews=reviews,findings=notes,
        caveat='Проверены подписи и контуры раскладок. Без сборочного вида нельзя окончательно восстановить форму готового дивана; причины остаточной ошибки остаются гипотезами.')
    composition_path=ROOT/'outputs/drawing_composition_audit/report.json'
    if composition_path.exists():
        composition=json.loads(composition_path.read_text(encoding='utf-8'))
        if composition['source_dataset_hash']==data['dataset_hash']:
            result['composition']=composition
            # Supersede the earlier unresolved speculation for the now identified combo.
            result['findings']=[n for n in notes if not n.startswith('700 × 1000:')]
    (OUT/'audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    bysize=lambda w,d,form='straight':next(r for r in rows.values() if r['width_mm']==w and r['depth_mm']==d and (r['form_code']==form or (form=='straight' and r['form_code']=='elongated_unknown')))
    proof([bysize(900,900),bysize(1100,900),bysize(1500,1500,'corner'),bysize(700,1000)],'error-proof.png')
    proof([bysize(800,1800),bysize(900,1800,'ottoman'),bysize(900,2000),bysize(1100,2000)],'shape-proof.png')
    proof([bysize(1400,1200),bysize(1400,1300),bysize(1500,1000),bysize(1600,1200)],'remaining-proof.png')
    print(json.dumps(dict(cases=len(cases),uncertain_forms=len(reviews),elongated=sum(r['code']=='elongated_unknown' for r in reviews))))


if __name__=='__main__': main()
