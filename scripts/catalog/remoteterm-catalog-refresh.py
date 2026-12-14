#!/usr/bin/env python3
import json
import os
import tempfile
from pathlib import Path
from urllib.request import urlopen

URL = 'https://raw.githubusercontent.com/marcelverdult/meshcore-channels/main/channels-unique.json'
TARGET = Path('/home/karpsadmin/Remote-Terminal-for-MeshCore/data/global-channel-catalog.json')
LIMIT = 10 * 1024 * 1024

def normalize(raw):
    if not isinstance(raw, dict) or not isinstance(raw.get('channels'), list):
        raise ValueError('Unexpected catalog structure')
    names = sorted({entry['channel'] for entry in raw['channels'] if isinstance(entry, dict) and isinstance(entry.get('channel'), str) and entry['channel'].startswith('#') and len(entry['channel']) > 1})
    if not 1 <= len(names) <= 50000:
        raise ValueError('Unexpected catalog size')
    return names

def main():
    with urlopen(URL, timeout=30) as response:
        payload = response.read(LIMIT + 1)
    if len(payload) > LIMIT:
        raise ValueError('Download exceeds size limit')
    names = normalize(json.loads(payload))
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=TARGET.parent, delete=False) as f:
            temp = Path(f.name)
            json.dump(names, f, ensure_ascii=False)
            f.write('\n')
            f.flush()
            os.fsync(f.fileno())
        temp.chmod(0o644)
        os.replace(temp, TARGET)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    print(f'Updated catalog: {len(names)} channels')

if __name__ == '__main__':
    main()
