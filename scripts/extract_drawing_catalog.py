"""Extract CAD evidence locally, then build a conservative parameter catalog."""
import collections,concurrent.futures,hashlib,html,json,re,sqlite3,subprocess,sys
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'data/yandex_drawings'
sys.path.insert(0,str(ROOT/'.cache/cad/pythonlibs'))
import ezdxf
from ezdxf.tools.text import plain_mtext
FAMILY=re.compile(r'франц|фраццуз|де\s*франс|\bфр\b|franc|franz',re.I)
PAIR=re.compile(r'(?<!\d)(\d{2,4}(?:[.,]\d+)?)\s*[xх×*]\s*(\d{2,4}(?:[.,]\d+)?)(?:\s*[xх×*]\s*(\d{2,4}(?:[.,]\d+)?))?',re.I)
COMPONENT=re.compile(r'подлок|подуш|наклад|спинк|спигнк|сидень|царг|бочок|детал|кондуктор|лекал|нпэ|ппу|поясниц|подиум|матрас',re.I)

def extract(download):
    source=Path(download['local_path']);target=source.parent/'extracted.json'
    if target.exists():return
    result={'sha256':download['sha256'],'texts':[],'dimensions':[],'status':'unsupported','units':None}
    try:
        header=source.read_bytes()[:16]
        if header.startswith(b'AC10'):
            raw=source.parent/'dwg.json'
            run=subprocess.run([str(ROOT/'.cache/cad/libredwg/dwgread.exe'),'-O','JSON','-o',str(raw),str(source)],capture_output=True,timeout=90)
            result['converter_exit_code']=run.returncode
            result['converter_log']=run.stderr.decode('utf-8',errors='replace')[-2500:]
            if not raw.exists():raise ValueError('DWG conversion produced no JSON')
            data=json.loads(raw.read_text(encoding='utf-8'))
            result['units']=data.get('HEADER',{}).get('INSUNITS')
            for entity in data.get('OBJECTS',[]):
                kind=entity.get('entity','')
                if kind in ('TEXT','MTEXT','ATTRIB','ATTDEF'):
                    text=entity.get('text',entity.get('text_value',entity.get('default_value','')))
                    if text:
                        result['texts'].append({'text':plain_mtext(text),'raw':text,'point':entity.get('ins_pt'),
                                                'handle':str(entity.get('handle',[None])[-1]),'space':entity.get('entmode')})
                if kind.startswith('DIMENSION'):
                    result['dimensions'].append({'kind':kind,'measurement':entity.get('act_measurement'),
                       'override':entity.get('user_text'),'handle':str(entity.get('handle',[None])[-1]),
                       'start':entity.get('xline1_pt'),'end':entity.get('xline2_pt')})
            result['status']='parsed' if run.returncode==0 else 'parsed_with_warnings'
        elif source.suffix.lower()=='.dxf' or b'SECTION' in source.read_bytes()[:2048]:
            doc=ezdxf.readfile(source);result['units']=doc.units
            for layout in doc.layouts:
                for entity in layout:
                    entities=[entity]
                    if entity.dxftype()=='INSERT':
                        entities.extend(entity.attribs)
                        try:entities.extend(entity.virtual_entities())
                        except Exception:pass
                    for e in entities:
                        kind=e.dxftype()
                        if kind in ('MTEXT','TEXT','ATTRIB','ATTDEF'):
                            text=e.plain_text() if kind=='MTEXT' else e.dxf.get('text','')
                            if text:result['texts'].append({'text':text,'handle':e.dxf.get('handle'),
                                                          'point':list(e.dxf.get('insert',(0,0,0))),'space':layout.name})
                        if kind=='DIMENSION':
                            try:measurement=float(e.get_measurement())
                            except Exception:measurement=None
                            result['dimensions'].append({'kind':kind,'measurement':measurement,'override':e.dxf.get('text'),'handle':e.dxf.get('handle')})
            result['status']='parsed'
        else:result['note']='Content needs a format-specific reader; filename and folder parameters retained.'
    except Exception as exc:
        result['status']='error';result['error']=type(exc).__name__+': '+str(exc)[:600]
    target.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')

def clean(text):
    return re.sub(r'\s+',' ',text.replace('ё','е')).strip(' ._')

def parameters(label,path):
    name=clean(label);lower=name.lower();context=path.lower().replace('ё','е')
    is_component=bool(COMPONENT.search(name))
    category='деталь' if is_component else 'пуф' if 'пуф' in lower or '/пуф/' in context else 'кресло' if 'кресл' in lower else 'диван/модуль'
    scope=lower+' '+context
    shape='не определено';corner=None;shape_basis='Недостаточно данных'
    if re.search(r'п\s*[- ]?\s*обр|п-образ',scope):shape='П-образный';corner=1
    elif 'углов' in scope or 'угл.' in scope:shape='угловой';corner=1
    elif 'эркер' in scope:shape='эркерный'
    elif 'полукруг' in scope or 'круглый' in scope:shape='полукруглый/круглый'
    elif 'арку' in scope or '/арка' in scope:shape='дугообразный'
    elif 'прямой' in scope:shape='прямой';corner=0
    elif category=='пуф':shape='пуф';corner=0
    elif category=='кресло':shape='кресло';corner=0
    elif ('/двухместный/' in context or '/трехместный/' in context or '/одноместные/' in context) and not is_component:
        shape='прямой';corner=0
    if shape!='не определено':shape_basis='По тексту и контексту папки; геометрическая проверка не выполнена'
    seats=None
    for word,count in [('одномест',1),('двухмест',2),('трехмест',3),('четырехмест',4)]:
        if word in scope:seats=count;break
    seat_match=re.search(r'(?<!\d)([1-9])\s*(?:-\s*)?(?:х\s*)?(?:-\s*)?(?:м\b|мест)',lower)
    if seat_match:seats=int(seat_match[1])
    # Never confuse a cloth size on the next line with product dimensions.
    product_text=re.split(r'пол[о]?лотно|полотно|расход',name,flags=re.I)[0]
    pair=PAIR.search(product_text)
    raw=[];notes=[];scaled=[]
    if pair:raw=[float(v.replace(',','.')) for v in pair.groups() if v]
    elif not is_component:
        stripped=re.sub(r'(?<!\d)\d\s*(?:-\s*)?(?:х\s*)?(?:-\s*)?(?:м\.?|местный)', '',product_text,flags=re.I)
        single=re.search(r'(?:француз|фр\.?|одноместный|двухместный|трехместный|местный|слим|угловой|пуф)\D{0,45}(\d{2,4})(?!\d)',stripped,re.I)
        if not single:single=re.search(r'\bм[.\s]+(\d{2,4})(?!\d)',stripped,re.I)
        if single:raw=[float(single[1])]
    if raw:
        if is_component:notes.append('Размеры относятся к детали; не перенесены в габариты изделия')
        elif min(raw)<500<=max(raw):notes.append('Смешанный масштаб/возможная опечатка в размерах; значения не нормализованы')
        else:
            factor=10 if max(raw)<500 else 1
            scaled=[v*factor for v in raw]
            notes.append('Размеры из подписи; '+('см → мм' if factor==10 else 'трактуются как мм')+'; требуют проверки')
    else:notes.append('Габариты изделия не найдены в подписи')
    return dict(label=name,category=category,construction_type=shape,is_corner=corner,construction_basis=shape_basis,
                seats=seats,width_mm=scaled[0] if scaled else None,depth_mm=scaled[1] if len(scaled)>1 else None,
                height_mm=scaled[2] if len(scaled)>2 else None,raw_size=raw,dimensions_basis='; '.join(notes),
                comfort='Премиум' if 'премиум' in scope else 'Комфорт' if 'комфорт' in scope else None)

def candidates(item,evidence):
    filename=Path(item['name']).stem
    labels=[(filename,'filename',None)]
    for entry in evidence.get('texts',[]):
        # A drawing can contain several configurations; keep each product caption.
        for line in entry['text'].splitlines():
            if FAMILY.search(line) and len(line)<350 and not re.search(r'полотно|поллотно',line,re.I):
                labels.append((line,'drawing_text',entry.get('handle')))
    results={}
    for label,basis,handle in labels:
        p=parameters(label,item['path']);p.update(evidence_type=basis,evidence_handle=handle)
        normalized=clean(re.sub(r'\bП\s*\d+\b|\bпол[о]?лотно\s*\d+\b','',p['label'],flags=re.I)).lower()
        if normalized not in results or basis=='drawing_text':results[normalized]=p
    return list(results.values())

def build_catalog():
    matches=json.loads((OUT/'name_matches.json').read_text(encoding='utf-8'))
    downloads=[json.loads(line) for line in (OUT/'downloads.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
    by_path={s['path']:d for d in downloads for s in d['sources']}
    con=sqlite3.connect(ROOT/'monitor/runtime/checks.sqlite3',timeout=30)
    con.executescript('''
    CREATE TABLE IF NOT EXISTS drawing_catalog_files (
      source_path TEXT PRIMARY KEY, source_name TEXT NOT NULL, sha256 TEXT, modified TEXT, size_bytes INTEGER,
      local_path TEXT, extension TEXT, is_backup INTEGER, extraction_status TEXT NOT NULL, evidence_path TEXT,
      metadata_json TEXT NOT NULL, indexed_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS drawing_catalog_cases (
      source_path TEXT NOT NULL, candidate_index INTEGER NOT NULL, label TEXT NOT NULL, category TEXT,
      construction_type TEXT, is_corner INTEGER, seats INTEGER, width_mm REAL, depth_mm REAL, height_mm REAL,
      comfort TEXT, raw_size_json TEXT, dimensions_basis TEXT, construction_basis TEXT,
      evidence_type TEXT,evidence_handle TEXT, review_status TEXT NOT NULL DEFAULT 'needs_review',
      PRIMARY KEY(source_path,candidate_index));
    ''')
    report=[];stats=collections.Counter();timestamp=datetime.now(timezone.utc).isoformat()
    with con:
        for item in matches:
            if item['type']!='file':continue
            extension=Path(item['name']).suffix.lower();download=by_path.get(item['path'],{})
            evidence_path=Path(download['local_path']).parent/'extracted.json' if download.get('local_path') else None
            evidence=json.loads(evidence_path.read_text(encoding='utf-8')) if evidence_path and evidence_path.exists() else {}
            status=evidence.get('status',download.get('status','metadata_only'))
            if extension in ('.log','.dwl','.dwl2'):status='service_file'
            stats[status]+=1
            con.execute('INSERT OR REPLACE INTO drawing_catalog_files VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                        (item['path'],item['name'],download.get('sha256',item.get('sha256')),item.get('modified'),item.get('size'),
                         download.get('local_path'),extension,int(extension=='.bak'),status,str(evidence_path) if evidence_path else None,
                         json.dumps(item,ensure_ascii=False),timestamp))
            if status=='service_file':continue
            for index,case in enumerate(candidates(item,evidence)):
                existing=con.execute('SELECT review_status FROM drawing_catalog_cases WHERE source_path=? AND candidate_index=?',(item['path'],index)).fetchone()
                if not existing or existing[0]=='needs_review':
                    con.execute('INSERT OR REPLACE INTO drawing_catalog_cases VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       (item['path'],index,case['label'],case['category'],case['construction_type'],case['is_corner'],case['seats'],
                        case['width_mm'],case['depth_mm'],case['height_mm'],case['comfort'],json.dumps(case['raw_size']),
                        case['dimensions_basis'],case['construction_basis'],case['evidence_type'],case['evidence_handle'],'needs_review'))
                report.append({**case,'source_path':item['path'],'source_name':item['name'],'extension':extension,'is_backup':extension=='.bak','extraction_status':status})
    con.close()
    (OUT/'catalog.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    (OUT/'catalog_stats.json').write_text(json.dumps(dict(stats),indent=2),encoding='utf-8')
    print(json.dumps({'files':dict(stats),'cases':len(report),'with_width':sum(c['width_mm'] is not None for c in report)},ensure_ascii=True),flush=True)

def main():
    downloads=[json.loads(line) for line in (OUT/'downloads.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
    ready=[d for d in downloads if d['status']=='downloaded' and not (Path(d['local_path']).parent/'extracted.json').exists()]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for n,_ in enumerate(pool.map(extract,ready),1):
            if n%50==0 or n==len(ready):print(json.dumps({'extracted':n,'total_ready':len(ready)}),flush=True)
    if '--build' in sys.argv:build_catalog()

if __name__=='__main__':main()
