"""Interactive read-only 1C query inspection. Credentials only in process memory."""
import base64
import getpass
import json
from pathlib import Path
import sys
import urllib.request

sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'outputs/foam_discovery'
OUT.mkdir(parents=True, exist_ok=True)
password = getpass.getpass('1C password (memory only): ')
auth = base64.b64encode(('Exchange2023:' + password).encode()).decode()
password = None
print('Ready for read-only query file names, or exit', flush=True)
while True:
    line = input().strip()
    if line == 'exit':
        break
    try:
        name = Path(line).name
        if not name.endswith('.1c'):
            raise ValueError('Expected .1c query file in outputs/foam_discovery')
        query = (OUT / name).read_text(encoding='utf-8')
        if not query.lstrip().startswith('ВЫБРАТЬ') or ';' in query:
            raise ValueError('Only single SELECT queries allowed')
        body = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {
            'name': 'execute_query', 'arguments': {'query': query, 'maxRows': 2000}}}).encode()
        req = urllib.request.Request('http://37.143.14.181:33399/franczuz/hs/mcp/', data=body,
                                     headers={'Authorization': 'Basic ' + auth,
                                              'Content-Type': 'application/json', 'Accept': 'application/json'})
        with urllib.request.urlopen(req, timeout=60) as response:
            envelope = json.load(response)
        if envelope.get('error') or envelope.get('result', {}).get('isError'):
            print(json.dumps(envelope, ensure_ascii=False), flush=True)
            continue
        result = json.loads(envelope['result']['content'][0]['text'])
        (OUT / (Path(name).stem + '.json')).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({'file': name, 'columns': result.get('columns'), 'rows': result.get('rows', [])[:70],
                          'returned_rows': len(result.get('rows', [])),
                          'limit_reached': len(result.get('rows', [])) >= 2000}, ensure_ascii=False), flush=True)
    except Exception as exc:
        print(type(exc).__name__ + ': ' + str(exc), flush=True)
