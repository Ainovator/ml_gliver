"""Read-only 1C MCP client; credentials stay in local process memory."""
import json
from pathlib import Path
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'monitor'))
from one_c_settings import authorization

ENDPOINT = 'http://37.143.14.181:33399/franczuz/hs/mcp/'


def call(name, arguments):
    if name not in {'list_metadata_objects', 'get_metadata_structure', 'execute_query'}:
        raise ValueError('Only metadata and SELECT are allowed')
    if name == 'execute_query':
        query = arguments['query'].strip()
        if not query.startswith('ВЫБРАТЬ') or ';' in query:
            raise ValueError('Only a single SELECT is allowed')
    auth = authorization()
    if not auth:
        raise ValueError('1C credentials are missing')
    body = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                       'params': {'name': name, 'arguments': arguments}}).encode('utf-8')
    req = urllib.request.Request(ENDPOINT, data=body, headers={
        'Authorization': 'Basic ' + auth, 'Content-Type': 'application/json', 'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=45) as response:
        envelope = json.load(response)
    if envelope.get('error'):
        raise ValueError(str(envelope['error']))
    result = envelope.get('result', {})
    text = '\n'.join(b['text'] for b in result.get('content', []) if b.get('type') == 'text')
    if result.get('isError'):
        raise ValueError(text)
    try:
        return json.loads(text)
    except ValueError:
        return text


def query(text, max_rows=2000):
    data = call('execute_query', {'query': text, 'maxRows': max_rows})
    if not isinstance(data, dict) or 'rows' not in data:
        raise ValueError(str(data))
    if data['rowCount'] != len(data['rows']):
        raise ValueError('Unexpected row count')
    return [dict(zip(data['columns'], row)) for row in data['rows']]
