"""Browser validation against the actual production snapshot."""
import json
from pathlib import Path
import sys
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.cache/browserlibs'))
from playwright.sync_api import sync_playwright


def main():
    out = ROOT / 'outputs/production_time_checks'
    out.mkdir(exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path='C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', headless=True)
        page = browser.new_page(viewport={'width': 1440, 'height': 1050})
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.on('console', lambda msg: errors.append(msg.text) if 'Content Security Policy' in msg.text else None)
        assert page.goto('http://127.0.0.1:8765/production-time', wait_until='networkidle').status == 200
        data = page.request.get('http://127.0.0.1:8765/api/production-time').json()
        page.wait_for_selector('#products tr[data-id]')
        assert page.locator('#products-table th').count() == 6
        assert data['french_only'] and all(r['family']=='Француз' and r['comfort_group']!='Стандарт' for r in data['rows'])
        assert page.locator('#comfort').input_value()=='Комфорт'
        assert page.locator('#product-type').input_value()=='Прямой диван'
        assert page.locator('#group-dimension').input_value()=='width_mm'
        assert '1\u00a0600' in page.locator('#group-value').inner_text() or '1 600' in page.locator('#group-value').inner_text()
        def table_ids():
            return page.locator('#products tr[data-id]').evaluate_all('(rs)=>rs.map(r=>r.dataset.id)')
        for field in ('width_mm','depth_mm','height_mm'):
            page.select_option('#group-dimension',field)
            assert page.locator('[data-axis][aria-pressed=true]').get_attribute('data-axis')!=field
            for comfort in ('Комфорт','Премиум',''):
                page.select_option('#comfort',comfort)
                base=[r for r in data['rows'] if r['product_type']=='Прямой диван' and (not comfort or r['comfort_group']==comfort)]
                sizes=sorted({r[field] for r in base if r[field] is not None})
                assert int(page.locator('#size-slider').get_attribute('max'))==max(0,len(sizes)-1)
                for idx in sorted({0,len(sizes)//2,len(sizes)-1}):
                    if idx<0:continue
                    page.locator('#size-slider').fill(str(idx))
                    expected={r['id']:r for r in base if r[field]==sizes[idx]}
                    assert set(table_ids())<=set(expected)
                    assert int(page.locator('#table-count').inner_text().split()[0])==len(expected)
                    qty=sum(r['quantity'] for r in expected.values())
                    assert int(page.locator('#total-quantity').inner_text().replace('\u00a0',''))==qty
                    plotted=page.locator('#time-chart circle').evaluate_all('(cs)=>cs.flatMap(c=>c.dataset.rowIds.split(","))')
                    assert set(plotted)<=set(expected)
        page.locator('#search').fill('НЕТТАКОГОИЗДЕЛИЯ')
        assert page.locator('#size-slider').is_disabled()
        assert not table_ids()
        page.locator('#search').fill('')
        page.click('#reset-filters')
        assert page.locator('#slider-group').is_hidden()
        assert int(page.locator('#total-quantity').inner_text().replace('\u00a0', '')) == data['summary']['quantity']
        assert page.locator('#products tr[data-id]').count() == 40
        for axis in ('width_mm', 'depth_mm', 'height_mm'):
            page.locator(f'[data-axis="{axis}"]').click()
            for operation in ('cut', 'glue', 'both'):
                page.locator(f'[data-operation="{operation}"]').click()
                for kind in (['cut', 'glue'] if operation == 'both' else [operation]):
                    points = {(r[axis], r[kind]['per_unit_minutes']) for r in data['rows'] if r[axis] is not None and r[kind]['per_unit_minutes'] is not None}
                    assert page.locator(f'#time-chart circle[data-kind="{kind}"]').count() == len(points)
                    if len({x for x, _ in points}) > 1:
                        expected = np.polyfit([x for x,y in points], [y for x,y in points], 1)
                        line = page.locator(f'#time-chart .regression-line[data-kind="{kind}"]')
                        assert line.count() == 1
                        assert abs(float(line.get_attribute('data-slope')) - expected[0]) < 1e-9
                        assert abs(float(line.get_attribute('data-intercept')) - expected[1]) < 1e-7
                        assert line.evaluate('(n)=>getComputedStyle(n).strokeDasharray') != 'none'
        page.locator('[data-axis="width_mm"]').click()
        page.select_option('#basis', 'total_minutes')
        page.select_option('#weight', 'batches')
        points = [(r['width_mm'], r['cut']['total_minutes']) for r in data['rows'] if r['width_mm'] is not None and r['cut']['total_minutes'] is not None]
        line = page.locator('.regression-line[data-kind="cut"]')
        assert int(line.get_attribute('data-n')) == len(points)
        assert abs(float(line.get_attribute('data-slope')) - np.polyfit(*zip(*points), 1)[0]) < 1e-9
        page.select_option('#basis', 'per_unit_minutes');page.select_option('#weight', 'unique')
        page.locator('#step-x').fill('10')
        labels = [v.replace('\u00a0', '').replace('\u202f', '') for v in page.locator('#time-chart text').all_text_contents()]
        assert all(str(n) in labels for n in (900, 910, 920))
        page.locator('#step-x').fill('100')
        page.locator('#time-chart circle').first.focus()
        assert 'мин/шт.' in page.locator('#point-details').inner_text()
        page.locator('#next').click();assert page.locator('#page-info').inner_text().startswith('41–')
        page.locator('#prev').click()
        page.locator('[data-sort="cut"]').click()
        rows = {r['id']:r for r in data['rows']}
        values = [rows[i]['cut']['per_unit_minutes'] for i in page.locator('#products tr[data-id]').evaluate_all('(rs)=>rs.map(r=>r.dataset.id)')]
        assert values == sorted(values)
        page.locator('#products .product-link').first.click()
        assert page.locator('#product-dialog').evaluate('(n)=>n.open')
        assert 'Документы производства' in page.locator('#product-dialog').inner_text()
        page.keyboard.press('Escape')
        page.select_option('#comfort', 'Премиум')
        expected = sum(r['quantity'] for r in data['rows'] if r['comfort_group'] == 'Премиум')
        assert int(page.locator('#total-quantity').inner_text()) == expected
        page.select_option('#comfort','');page.select_option('#coverage','both')
        expected = sum(r['quantity'] for r in data['rows'] if r['cut']['per_unit_minutes'] is not None and r['glue']['per_unit_minutes'] is not None)
        assert int(page.locator('#total-quantity').inner_text()) == expected
        page.select_option('#coverage','')
        page.locator('#search').fill('НЕТТАКОГОИЗДЕЛИЯ')
        assert page.locator('#time-chart circle').count() == 0
        assert page.locator('#total-quantity').inner_text() == '0'
        page.locator('#search').fill('')
        page.locator('[data-sort="width_mm"]').click()
        page.select_option('#product-type','Прямой диван');page.select_option('#comfort','Комфорт')
        page.select_option('#group-dimension','width_mm')
        page.locator('[data-operation="glue"]').click()
        sizes=sorted({r['width_mm'] for r in data['rows'] if r['product_type']=='Прямой диван' and r['comfort_group']=='Комфорт' and r['width_mm'] is not None})
        page.locator('#size-slider').fill(str(sizes.index(1600)))
        page.locator('[data-axis="depth_mm"]').click()
        page.evaluate('window.scrollTo(0,0)')
        page.screenshot(path=str(out/'desktop.png'), full_page=True)
        page.set_viewport_size({'width':390,'height':844})
        assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth')
        page.screenshot(path=str(out/'mobile.png'), full_page=True)
        assert not errors, errors
        browser.close()
        print(json.dumps({'quantity':data['summary']['quantity'],'rows':len(data['rows']), 'axes':3,'operations':3,'regression_verified':True,'discrete_slider_and_comfort':True,'mobile':True,'errors':errors}))


if __name__ == '__main__':
    main()
