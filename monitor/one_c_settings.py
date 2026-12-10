"""Read only the local 1C settings; never return credentials to the browser."""
import base64
import os
from pathlib import Path


def settings():
    values = {}
    path = Path(__file__).resolve().parents[1] / '.env'
    if path.exists():
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            key, sep, value = line.partition('=')
            if sep and key.strip().startswith('ONEC_'):
                values[key.strip()] = value.strip()
    values.update({k: v for k, v in os.environ.items() if k.startswith('ONEC_')})
    for key, filename in list(values.items()):
        if key.endswith('_FILE'):
            values[key[:-5]] = Path(filename).read_text(encoding='utf-8').strip()
    return values


def authorization():
    if os.environ.get('FABRIC_MCP_AUTH'):
        return os.environ['FABRIC_MCP_AUTH']
    values = settings()
    user, password = values.get('ONEC_MCP_USERNAME'), values.get('ONEC_MCP_PASSWORD')
    return base64.b64encode(f'{user}:{password}'.encode('utf-8')).decode('ascii') if user and password else ''
