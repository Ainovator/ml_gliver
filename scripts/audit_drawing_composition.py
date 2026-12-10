"""Compare active CAD geometry and fabric captions; do not equate objects with parts."""
import json
from pathlib import Path
import numpy as np
from scipy.optimize import linear_sum_assignment
from scipy.spatial.distance import cdist
import analyze_drawing_errors as drawings

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'outputs/drawing_composition_audit'


def objects(row,panel):
    raw=drawings.load(Path('data/yandex_drawings/blobs')/row['sources'][0]['sha256']/'dwg.json')
    by_handle={str(o.get('handle',[None])[-1]):o for o in raw['OBJECTS']}
    result=[]
    for handle in panel['outline_handles']:
        points=np.asarray(drawings.sampled(by_handle[handle]),dtype=float)
        if len(points)<2: continue
        points=points[:,:2]; bounds=np.ptp(points,axis=0)
        if max(bounds)<1:continue # Degenerate marks are not useful contour evidence.
        result.append(dict(handle=handle,points=points-points.min(axis=0),bounds=bounds))
    return result


def compare(a,b,panel_number):
    left=objects(a,next(p for p in a['evidence']['layouts'] if p['panel']==panel_number))
    right=objects(b,next(p for p in b['evidence']['layouts'] if p['panel']==panel_number))
    costs=np.zeros((len(left),len(right)))
    for i,x in enumerate(left):
        for j,y in enumerate(right):
            distance=cdist(x['points'],y['points'])
            costs[i,j]=max(distance.min(axis=0).max(),distance.min(axis=1).max())
    ii,jj=linear_sum_assignment(costs)
    matched=[dict(left_handle=left[i]['handle'],right_handle=right[j]['handle'],deviation_mm=float(costs[i,j]))
             for i,j in zip(ii,jj) if costs[i,j]<=.05]
    return dict(left_id=a['id'],right_id=b['id'],panel=panel_number,left_objects=len(left),right_objects=len(right),
                matched_after_translation=matched,tolerance_mm=.05,
                method='Сравнение координат контуров после переноса к общему началу; без изменения масштаба или поворота. Это объекты CAD, не ведомость деталей.')


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    data=drawings.load('data/yandex_drawings/verified/dataset.json')
    rows=[r for r in data['rows'] if r['form_code']=='straight' and
          ((r['width_mm']==700 and r['depth_mm']<=1200) or r['width_mm'] in (1400,1500,1600))]
    one=lambda w,d:next(r for r in rows if r['width_mm']==w and r['depth_mm']==d)
    comparisons=[compare(one(1400,1200),one(1400,1300),p) for p in (1,2,3)]
    for p in comparisons[1:]:
        assert len(p['matched_after_translation'])==p['left_objects']==p['right_objects']
    evidence=[]
    for row in rows:
        extracted=drawings.load(Path('data/yandex_drawings/blobs')/row['sources'][0]['sha256']/'extracted.json')
        labels=[t for t in extracted['texts'] if t.get('space')==2 and ('ткань' in t['text'].lower() or 'заказ' in t['text'].lower())]
        allocations=[]
        for panel in sorted(row['evidence']['layouts'],key=lambda p:p['panel']):
            near=[t for t in labels if t.get('point') and abs(t['point'][0]-panel['point'][0])<600
                  and -300<panel['point'][1]-t['point'][1]<800]
            allocations.append(dict(panel=panel['panel'],length_m=panel['cloth'][0]['length_m'],
                title_handle=panel['title_handle'],cloth_handle=panel['cloth'][0]['handle'],nearby_labels=near))
        evidence.append(dict(id=row['id'],label=row['label'],style=row['style'],sources=row['sources'],usage_m=row['usage_m'],panels=allocations))
    combo=next(r for r in evidence if r['id']==one(700,1000)['id'])
    assert any('88' in t['text'] for t in combo['panels'][0]['nearby_labels'])
    assert any('21' in t['text'] for t in combo['panels'][1]['nearby_labels'])
    findings=[
        'Подтверждена ошибка отбора: 700 × 1000 — файл «комбо», заказ 10977. У П1 подписано «Вельвет люкс 88», 2,25 м; у П2 — «Вельвет люкс 21», 2,05 м. Сумма 4,30 м верна для двух обозначений ткани, но запись нельзя считать обычным однотканевым исполнением. Это ошибка классификации, а не арифметики расхода.',
        '700 × 900 и 700 × 1200 имеют по два полотна 2,45 + 1,20 = 3,65 м. Контуры увеличиваются по глубине, но подписанный погонаж сохраняется. У комбо детали распределены между полотнами иначе; доказать одинаковый состав комплектов по одним неназванным контурам нельзя.',
        '1400 × 1200 и 1400 × 1300: объекты П2 совпадают после переноса (8 из 8), объекты П3 также совпадают (6 из 6, без вырожденной линии). На П1 меняются контуры, например размер 599 × 982 становится 599 × 1082 мм. Расход меняется только на П1: 2,50 → 2,52 м, общий 6,42 → 6,44 м.',
        '1600 × 1200 сохраняет похожую схему трёх полотен, с более широкими основными контурами: например 599 → 665 мм и 679 → 745 мм. Длины полотен относительно 1400 × 1200 увеличены на 0,20 м каждая: 2,70 + 2,20 + 2,12 = 7,02 м. Ошибки суммирования или лишнего четвёртого полотна не обнаружено.',
        'У 1500 × 1000 также три полотна и расход 6,20 м, но часть контуров находится на других полотнах, а поперечные размеры меньше: например 632 × 782 мм против 599 × 982 мм у 1400 × 1200. Это не сравнение при одинаковой глубине. Одинаковое число полотен само по себе не подтверждает одинаковую комплектацию.'
    ]
    report=dict(source_dataset_hash=data['dataset_hash'],rows=evidence,comparisons=comparisons,findings=findings,
        limitation='Полной подписанной ведомости деталей в этих файлах нет. Число объектов CAD включает линии стёжки; его нельзя выдавать за количество деталей. Геометрия сравнивается в принятом масштабе CAD 1 единица = 1 мм.')
    (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    drawings.OUT=OUT
    preview=[dict(r) for r in rows[:3]]
    preview[1]['label']+=' · Комбо: П1 — Вельвет люкс 88; П2 — Вельвет люкс 21'
    drawings.proof(preview,'single-seat.png');drawings.proof(rows[3:],'two-seat.png')
    print(json.dumps(dict(rows=len(rows),comparisons=[dict(panel=c['panel'],matches=len(c['matched_after_translation']),left=c['left_objects'],right=c['right_objects']) for c in comparisons]),ensure_ascii=False))


if __name__=='__main__': main()
