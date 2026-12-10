"""Build a reviewable product/material register from extracted drawing evidence.

No 1C values or ML predictions are used. A declared length is not actual usage.
Alternative layouts, materials, sources and revisions are never added together.
"""
import collections, hashlib, html, json, re, sqlite3
from pathlib import Path
from datetime import datetime, timezone
from extract_drawing_catalog import ROOT, OUT, FAMILY, PAIR, parameters, clean

STAGE = re.compile(r'ст[её]жк|раскладк|схема|полл?отно|расход|холл?кон', re.I)
CLOTH = re.compile(r'полл?отно\s*(?:(\d{1,2})\s*[-:–.]?\s+|(?:(\d{1,2})\s*[-:–]))?[-:–]?\s*(\d{1,4}(?:[.,]\d+)?)\s*[xх×*]\s*(\d{2,4}(?:[.,]\d+)?)', re.I)
USAGE = re.compile(r'расход\s*(?:ткани\s*)?[:;=\-–]?\s*(\d+(?:[.,]\d+)?)\s*м', re.I)
PANEL = re.compile(r'\bП\s*(\d+)\b', re.I)

def number(s): return float(s.replace(',', '.'))

def shorthand_for(text):
    # X100 in "140 x 100" is a dimension, not a material abbreviation.
    for m in re.finditer(r'\bх\s*[123]00\b',text,re.I):
        if PAIR.search(text[:m.start()]):return m
    return None

def product_title(text):
    title = STAGE.split(text, maxsplit=1)[0]
    shorthand=shorthand_for(title)
    if shorthand:title=title[:shorthand.start()]
    title = re.sub(r'^\s*[.\s]*(?:\d+(?:\.\d+)*[.)]\s*)?', '', title)
    title = PANEL.sub('', title)
    return clean(title)

def annotations(text):
    lower = text.lower().replace('ё','е')
    variant = re.search(r'вариант\s*(\d+)', lower)
    material = re.search(r'(?:холл?кон|синтепон|спанбонд|ппу|нпэ|войлок)\s*\d*', lower)
    shorthand = shorthand_for(STAGE.split(lower,maxsplit=1)[0])
    role = 'компаньон (низ)' if 'компаньон' in lower else 'основа (верх)' if 'основа' in lower else None
    stage = 'стёжка' if 'стежк' in lower else 'раскладка' if 'раскладк' in lower else None
    side = 'левый' if re.search(r'\bлев', lower) else 'правый' if re.search(r'\bправ', lower) else None
    # Keep explicit fabric names only; dimensions and material consumption are not names.
    fabric = re.search(r'(?<!расход )\bткань\s*[:=]\s*([^\n;]+)', text, re.I)
    return dict(variant=variant[1] if variant else None, material=material[0] if material else shorthand[0]+' (назначение не уточнено)' if shorthand else 'обивка / не уточнено',
                material_role=role, stage=stage, side=side, fabric=fabric[1].strip() if fabric else None)

def observation(entry, path):
    raw = entry['text']; title = product_title(raw)
    p = parameters(title, path)
    a = annotations(raw)
    p.update(a)
    explicit = [number(m[1]) for m in USAGE.finditer(raw)]
    panels = []
    pnum = PANEL.search(raw)
    for m in CLOTH.finditer(raw):
        length, width = number(m[3]), number(m[4])
        # Mixed units cannot safely be guessed (e.g. "800 x 140").
        scale = 10 if max(length,width)<500 and min(length,width)>=10 else 1 if min(length,width)>=500 else None
        panels.append(dict(panel=int(m[1] or m[2]) if m[1] or m[2] else int(pnum[1]) if pnum else None,
                           raw_size=[length,width], length_m=length*scale/1000 if scale else None,
                           width_mm=width*scale if scale else None,
                           unit_basis='см → мм' if scale==10 else 'мм' if scale==1 else 'неоднозначные единицы'))
    p.update(raw_text=raw, handle=entry.get('handle'), point=entry.get('point'), space=entry.get('space'),
             explicit_usage_m=explicit, panels=panels, evidence_type='drawing_text')
    return p

def config_key(p):
    # Preserve descriptive options (e.g. standard/extended), while normalizing punctuation.
    label = PANEL.sub('', p['label'].lower())
    label = re.sub(r'[^а-яa-z0-9]+',' ',label).strip()
    return (label, p['width_mm'],p['depth_mm'],p['height_mm'],p['category'],p['construction_type'],p['side'])

def grouping_key(p):
    return (*config_key(p),p['variant'],p['material'],p['material_role'],p['stage'])

def nearby_panel_caption(o, observations):
    """Link a separate cloth-size subtitle to its adjacent numbered product title.

    CAD coordinates have Y upwards. Require close, vertically aligned text and
    a clearly separated runner-up; never just take the nearest item anywhere.
    """
    if not o['panels'] or not o.get('point'):return None
    candidates=[]
    for caption in observations:
        match=PANEL.search(caption['raw_text'])
        if not match or caption['panels'] or not caption.get('point') or caption.get('space')!=o.get('space'):continue
        dx=abs(caption['point'][0]-o['point'][0]);dy=caption['point'][1]-o['point'][1]
        if dx<=250 and 0<=dy<=800:
            candidates.append((dx*dx+dy*dy,caption,int(match[1])))
    candidates.sort(key=lambda c:c[0])
    if not candidates or len(candidates)>1 and candidates[1][0]<=4*candidates[0][0]:return None
    return candidates[0][1:]

def summarize(group):
    first = group[0]
    result = {k:v for k,v in first.items() if k not in ('raw_text','handle','point','space','panels','explicit_usage_m')}
    result['evidence'] = [{k:o.get(k) for k in ('raw_text','handle','point','space','explicit_usage_m','panels','association')} for o in group]
    values = sorted(set(v for o in group for v in o['explicit_usage_m']))
    result['declared_usage_m'] = values[0] if len(values)==1 else None
    result['declared_values_m'] = values
    panels = [p for o in group for p in o['panels']]
    numbered = collections.defaultdict(list)
    for p in panels: numbered[p['panel']].append(p)
    notes = []
    total = None
    if panels:
        if None not in numbered:
            nums = sorted(numbered)
            consistent = all(len({(p['length_m'],p['width_mm']) for p in ps})==1 for ps in numbered.values())
            known = all(p['length_m'] is not None for p in panels)
            if consistent and known and nums==list(range(1,max(nums)+1)):
                total = sum(ps[0]['length_m'] for ps in numbered.values())
                notes.append('Сумма подписей П1…П'+str(max(nums))+'; каждое полотно учтено один раз. Полнота комплекта и кратность не подтверждены.')
            else: notes.append('Номера полотен неполные, повторены с разными размерами или единицы неоднозначны; сумма не рассчитана.')
        elif len(panels)==1 and panels[0]['length_m'] is not None:
            total = panels[0]['length_m']
            notes.append('Длина одного подписанного полотна; комплектность требует проверки.')
        else: notes.append('Есть несколько полотен без уникальных номеров; автоматически не суммированы.')
    result['panel_total_m'] = round(total,6) if total is not None else None
    result['panel_count'] = len(numbered) if None not in numbered else len(panels)
    result['fabric_widths_mm'] = sorted(set(p['width_mm'] for p in panels if p['width_mm'] is not None))
    if len(values)>1: notes.append('Противоречащие подписи расхода: '+', '.join(map(str,values))+' м.')
    if len(values)==1: notes.append('Расход переписан из подписи чертежа; фактическое списание не подтверждено.')
    if total is not None and len(values)==1 and abs(total-values[0])>0.015:
        notes.append('Расход в подписи отличается от суммы полотен.')
    if not values and total is None: notes.append('Расход на изделие не установлен.')
    result['notes'] = ' '.join(notes)
    result['review_status'] = 'needs_review'
    result['actual_usage_m'] = None
    return result

def rows_for_source(item, evidence):
    if evidence.get('status')=='spreadsheet_read':return [],[]
    observations=[]; unassigned=[]
    for entry in evidence.get('manual_observations',[]):
        o=observation(entry,item['path']);o.update(entry.get('parameters',{}));o['evidence_type']='visual_drawing'
        observations.append(o)
    for entry in evidence.get('texts',[]):
        raw=entry['text']; title=product_title(raw)
        o=observation(entry,item['path'])
        if title and FAMILY.search(title): observations.append(o)
        elif o['panels'] or o['explicit_usage_m']: unassigned.append(o)
    # Use the filename only when the drawing has no identifiable product caption.
    if not observations:
        p=observation({'text':Path(item['name']).stem},item['path'])
        if not p['label']:p['label']=Path(item['name']).stem
        p['evidence_type']='filename';p['raw_text']='Имя файла: '+item['name']
        observations=[p]
    groups=collections.defaultdict(list)
    for o in observations: groups[grouping_key(o)].append(o)
    remaining=[]
    for o in unassigned:
        nearby=nearby_panel_caption(o,observations)
        if nearby:
            caption,panel=nearby
            for p in o['panels']:
                if p['panel'] is None:p['panel']=panel
            o['association']='Полотно сопоставлено с соседним заголовком П'+str(panel)+' по координатам; объект заголовка '+str(caption.get('handle'))+'.'
            groups[grouping_key(caption)].append(o)
            continue
        # Standalone values can be associated only with an unambiguous product/layout.
        options=[k for k,g in groups.items() if all(not o[attr] or o[attr]==g[0][attr]
                    for attr in ('variant','material_role','stage')) and
                    o['material']==g[0]['material']]
        if len(options)==1:
            o['association']='Отдельная подпись в файле с единственным подходящим изделием/вариантом; требует проверки'
            groups[options[0]].append(o)
        else:
            remaining.append(o)
    return [summarize(g) for g in groups.values()],remaining

def main():
    downloads=json.loads((OUT/'downloads.json').read_text(encoding='utf-8'))
    all_rows=[];unassigned=[];files=[];stats=collections.Counter()
    with sqlite3.connect(ROOT/'monitor/runtime/checks.sqlite3') as pilot_db:
        pilot_db.row_factory=sqlite3.Row
        pilots={r['source_sha256']:dict(r) for r in pilot_db.execute('SELECT * FROM drawing_summary')}
    for d in downloads['files']:
        ep=Path(d['local_path']).parent/'extracted.json'
        e=json.loads(ep.read_text(encoding='utf-8')) if ep.exists() else {'status':'not_extracted'}
        for item in d['sources']:
            suffix=Path(item['name']).suffix.lower();stats[e['status']]+=1
            source=dict(source_path=item['path'],source_name=item['name'],sha256=d['sha256'],
                        is_backup=suffix=='.bak',extension=suffix,extraction_status=e['status'],
                        modified=item.get('modified'),evidence_path=str(ep), dimension_count=len(e.get('dimensions',[])))
            source['source_texts']=[t['text'] for t in e.get('texts',[])]
            source['read_error']=e.get('error') or e.get('note')
            files.append(source)
            rows,loose=rows_for_source(item,e)
            for row in rows:
                row.update(source)
                filename_params=parameters(Path(item['name']).stem,item['path'])
                conflicts=[key for key in ('width_mm','depth_mm') if row[key] is not None and filename_params[key] is not None and row[key]!=filename_params[key]]
                row['dimension_conflict']=bool(conflicts)
                row['filename_dimensions']={key:filename_params[key] for key in ('width_mm','depth_mm','height_mm')}
                if conflicts:row['notes']+=' Размер в подписи отличается от имени файла; нужно сверить изделие.'
                row['geometry_conflict']=False
                if d['sha256'] in pilots:
                    pilot=pilots[d['sha256']]
                    row['notes']+=' Проверка геометрии: '+pilot['review_notes']+' Сумма измерений раскладок: '+str(round(pilot['measured_total_m'],3))+' м.'
                    row['measured_layout_total_m']=pilot['measured_total_m']
                    row['geometry_conflict']=True
                identity=json.dumps([item['path'],grouping_key(row)],ensure_ascii=False)
                row['id']=hashlib.sha256(identity.encode()).hexdigest()[:24]
                all_rows.append(row)
            for o in loose:unassigned.append({**o,**source})
    con=sqlite3.connect(ROOT/'monitor/runtime/checks.sqlite3',timeout=30)
    con.executescript('''
      CREATE TABLE IF NOT EXISTS drawing_product_register (
        id TEXT PRIMARY KEY, source_path TEXT NOT NULL, source_sha256 TEXT NOT NULL,
        product_label TEXT NOT NULL, category TEXT, construction_type TEXT, is_corner INTEGER,
        width_mm REAL,depth_mm REAL,height_mm REAL,seats INTEGER,side TEXT,comfort TEXT,
        variant TEXT,material TEXT,material_role TEXT,stage TEXT,fabric_name TEXT,
        declared_usage_m REAL,panel_total_m REAL,actual_usage_m REAL,
        is_backup INTEGER,review_status TEXT NOT NULL,payload_json TEXT NOT NULL,indexed_at TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS drawing_unassigned_evidence (
        source_path TEXT NOT NULL,handle TEXT,payload_json TEXT NOT NULL);
    ''')
    now=datetime.now(timezone.utc).isoformat()
    with con:
        con.execute("DELETE FROM drawing_product_register WHERE review_status='needs_review'")
        con.execute('DELETE FROM drawing_unassigned_evidence')
        for r in all_rows:
            vals=[r['id'],r['source_path'],r['sha256'],r['label'],r['category'],r['construction_type'],r['is_corner'],
                  r['width_mm'],r['depth_mm'],r['height_mm'],r['seats'],r['side'],r['comfort'],r['variant'],r['material'],
                  r['material_role'],r['stage'],r['fabric'],r['declared_usage_m'],r['panel_total_m'],None,
                  int(r['is_backup']),'needs_review',json.dumps(r,ensure_ascii=False),now]
            con.execute('INSERT OR IGNORE INTO drawing_product_register VALUES ('+','.join('?' for _ in vals)+')',vals)
        con.executemany('INSERT INTO drawing_unassigned_evidence VALUES (?,?,?)',
                        [(r['source_path'],r['handle'],json.dumps(r,ensure_ascii=False)) for r in unassigned])
    con.close()
    # Identical extracted evidence is shown once, with all source references retained.
    display={}
    for r in sorted(all_rows,key=lambda x:x['is_backup']):
        key=json.dumps([grouping_key(r),r['declared_values_m'],r['panel_total_m'],r['fabric_widths_mm'],
                        sorted(o['raw_text'] for o in r['evidence'])],ensure_ascii=False,sort_keys=True)
        if key not in display:display[key]={**r,'sources':[]}
        display[key]['sources'].append({k:r[k] for k in ('source_path','source_name','is_backup','sha256')})
        if not r['is_backup']:display[key]['is_backup']=False
    records=list(display.values())
    current=[r for r in records if not r['is_backup'] and r['category']!='деталь' and r['evidence_type']!='filename']
    stats=dict(stats, source_files=len(files),source_records=len(all_rows),display_records=len(records),
               unassigned_annotations=len(unassigned),with_usage=sum(r['declared_usage_m'] is not None or r['panel_total_m'] is not None for r in records),
               with_two_sizes=sum(r['width_mm'] is not None and r['depth_mm'] is not None for r in records),
               current_product_rows=len(current),current_with_usage=sum(r['declared_usage_m'] is not None or r['panel_total_m'] is not None for r in current))
    (OUT/'french_register.json').write_text(json.dumps({'stats':stats,'records':records,'unassigned':unassigned,'files':files},ensure_ascii=False,indent=2),encoding='utf-8')
    template=(ROOT/'scripts/french_register_template.html').read_text(encoding='utf-8')
    payload=json.dumps({'stats':stats,'records':records,'unassigned':unassigned,'files':files},ensure_ascii=False).replace('<','\\u003c')
    (OUT/'Французы — параметры и ткань.html').write_text(template.replace('__DATA__',payload),encoding='utf-8')
    print(json.dumps(stats,ensure_ascii=True))

if __name__=='__main__':main()
