"""Download allowlisted official ModelScope data files with SHA-256 verification."""
import argparse
import hashlib
import json
from pathlib import Path
import time
from urllib.parse import urlparse, quote

import requests


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(8 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--project', type=Path, required=True)
    parser.add_argument('--repo', choices=['Qwen/Qwen3-VL-2B-Instruct','Qwen/Qwen3.5-2B','Qwen/Qwen3.5-4B'], default='Qwen/Qwen3.5-2B')
    args = parser.parse_args()
    out = args.output.resolve()
    from common import read_project
    project=read_project(args.project)
    root=Path(project['project_dir']).resolve();media=Path(project['media_root']).resolve()
    if root not in out.parents or media==out or media in out.parents:
        raise ValueError('Model output must be inside the local project and outside originals')
    out.mkdir(parents=True, exist_ok=True)
    repo = args.repo
    api = f'https://modelscope.cn/api/v1/models/{repo}/repo/files'
    response = requests.get(api, params={'Revision': 'master', 'Recursive': 'true'}, timeout=30)
    response.raise_for_status()
    listing = response.json()
    if listing.get('Code') != 200:
        raise RuntimeError('ModelScope listing failed')
    files = [x for x in listing['Data']['Files']
             if Path(x['Path']).suffix in {'.safetensors', '.json', '.txt', '.md', '.jinja'} or x['Path']=='LICENSE']
    if any('/' in x['Path'] or not x.get('Sha256') for x in files):
        raise ValueError('Unexpected repository layout or missing checksum')
    total = sum(x['Size'] for x in files)
    if total > ((10 if repo=='Qwen/Qwen3.5-4B' else 5) << 30):
        raise ValueError('Unexpected size exceeds pilot budget')
    rows = []; downloaded = 0; started = time.perf_counter()
    for item in files:
        name = item['Path']; path = out / name
        if path.is_file() and path.stat().st_size == item['Size'] and digest(path) == item['Sha256']:
            rows.append({**item, 'status': 'verified_reused'}); continue
        url = f'https://modelscope.cn/api/v1/models/{repo}/repo?Revision=master&FilePath={quote(name)}'
        partial = out / (name + '.partial')
        offset = partial.stat().st_size if partial.exists() else 0
        headers = {'Range': f'bytes={offset}-'} if offset else {}
        stream = requests.get(url, headers=headers, stream=True, timeout=(30, 120))
        stream.raise_for_status()
        host = urlparse(stream.url).hostname or ''
        if not (host == 'modelscope.cn' or host.endswith('.modelscope.cn') or host.endswith('.aliyuncs.com')):
            raise RuntimeError('Refusing non-ModelScope/CDN download: ' + host)
        if offset and stream.status_code != 206:
            offset = 0
        last = time.monotonic(); count = offset
        print(json.dumps({'file': name, 'size': item['Size'], 'resuming_bytes': offset}), flush=True)
        with partial.open('ab' if offset else 'wb') as handle:
            for chunk in stream.iter_content(8 << 20):
                handle.write(chunk); count += len(chunk); downloaded += len(chunk)
                if time.monotonic() - last > 15:
                    print(json.dumps({'file': name, 'bytes': count}), flush=True); last = time.monotonic()
        if partial.stat().st_size != item['Size'] or digest(partial) != item['Sha256']:
            raise RuntimeError('Checksum/size mismatch: ' + name)
        partial.replace(path)
        rows.append({**item, 'status': 'downloaded_verified', 'download_host': host})
    config = json.loads((out / 'config.json').read_text())
    if config.get('model_type') not in {'qwen3_vl','qwen3_5'} or config.get('auto_map'):
        raise ValueError('Unexpected architecture or remote-code mapping')
    receipt = {'repo': repo, 'source': 'ModelScope Qwen official', 'api': api,
               'files': rows, 'total_bytes': total, 'downloaded_bytes_this_run': downloaded,
               'elapsed_seconds': time.perf_counter() - started,
               'remote_model_code_downloaded': False, 'overseas_model_fallback': False}
    (out / 'download-receipt.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
    print(json.dumps({k: v for k, v in receipt.items() if k != 'files'}), flush=True)


if __name__ == '__main__':
    main()
