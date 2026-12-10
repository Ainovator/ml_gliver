"""Drawing evidence kept separately from 1C checks and training targets."""
import json
from datetime import datetime, timezone
from drawing_dimensions import apply_dimension_reviews
from drawing_usage import apply_usage_reviews
from verified_drawings import reviewed_forms


def straight_drawing_catalog(con, *, usage_reviews=True):
    """Dashboard data from drawing evidence, independent of 1C and model outputs."""
    exists=con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='drawing_product_register'").fetchone()
    if not exists:return {'rows':[], 'ready':False}
    groups={}
    for (payload,) in con.execute("SELECT payload_json FROM drawing_product_register WHERE construction_type='прямой' AND category='диван/модуль' AND is_backup=0"):
        r=json.loads(payload)
        if r.get('evidence_type') not in ('drawing_text','visual_drawing'):continue
        if r.get('material')!='обивка / не уточнено' or r.get('material_role'):continue
        dimension_comparisons=[]
        if r.get('dimension_conflict'):
            filename_dimensions=r.get('filename_dimensions') or {}
            dimension_comparisons.append({'source_name':r['source_name'],
                'drawing':{'length_mm':r.get('width_mm'),'depth_mm':r.get('depth_mm')},
                'filename':{'length_mm':filename_dimensions.get('width_mm'),'depth_mm':filename_dimensions.get('depth_mm')}})
        key=json.dumps([r['sha256'],r['label'],r.get('variant'),r.get('stage')],ensure_ascii=False)
        if key in groups:
            groups[key]['sources'].append({'name':r['source_name'],'path':r['source_path']})
            groups[key]['dimension_comparisons'].extend(dimension_comparisons)
            if dimension_comparisons:
                warning='Размеры в чертеже и имени файла различаются'
                if warning not in groups[key]['conflicts']:groups[key]['conflicts'].append(warning)
                groups[key]['plot_eligible']=False
            continue
        declared=r.get('declared_usage_m');panels=r.get('panel_total_m')
        conflicts=[]
        if r.get('dimension_conflict'):conflicts.append('Размеры в чертеже и имени файла различаются')
        if r.get('geometry_conflict'):conflicts.append('Размеры полотна в подписи и геометрии различаются')
        if len(r.get('declared_values_m',[]))>1:conflicts.append('Несколько разных подписей расхода')
        if declared is not None and panels is not None and abs(declared-panels)>.015:
            conflicts.append('Подпись расхода отличается от суммы полотен')
        usage=declared if declared is not None else panels
        # A lone unnumbered panel is not enough to establish a sofa's complete upholstery.
        partial=declared is None and (r.get('panel_count',0)<2 or panels is None)
        row={k:r.get(k) for k in ('id','label','width_mm','depth_mm','height_mm','seats','comfort','fabric','variant','stage',
                                   'declared_usage_m','panel_total_m','panel_count','fabric_widths_mm','notes','dimensions_basis','construction_basis','evidence','measured_layout_total_m')}
        # Original drawing order: frontal width (called length in the UI), then depth.
        # Preserve the extraction payload; expose explicit dimensions to the dashboard.
        row.update(length_mm=r.get('width_mm'),depth_mm=r.get('depth_mm'),dimension_comparisons=dimension_comparisons,source_sha256=r['sha256'])
        row['depth_source']='drawing' if row['depth_mm'] is not None else 'unknown'
        row.update(usage_m=usage,usage_basis='declared' if declared is not None else 'panels' if panels is not None else None,
                   conflicts=conflicts,partial=partial,plot_eligible=bool(usage is not None and usage>0 and row['length_mm'] and not partial and not conflicts),
                   sources=[{'name':r['source_name'],'path':r['source_path']}])
        groups[key]=row
    rows=list(groups.values())
    reviewed_forms(con, rows)
    rows=[r for r in rows if r.get('reviewed_form', {}).get('code', 'straight') in ('straight', 'unknown')]
    apply_dimension_reviews(con, rows)
    if usage_reviews:
        apply_usage_reviews(con, rows)
    rows=sorted(rows,key=lambda r:(r['length_mm'] is None,r['length_mm'] or 0,r['depth_mm'] or 0,r['label']))
    return {'ready':True,'rows':rows,'counts':{'rows':len(rows),'plot_rows':sum(r['plot_eligible'] for r in rows),
              'conflicts':sum(bool(r['conflicts']) for r in rows),'missing_usage':sum(r['usage_m'] is None for r in rows)}}


def initialize_drawings(con):
    con.execute('PRAGMA foreign_keys=ON')
    con.executescript('''
    CREATE TABLE IF NOT EXISTS drawing_records (
        id INTEGER PRIMARY KEY,
        source_sha256 TEXT NOT NULL UNIQUE CHECK(length(source_sha256)=64),
        source_name TEXT NOT NULL,
        source_location TEXT NOT NULL,
        archived_path TEXT NOT NULL,
        preview_path TEXT,
        product_name TEXT NOT NULL,
        size_label TEXT,
        product_width_mm REAL CHECK(product_width_mm>0),
        product_depth_mm REAL CHECK(product_depth_mm>0),
        product_height_mm REAL CHECK(product_height_mm>0),
        dimensions_basis TEXT NOT NULL,
        fabric_name TEXT,
        comfort TEXT,
        review_status TEXT NOT NULL DEFAULT 'needs_review'
            CHECK(review_status IN ('needs_review','verified','rejected')),
        approved_consumption_m REAL CHECK(approved_consumption_m>0),
        actual_consumption_m REAL CHECK(actual_consumption_m>0),
        actual_consumption_evidence TEXT,
        review_notes TEXT NOT NULL,
        assumptions TEXT NOT NULL,
        imported_at TEXT NOT NULL,
        reviewed_at TEXT,
        CHECK(review_status!='verified' OR
              (approved_consumption_m IS NOT NULL AND reviewed_at IS NOT NULL)),
        CHECK(actual_consumption_m IS NULL OR
              (actual_consumption_evidence IS NOT NULL AND length(trim(actual_consumption_evidence))>0))
    );
    CREATE TABLE IF NOT EXISTS drawing_layouts (
        id INTEGER PRIMARY KEY,
        drawing_id INTEGER NOT NULL REFERENCES drawing_records(id),
        layout_name TEXT NOT NULL,
        declared_length_mm REAL CHECK(declared_length_mm>0),
        declared_width_mm REAL CHECK(declared_width_mm>0),
        measured_length_mm REAL CHECK(measured_length_mm>0),
        measured_width_mm REAL CHECK(measured_width_mm>0),
        copies INTEGER NOT NULL DEFAULT 1 CHECK(copies>0),
        copies_confirmed INTEGER NOT NULL DEFAULT 0 CHECK(copies_confirmed IN (0,1)),
        evidence_json TEXT NOT NULL,
        review_status TEXT NOT NULL CHECK(review_status IN ('needs_review','verified','rejected')),
        review_notes TEXT NOT NULL,
        UNIQUE(drawing_id,layout_name)
    );
    CREATE VIEW IF NOT EXISTS drawing_summary AS
    SELECT d.*,
           (SELECT COUNT(*) FROM drawing_layouts l WHERE l.drawing_id=d.id) AS layout_count,
           (SELECT CASE WHEN COUNT(*)>0 AND COUNT(declared_length_mm)=COUNT(*)
                   THEN SUM(declared_length_mm*copies)/1000.0 END
            FROM drawing_layouts l WHERE l.drawing_id=d.id) AS declared_total_m,
           (SELECT CASE WHEN COUNT(*)>0 AND COUNT(measured_length_mm)=COUNT(*)
                   THEN SUM(measured_length_mm*copies)/1000.0 END
            FROM drawing_layouts l WHERE l.drawing_id=d.id) AS measured_total_m,
           (SELECT MIN(copies_confirmed) FROM drawing_layouts l WHERE l.drawing_id=d.id)
           AS all_copies_confirmed
    FROM drawing_records d;
    ''')


def import_drawing(con, record, layouts):
    """Atomic, idempotent import. Never overwrite an existing reviewed record."""
    if not layouts:
        raise ValueError('At least one layout is required')
    columns = ('source_sha256','source_name','source_location','archived_path','preview_path',
               'product_name','size_label','product_width_mm','product_depth_mm','product_height_mm',
               'dimensions_basis','fabric_name','comfort','review_status','review_notes','assumptions')
    with con:
        found = con.execute('SELECT id FROM drawing_records WHERE source_sha256=?',
                            (record['source_sha256'],)).fetchone()
        if found:
            return found[0], False
        values = [record.get(c) for c in columns]
        now = datetime.now(timezone.utc).isoformat()
        cursor = con.execute('INSERT INTO drawing_records ('+','.join(columns)+',imported_at) VALUES ('+
                             ','.join('?' for _ in range(len(columns)+1))+')', values+[now])
        drawing_id = cursor.lastrowid
        for layout in layouts:
            con.execute('''INSERT INTO drawing_layouts
                (drawing_id,layout_name,declared_length_mm,declared_width_mm,
                 measured_length_mm,measured_width_mm,copies,copies_confirmed,
                 evidence_json,review_status,review_notes) VALUES (?,?,?,?,?,?,?,?,?,?,?)''',
                (drawing_id,layout['layout_name'],layout.get('declared_length_mm'),
                 layout.get('declared_width_mm'),layout.get('measured_length_mm'),
                 layout.get('measured_width_mm'),layout.get('copies',1),layout.get('copies_confirmed',0),
                 json.dumps(layout['evidence'],ensure_ascii=False),layout['review_status'],layout['review_notes']))
        return drawing_id, True
