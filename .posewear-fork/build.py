"""Cloudflare Pages build: local application, upstream public catalogs and remote images."""
import concurrent.futures as cf
import hashlib
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
import time
import subprocess

repo = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(repo))
import post

site = 'https://posewear-mirari.pages.dev'
release = 'https://posewear.pages.dev'
out = Path(tempfile.mkdtemp(prefix='posewear-'))
dist = repo / 'dist'
dist.mkdir()
print('Output:', dist, flush=True)

def get(url):
    for attempt in range(3):
        try:
            with urlopen(Request(url, headers={'User-Agent':'PoseWear-Pages-build/1'}), timeout=45) as r:
                return r.read()
        except OSError:
            if attempt == 2: raise
            time.sleep(2 ** attempt)

home = get(release + '/').decode()
js = re.search(r'src="(/assets/app\.[a-f0-9]+\.js)"', home)[1]
script = get(release + js)
if not hashlib.sha256(script).hexdigest().startswith(js.split('.')[-2]):
    raise ValueError('Published application fingerprint mismatch')
media = re.search(r"""const AH=['"](https://[^'"]+)['"]""", script.decode())[1].rstrip('/')
paths = dict((name + '.json', (path, digest)) for path, name, digest in re.findall(
    r"""['"](/assets/([a-z]+)\.([a-f0-9]+)\.json)['"]""", script.decode()))

def read(name):
    path, digest = paths[name]
    data = get(release + path)
    if not hashlib.sha256(data).hexdigest().startswith(digest):
        raise ValueError('Digest mismatch: ' + name)
    payload = json.loads(data)
    rows = payload if isinstance(payload, list) else payload['items']
    if not rows: raise ValueError('Empty ' + name)
    return name, data.decode(), rows

with cf.ThreadPoolExecutor(4) as pool:
    manifests = list(pool.map(read, post.CATALOG_FILES))
catalogs = {name: text for name, text, _ in manifests}
rows = {name: records for name, _, records in manifests}
origins = {release, media}
routes = set()
def walk(node, lib):
    if isinstance(node, list):
        for item in node: walk(item, lib)
    elif isinstance(node, dict):
        for key, value in node.items():
            if key in ('t', 'i', 'm', 'o') and isinstance(value, str) and value:
                if value.startswith('https://'):
                    parts = urlsplit(value)
                    origins.add(f'https://{parts.netloc}')
                else:
                    if not re.fullmatch(r'[\w./%+-]+', value) or '..' in value.split('/'):
                        raise ValueError('Unexpected image path: ' + value[:100])
                    if key in ('m','i'):
                        routes.add('/' + value.strip('/').rsplit('/',1)[0])
            else: walk(value,lib)

for name, records in rows.items():
    if name in ('poses.json','portraits.json','costumes.json','anime.json'):
        for record in records:
            slug = str(record['id'])
            if not re.fullmatch(r'[\w.-]+',slug) or slug in ('.','..'):
                raise ValueError('Unsafe detail page id in ' + name)
    walk(records, name)
print('Verified manifests:', {n:len(v) for n,v in rows.items()}, flush=True)
for f in (repo/'src').iterdir():
    if f.suffix in ('.png','.svg','.webmanifest'):
        shutil.copyfile(f,dist/f.name)

poses = rows['poses.json']
# Do not publish Functions as static files. Pages compiles the repo-root functions/.
post.run(dict(dist_dir=str(dist), src_dir=str(repo/'src'), functions_dir='',
              site=site, asset_host=media, catalogs=catalogs, hotlink_origins=sorted(origins),
              urls_path=str(out/'urls.txt'), indexnow_key_path=str(out/'indexnow.key'),
              data=dict(poses={p['id']:p for p in poses},poses_list=poses,
                        costumes=rows['costumes.json'],anime=rows['anime.json'],portraits=rows['portraits.json'])))
(dist/'_redirects').write_text(''.join(f'{p}/* {release}{p}/:splat 302\n' for p in sorted(routes)),encoding='utf8')
from cors_overlay import install
install(dist)
subprocess.run([sys.executable, '-X','utf8', str(repo/'tests/check_csp.py'),str(dist)],check=True)
print('Routes:', sorted(routes), 'Files:',sum(f.is_file() for f in dist.rglob('*')), flush=True)
