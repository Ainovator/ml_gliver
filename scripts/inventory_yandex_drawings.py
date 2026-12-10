"""Read-only recursive inventory of the authorized Yandex Disk folder."""
import concurrent.futures
import json
import time
from datetime import datetime, timezone
from pathlib import Path
import requests

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'data/yandex_drawings'
API='https://cloud-api.yandex.net/v1/disk/resources'
SOURCE='disk:/ПРОИЗВОДСТВО ГЛИВЕР/Татьяна'

def credentials():
    settings={}
    for line in (ROOT/'.env').read_text(encoding='utf-8-sig').splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            key,value=line.split('=',1);settings[key.strip()]=value.strip()
    return settings['YANDEX_DISK_TOKEN']

def api_get(endpoint, params, token):
    for attempt in range(4):
        response=requests.get(endpoint,params=params,headers={'Authorization':'OAuth '+token},timeout=45,allow_redirects=False)
        if response.status_code==200:return response.json()
        if response.status_code not in (429,500,502,503,504):
            raise RuntimeError(f'API HTTP {response.status_code}')
        time.sleep(2**attempt)
    raise RuntimeError(f'API HTTP {response.status_code}')

def list_folder(path,token):
    items=[];offset=0
    while True:
        data=api_get(API,{'path':path,'limit':1000,'offset':offset,'fields':'_embedded.items.name,_embedded.items.path,_embedded.items.type,_embedded.items.size,_embedded.items.modified,_embedded.items.sha256,_embedded.items.md5,_embedded.total'},token)
        page=data['_embedded'];items.extend(page['items']);offset+=len(page['items'])
        if offset>=page['total']:return items
        if not page['items']:raise RuntimeError('Empty pagination page')

def main():
    OUT.mkdir(parents=True,exist_ok=True)
    token=credentials();pending=[SOURCE];seen=set();items=[];errors=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        while pending:
            batch=[p for p in pending if p not in seen];pending=[]
            future_paths={pool.submit(list_folder,p,token):p for p in batch}
            for future in concurrent.futures.as_completed(future_paths):
                path=future_paths[future];seen.add(path)
                try:
                    children=future.result();items.extend(children)
                    pending.extend(i['path'] for i in children if i['type']=='dir')
                except Exception as exc:
                    errors.append({'path':path,'error':type(exc).__name__+': '+str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__})
            snapshot={'root':SOURCE,'scanned_at':datetime.now(timezone.utc).isoformat(),'directories_scanned':len(seen),'items':items,'errors':errors,'pending':pending}
            (OUT/'inventory.json').write_text(json.dumps(snapshot,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps({'scanned':len(seen),'items':len(items),'pending':len(pending),'errors':len(errors)}),flush=True)
    matches=[i for i in items if any(word in i['path'].lower() for word in ('франц','дефранс','де франс','franc','franz'))]
    (OUT/'name_matches.json').write_text(json.dumps(matches,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'complete':not errors,'matches':len(matches),'match_files':sum(i['type']=='file' for i in matches)},ensure_ascii=True))

if __name__=='__main__':main()
