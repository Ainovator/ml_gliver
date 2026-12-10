"""Local UI smoke check. Requires Playwright in .cache/browserlibs and Microsoft Edge."""
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'.cache/browserlibs'))
from playwright.sync_api import sync_playwright


def main():
    out=ROOT/'data/yandex_drawings/verified'
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',headless=True)
        page=browser.new_page(viewport={'width':1440,'height':1100})
        errors=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.on('console',lambda message:errors.append(message.text) if 'Content Security Policy' in message.text else None)
        assert page.goto('http://127.0.0.1:8765/verified-drawings',wait_until='networkidle').status==200
        data=page.request.get('http://127.0.0.1:8765/api/drawings/verified').json()
        page.wait_for_selector('#verified-rows tr[data-id]')
        assert page.locator('#form-filters button[data-form="straight"]').get_attribute('aria-pressed')=='true'
        assert page.locator('#verified-style').input_value()=='Основное'
        assert page.locator('#verified-rows tr[data-id]').count()==sum(r['form_code']=='straight' and r['style']=='Основное' for r in data['rows'])
        assert page.locator('.verified-table th').count()==4
        historic=data['study']['audit']['historical_report']
        assert f"{historic['holdout']['mae_m']:.3f}".replace('.',',') in page.locator('#model-metrics').inner_text()
        assert page.locator('.verified-forms .verified-dot').first.evaluate('(n)=>getComputedStyle(n).backgroundColor')!='rgba(0, 0, 0, 0)'
        page.screenshot(path=str(out/'dashboard-width.png'))
        page.select_option('#verified-style','')
        page.locator('#form-filters button[data-form="pouf"]').click()
        assert page.locator('#verified-rows tr[data-id]').count()==sum(r['form_code']=='pouf' for r in data['rows'])
        page.locator('#form-filters button[data-form="without_poufs"]').click()
        assert page.locator('#verified-rows tr[data-id]').count()==sum(r['form_code']!='pouf' for r in data['rows'])
        pouf_ids={r['id'] for r in data['rows'] if r['form_code']=='pouf'}
        assert not pouf_ids & set(page.locator('#verified-rows tr[data-id]').evaluate_all('(rows)=>rows.map(r=>r.dataset.id)'))
        page.locator('#form-filters button[data-form=""]').click()
        assert page.locator('#verified-rows tr[data-id]').count()==len(data['rows'])
        page.click('#axis-depth')
        assert page.locator('#axis-depth').get_attribute('aria-pressed')=='true'
        assert page.locator('#chart-title').inner_text()=='Глубина и расход ткани'
        page.locator('#form-filters button[data-form="ottoman"]').click()
        assert page.locator('#verified-rows tr[data-id]').count()==2
        page.locator('#verified-grid-x').fill('10')
        labels=[s.replace('\u00a0','').replace('\u202f','') for s in page.locator('#verified-chart text').all_text_contents()]
        assert all(str(n) in labels for n in range(1600,1801,10))
        page.locator('#verified-grid-y').fill('0.1')
        assert page.locator('#verified-chart circle').count()==2
        page.locator('#verified-chart circle').first.focus()
        point_text=page.locator('#verified-point').inner_text().replace('\u00a0','').replace('\u202f','')
        assert point_text=='900 × 1800 мм — 4,9 пог. м ткани'
        assert page.locator('#verified-chart circle title').first.text_content().replace('\u00a0','').replace('\u202f','')==point_text
        page.screenshot(path=str(out/'dashboard-depth.png'))
        page.locator('#form-filters button[data-form=""]').click()
        page.locator('#verified-grid-x').fill('100');page.locator('#verified-grid-y').fill('0.5')
        page.locator('[data-sort="usage_m"]').click()
        numbers=[float(v.replace(',','.')) for v in page.locator('#verified-rows tr[data-id] td:nth-child(3)').all_text_contents()]
        assert numbers==sorted(numbers)
        page.locator('#verified-search').fill('неттакогоизделия')
        assert page.locator('#verified-rows tr[data-id]').count()==0
        assert 'Нет данных' in page.locator('#verified-chart').text_content()
        page.locator('#verified-search').fill('')
        assert all(s.startswith('https://disk.yandex.ru/client/disk/') for s in page.locator('#verified-rows a').evaluate_all('(links)=>links.map(a=>a.href)'))
        page.locator('[data-sort="width_mm"]').click()
        page.locator('#verified-model').scroll_into_view_if_needed();page.screenshot(path=str(out/'dashboard-model.png'))
        page.click('#study-open')
        assert page.locator('#study-dialog').evaluate('(n)=>n.open')
        assert page.locator('#study-cohort').input_value()=='limited'
        page.screenshot(path=str(out/'study-modal-desktop.png'))
        for cohort in data['study']['report']['cohorts']:
            page.select_option('#study-cohort',cohort['key'])
            assert page.locator('#study-comparison tr').count()==len(cohort['scores'])
            for key,score in cohort['scores'].items():
                page.select_option('#study-method',key)
                assert page.locator('#study-method-title').inner_text()==score['description']['label']
                shown=float(page.locator('#study-method-metrics strong').first.inner_text().replace(' м','').replace(',','.'))
                assert abs(shown-score['mae_m'])<=.00051
        page.locator('#study-comparison button').first.click()
        assert page.locator('#study-method-title').inner_text()==page.locator('#study-comparison button').first.inner_text()
        page.locator('[data-study-tab="audit"]').click()
        assert page.locator('#study-cases tr').count()==len(data['study']['audit']['cases'])
        for image in page.locator('#study-audit img').all():
            assert page.request.get('http://127.0.0.1:8765'+image.get_attribute('src')).status==200
        page.screenshot(path=str(out/'study-audit-desktop.png'))
        page.keyboard.press('Escape')
        assert not page.locator('#study-dialog').evaluate('(n)=>n.open')
        assert page.locator('#study-open').evaluate('(n)=>document.activeElement===n')
        page.click('#study-open');page.click('#study-close')
        assert not page.locator('#study-dialog').evaluate('(n)=>n.open')
        page.click('#study-open');page.mouse.click(1,1)
        assert not page.locator('#study-dialog').evaluate('(n)=>n.open')
        page.set_viewport_size({'width':390,'height':844});page.evaluate('window.scrollTo(0,0)')
        page.screenshot(path=str(out/'dashboard-mobile.png'))
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        page.click('#study-open');page.locator('[data-study-tab="training"]').click()
        page.select_option('#study-cohort','limited')
        page.screenshot(path=str(out/'study-modal-mobile.png'))
        assert page.locator('#study-dialog').evaluate('(n)=>n.scrollWidth<=n.clientWidth')
        page.keyboard.press('Escape')
        assert not errors,errors
        browser.close()
        print(json.dumps(dict(rows=len(data['rows']),columns=4,axis_switch=True,grid_10mm=True,sorting=True,
                              modal_cohorts=4,modal_methods=8,modal_close_escape_backdrop=True,
                              empty_state=True,mobile_no_overflow=True,js_and_csp_errors=errors)))


if __name__=='__main__': main()
