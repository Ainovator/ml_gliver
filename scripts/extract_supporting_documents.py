"""Read supporting PDF/XLSX evidence with the bundled document runtime."""
import json
from pathlib import Path
import pypdf,pypdfium2,openpyxl
from PIL import Image,ImageDraw
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'data/yandex_drawings'
tiles=[]
for source in (OUT/'blobs').glob('*/source.pdf'):
    reader=pypdf.PdfReader(source);texts=[]
    render=pypdfium2.PdfDocument(source)
    for i,page in enumerate(reader.pages):
        text=page.extract_text() or ''
        texts.append({'text':text,'handle':f'page_{i+1}','space':f'page_{i+1}'})
        pic=render[i].render(scale=1.5).to_pil();pic.save(source.parent/f'page_{i+1}.png')
        pic.thumbnail((1000,700));tile=Image.new('RGB',(1020,750),'white');tile.paste(pic,(10,40))
        ImageDraw.Draw(tile).text((10,10),source.parent.name[:12]+f' / page {i+1}',fill='black');tiles.append(tile)
    result={'status':'pdf_text' if any(t['text'].strip() for t in texts) else 'pdf_image_only',
            'texts':texts,'dimensions':[],'note':'Размеры PDF требуют визуального сопоставления с изделием; текст сохранён без назначения размерных линий.'}
    (source.parent/'extracted.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
if tiles:
    canvas=Image.new('RGB',(2040,750*((len(tiles)+1)//2)), '#dddddd')
    for i,tile in enumerate(tiles):canvas.paste(tile,((i%2)*1020,(i//2)*750))
    canvas.save(OUT/'pdf_contact_sheet.png')
for source in (OUT/'blobs').glob('*/source.xlsx'):
    workbook=openpyxl.load_workbook(source,read_only=True,data_only=True)
    result={'status':'spreadsheet_read','texts':[],'dimensions':[],'cells':[]}
    for sheet in workbook:
        for row in sheet:
            populated=[{'cell':c.coordinate,'value':c.value} for c in row if c.value is not None]
            if populated:result['cells'].append({'sheet':sheet.title,'cells':populated})
        # This source is a material specification, not a drawing: preserve it separately.
        result['texts'].append({'text':'\n'.join(' | '.join(str(c['value']) for c in row['cells'])
                              for row in result['cells'] if row['sheet']==sheet.title), 'handle':sheet.title,'space':sheet.title})
    (source.parent/'extracted.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print('PDF and XLSX evidence saved; spreadsheet consumption remains a separate source, not a drawing value.')
