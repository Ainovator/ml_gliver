"""Prepare two CSVs from the saved 1C response; no server credentials or network calls."""
from pathlib import Path
import argparse
import json
import re
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--dataset-dir', default='data/francuz_year')
parser.add_argument('--start', default='2025-12-01')
parser.add_argument('--end', default='2026-12-01')
args = parser.parse_args()
OUT = ROOT / args.dataset_dir
config_path = OUT / 'source/cleaning_config.json'
config = json.loads(config_path.read_text(encoding='utf-8')) if config_path.exists() else {}
source = json.loads((OUT / 'source/response.json').read_text(encoding='utf-8'))
raw = pd.DataFrame(source['rows'], columns=source['columns'])
count_path = OUT / 'source/count_response.json'
if count_path.exists():
    count_rpc = json.loads(count_path.read_text(encoding='utf-8'))
    assert not count_rpc.get('error') and not count_rpc['result'].get('isError')
    count_result = json.loads(count_rpc['result']['content'][0]['text'])
    expected_rows, expected_orders = count_result['rows'][0]
else:
    assert OUT == ROOT / 'data/francuz_year', 'Independent 1C COUNT required'
    expected_rows, expected_orders = 268, 247
assert len(raw) == source['rowCount'] == expected_rows, 'Mismatch with independent 1C COUNT'
raw.to_csv(OUT / 'francuz_raw.csv', index=False, encoding='utf-8-sig')
d = raw.copy().replace('', pd.NA)
keys = ['order_number', 'order_date', 'product_line']
source_products = len(d.drop_duplicates(keys))
source_orders = len(d[['order_number', 'order_date']].drop_duplicates())
assert source_orders == expected_orders
d['source_id'] = d.order_date + '|' + d.order_number + '|' + d.product_line.astype(str)
d['order_group'] = d.order_date + '|' + d.order_number
d['closed_at'] = pd.to_datetime(d.closed_at)
assert d.closed_at.between(args.start, args.end, inclusive='left').all()
legacy_path = OUT / 'source/legacy_sofa_names.json'
legacy_names = json.loads(legacy_path.read_text(encoding='utf-8')) if legacy_path.exists() else []
assert (d.product_name.str.match(r'^Диван\s', case=False) | d.product_name.isin(legacy_names)).all()
assert not d.product_name.str.contains('угл|образ|оттоман|эркер|стандарт', case=False).any()
assert not d.duplicated(keys + ['specification_code', 'component_line']).any(), 'Repeated join rows'

def as_text(value):
    return '' if pd.isna(value) else str(value).strip()

def mm(value):
    match = re.fullmatch(r'(\d+(?:[.,]\d+)?)\s*(мм|см)', as_text(value), re.I)
    return float(match[1].replace(',', '.')) * (10 if match[2].lower() == 'см' else 1) if match else pd.NA

def characteristic_field(value, label):
    match = re.search(rf'(?:^|[,;]\s*){label}\s*:?\s*([^,;]+)', as_text(value), re.I)
    return match[1].strip() if match else pd.NA

def seat_count(value):
    text = as_text(value).lower().replace('ё', 'е')
    match = re.search(r'(?<!\d)([2-9])\s*-?\s*(?:х\s*)?[- ]*местн', text)
    if match:
        return int(match[1])
    for word, count in [('двухместн', 2), ('трехместн', 3), ('четырехместн', 4)]:
        if word in text:
            return count
    return pd.NA

d['seats'] = d.product_name.map(seat_count).astype('Int64')
variant_seats = d.model_variant_raw.map(seat_count).astype('Int64')

for col, label in [('width', '(?:ш|ширина)'), ('depth', '(?:г|глубина)'), ('height', '(?:в|высота)')]:
    d[col + '_mm'] = d[col + '_raw'].map(mm).astype('Float64')
    fallback = d.characteristic.map(lambda v: mm(characteristic_field(v, label))).astype('Float64')
    conflict = d[col + '_mm'].notna() & fallback.notna() & d[col + '_mm'].ne(fallback)
    d[col + '_conflict'] = conflict.fillna(False)
    d[col + '_mm'] = d[col + '_mm'].fillna(fallback)

d['fabric_expected'] = d.fabric_raw.where(d.fabric_raw.notna(), d.characteristic.map(lambda v: characteristic_field(v, 'Ткань')))
d['color_expected'] = d.color_raw.where(d.color_raw.notna(), d.characteristic.map(lambda v: characteristic_field(v, 'Цвет')))
d['comfort_name'] = d.product_name.str.extract(r'\b(комфорт|премиум)\b', flags=re.I, expand=False).str.capitalize()
d['comfort'] = d.comfort_raw.map(lambda v: as_text(v).capitalize()).replace('', pd.NA).fillna(d.comfort_name)

# Explicit spelling/brand aliases. Unknown equivalences are sent to review.
ALIASES = {'glory':'глори', 'velutto':'велутто', 'nebby':'небби', 'grace':'грейс', 'грэйс':'грейс',
           'teddy':'тедди', 'laska':'ласка', 'hilton':'хилтон', 'hillton':'хилтон', 'austin':'аустин',
           'escada':'эскада', 'eskada':'эскада', 'catalana':'каталана', 'crown':'кроун', 'enzo':'энзо',
           'lady':'леди', 'loop':'луп', 'ggl':'джиджиэль', 'wellton':'веллтон', 'buffalo':'буффало',
           'beze':'биз', 'manhattan':'манхэттен', 'runa':'руна', 'nessi':'несси', 'sotbby':'сотби',
           'timeless':'таймлесс', 'calvados':'кальвадос', 'mistral':'мистраль', 'malmo':'мальме',
           'coma':'кома', 'jamaica':'ямайка', 'broom':'брум', 'хеппи':'хэппи'}
STOP = set('ткань ткани альтернативная велюр микровелюр шенилл микрошенилл рогожка микророгожка замша иск искусственная искусственный эко кожа экокожа флок плейн люкс уличная букле'.split())
def tokens(value):
    text = as_text(value).lower().replace('ё', 'е')
    text = re.sub(r'(вельвет[\s-]*люкс|велюр\s+люкс)', 'вельветлюкс', text)
    return {ALIASES.get(t, t) for t in re.findall(r'[a-zа-я]+', text) if t not in STOP}

def family_matches(row):
    return bool(tokens(row.fabric_expected) & tokens(row.material_name))

def color_matches(row):
    color, material = as_text(row.color_expected).lower(), as_text(row.material_name).lower()
    if not color:
        return False
    numbers = {str(int(n)) for n in re.findall(r'\d+', color)}
    if numbers:
        return numbers.issubset({str(int(n)) for n in re.findall(r'\d+', material)})
    words = re.findall(r'[a-zа-я]+', color)
    return bool(words) and all(re.search(r'(?<!\w)' + re.escape(w) + r'(?!\w)', material) for w in words)

d['family_matches'] = d.apply(family_matches, axis=1)
d['color_matches'] = d.apply(color_matches, axis=1)
counts = d.groupby('source_id').size()
d['candidate_rows'] = d.source_id.map(counts)
d['reasons'] = ''
def reject(mask, reason):
    d.loc[mask.fillna(True), 'reasons'] += reason + '; '

reject(d.candidate_rows.ne(1), 'несколько строк обивки в спецификации')
reject(d.material_code.isna(), 'нет обивочной ткани в спецификации')
reject(~d.family_matches, 'семейство ткани не сопоставлено')
reject(~d.color_matches, 'цвет ткани не сопоставлен')
reject(d[['width_mm','depth_mm','height_mm']].isna().any(axis=1), 'неполные размеры с единицами')
reject(d[['width_mm','depth_mm','height_mm']].le(0).any(axis=1), 'неположительный размер')
reject(d[['width_conflict','depth_conflict','height_conflict']].any(axis=1), 'конфликт размеров')
reject(~d.comfort.isin(['Комфорт','Премиум']) | d.comfort.ne(d.comfort_name), 'конфликт уровня комфортности')
reject(~d.material_unit.eq('п/м'), 'единица ткани не п/м')
reject(~d.output_quantity_basis.eq(1) | ~d.specification_output_quantity.eq(1), 'база спецификации не равна 1')
reject(d.quantity_formula.notna(), 'количество задано формулой')
reject(d.material_quantity.isna() | d.material_quantity.le(0), 'нет положительного количества ткани')
low_norm_rule = config.get('low_fabric_norm_rule', {})
if low_norm_rule.get('enabled', False):
    # Explicit dataset-specific plausibility rule, not a threshold fitted to model errors.
    reject((d.width_mm.ge(low_norm_rule['minimum_sofa_width_mm']) &
            d.material_quantity.le(low_norm_rule['maximum_rejected_norm_m']) &
            d.material_quantity.gt(0) & d.candidate_rows.eq(1) &
            d.material_unit.eq('п/м') & d.output_quantity_basis.eq(1) &
            d.specification_output_quantity.eq(1)).fillna(False),
           'аномально низкий норматив ткани для большого дивана')
reject(d.specification_is_template.eq(True) | d.specification_inactive.eq(True), 'шаблонная или недействующая спецификация')
reject(d.model_family_raw.notna() & ~d.model_family_raw.eq('Француз'), 'другая линейка в классификаторе')
reject(d.model_variant_raw.fillna('').str.contains('угл|образ|оттоман|эркер',case=False), 'непрямая конструкция в классификаторе')
reject(d.material_name.fillna('').str.contains('оксфорд|oxford|спанбонд|антислик',case=False), 'техническая ткань')
reject(d.seats.isna(), 'число мест не распознано')
reject((variant_seats.notna() & d.seats.ne(variant_seats)).fillna(False), 'конфликт числа мест')
accepted = d.loc[d.reasons.eq('')].copy().sort_values(['closed_at','source_id'])
review = d.loc[d.reasons.ne('')].copy()
assert accepted.source_id.is_unique
assert accepted.source_id.nunique() + review.source_id.nunique() == source_products
assert set(accepted.source_id).isdisjoint(review.source_id)

clean = accepted[['source_id','closed_at','product_name','comfort','width_mm','depth_mm','height_mm',
                  'material_code','material_name','color_expected','material_quantity','order_group','specification_code']].rename(columns={
    'source_id':'IDИзделия', 'closed_at':'ДатаЗавершения', 'product_name':'Изделие', 'comfort':'Уровень',
    'width_mm':'Ширина_мм', 'depth_mm':'Глубина_мм', 'height_mm':'Высота_мм', 'material_code':'КодТкани',
    'material_name':'ОбивочнаяТкань', 'color_expected':'Цвет', 'material_quantity':'РасходПоСпецификации_погм',
    'order_group':'ГруппаЗаказа', 'specification_code':'КодСпецификации'})
clean.insert(3,'Тип','Диван прямой')
clean.insert(4,'Модель','ДеФранс')
clean.insert(6,'КоличествоМест',accepted.seats)
# Same explicit brand aliases as the upholstery matching rule; exclude color codes.
clean.insert(clean.columns.get_loc('Цвет'),'СемействоТкани',
             accepted.fabric_expected.map(lambda value: ' '.join(sorted(tokens(value)))))
assert clean['КоличествоМест'].notna().all() and clean['СемействоТкани'].ne('').all()
clean.to_csv(OUT / 'francuz_clean.csv',index=False,encoding='utf-8-sig')
review.to_csv(OUT / 'source/needs_review.csv',index=False,encoding='utf-8-sig')
if low_norm_rule.get('enabled', False):
    review.loc[review.material_code.isna() | review.reasons.str.contains(
        'аномально низкий норматив ткани для большого дивана', regex=False)].to_csv(
            OUT / 'source/excluded_missing_or_low_fabric.csv', index=False, encoding='utf-8-sig')
d[['source_id','reasons','family_matches','color_matches','candidate_rows','model_variant_raw']].to_csv(
    OUT / 'source/cleaning_audit.csv',index=False,encoding='utf-8-sig')

cutoff = pd.Timestamp('2026-10-01')
early,late = accepted.loc[accepted.closed_at < cutoff],accepted.loc[accepted.closed_at >= cutoff]
stats = {'period_start':args.start,'period_end_exclusive':args.end,'raw_rows':len(raw),
         'source_products':source_products,'source_orders':source_orders,'clean_rows':len(clean),'review_products':review.source_id.nunique(),
         'levels':accepted.comfort.value_counts().to_dict(),
         'seats':{int(k):int(v) for k,v in accepted.seats.value_counts().sort_index().items()},
         'monthly':accepted.closed_at.dt.strftime('%Y-%m').value_counts().sort_index().to_dict(),
         'prospective_split_cutoff':'2026-10-01','rows_before_cutoff':len(early),'rows_after_cutoff':len(late),
         'orders_crossing_cutoff':len(set(early.order_group)&set(late.order_group)),
         'specifications_crossing_cutoff':len(set(early.specification_code)&set(late.specification_code)),
         'missing_actual_consumption':True,'low_norm_rows_equal_one':int(accepted.material_quantity.eq(1).sum())}
if low_norm_rule.get('enabled', False):
    stats['low_fabric_norm_rule'] = low_norm_rule
    stats['excluded_low_fabric_norm_products'] = int(review.loc[review.reasons.str.contains(
        'аномально низкий норматив ткани для большого дивана', regex=False), 'source_id'].nunique())
    stats['excluded_missing_upholstery_products'] = int(review.loc[review.material_code.isna(), 'source_id'].nunique())
(OUT / 'source/summary.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2),encoding='utf-8')
# Check saved files against source values and cleaned values, including leading-zero identifiers.
raw_check=pd.read_csv(OUT/'francuz_raw.csv',dtype=str,keep_default_na=False,encoding='utf-8-sig')
assert len(raw_check)==expected_rows and list(raw_check.columns)==list(raw.columns)
for column in ['order_number','product_code','characteristic_code','specification_code','material_code']:
    assert raw_check[column].tolist()==[as_text(v) for v in raw[column]]
check=pd.read_csv(OUT/'francuz_clean.csv',dtype={'IDИзделия':str,'КодТкани':str,'Цвет':str,'КодСпецификации':str},encoding='utf-8-sig')
assert len(check)==len(clean) and check['IDИзделия'].is_unique
assert check['РасходПоСпецификации_погм'].tolist()==clean['РасходПоСпецификации_погм'].tolist()
print(json.dumps(stats,ensure_ascii=False,indent=2))
print('Review reasons:',review.groupby('source_id').first().reasons.value_counts().to_dict())
