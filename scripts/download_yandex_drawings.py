"""Archive candidate source files locally; never mutate Yandex Disk."""
import concurrent.futures,hashlib,json,time
from pathlib import Path
import requests
from inventory_yandex_drawings import OUT,credentials,api_get,API

SKIP={'.log','.dwl','.dwl2'}

def main():
    token=credentials()
    items=[i for i in json.loads((OUT/'name_matches.json').read_text(encoding='utf-8')) if i['type']=='file']
    groups={}
    for item in items:
        if Path(item['name']).suffix.lower() in SKIP:continue
        groups.setdefault(item.get('sha256') or hashlib.sha256(item['path'].encode()).hexdigest(),[]).append(item)
    def download(pair):
        expected,sources=pair;item=sources[0]
        directory=OUT/'blobs'/expected;directory.mkdir(parents=True,exist_ok=True)
        dest=directory/('source'+Path(item['name']).suffix.lower())
        def verify():return dest.exists() and (not item.get('sha256') or hashlib.sha256(dest.read_bytes()).hexdigest()==expected)
        if not verify():
            for attempt in range(3):
                try:
                    link=api_get(API+'/download',{'path':item['path']},token)
                    with requests.get(link['href'],stream=True,timeout=60) as response:
                        if response.status_code!=200:raise RuntimeError('Download HTTP '+str(response.status_code))
                        with dest.with_suffix(dest.suffix+'.part').open('wb') as f:
                            for chunk in response.iter_content(1024*1024):f.write(chunk)
                    dest.with_suffix(dest.suffix+'.part').replace(dest)
                    if not verify():raise RuntimeError('Checksum mismatch')
                    break
                except Exception:
                    if attempt==2:raise
                    time.sleep(attempt+1)
        return {'sha256':hashlib.sha256(dest.read_bytes()).hexdigest(),'local_path':str(dest),'sources':sources,'status':'downloaded'}
    results=[];errors=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool, (OUT/'downloads.jsonl').open('w',encoding='utf-8') as journal:
        futures={pool.submit(download,pair):pair for pair in groups.items()}
        for n,future in enumerate(concurrent.futures.as_completed(futures),1):
            try:result=future.result();results.append(result)
            except Exception as exc:
                result={'status':'error','sources':futures[future][1],'error':str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__};errors.append(result)
            journal.write(json.dumps(result,ensure_ascii=False)+'\n');journal.flush()
            if n%25==0 or n==len(futures):print(json.dumps({'done':n,'total':len(futures),'errors':len(errors)}),flush=True)
    (OUT/'downloads.json').write_text(json.dumps({'files':results,'errors':errors,'skipped_extensions':sorted(SKIP)},ensure_ascii=False,indent=2),encoding='utf-8')

if __name__=='__main__':main()
