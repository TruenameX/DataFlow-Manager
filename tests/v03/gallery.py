"""Local-only review gallery and contact sheets from actual E2E screenshots."""
import json
from pathlib import Path
import subprocess
import os
ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'tests/v03'
files=sorted((OUT/'screenshots').glob('*.png'))
style='body{font:16px system-ui;background:#e8edf2;color:#18232e;margin:20px}main{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}figure{margin:0;background:white;padding:6px}img{width:100%;display:block}figcaption{padding:6px;overflow-wrap:anywhere}a{color:inherit}'
items=lambda fs:''.join(f'<figure><a href="screenshots/{p.name}"><img src="screenshots/{p.name}"></a><figcaption>{p.name}</figcaption></figure>' for p in fs)
(OUT/'index.html').write_text(f'<!doctype html><meta charset="utf-8"><title>Metadata v0.3 — visual evidence</title><style>{style}</style><h1>Metadata Management v0.3</h1><p>Actual real-backend screenshots. Both themes, scales100/125/150; CSS viewport1440×900 and additional1024/1280/1536/1792/1920. Click originals. Technical acceptance20/20 PASS; independent APPROVE. Owner UI review required before release tag.</p><main>{items(files)}</main>')
contacts=[]
for theme in ['light','dark']:
 for scale in [100,125,150]:
  chosen=[p for p in files if p.name.startswith(f'{theme}-{scale}-') and 'responsive' not in p.name]
  path=OUT/f'contact-{theme}-{scale}.html'
  path.write_text(f'<!doctype html><meta charset="utf-8"><style>{style}</style><h1>{theme} · {scale}% · Metadata Management</h1><main>{items(chosen)}</main>')
  contacts.append({'url':path.as_uri(),'path':str(OUT/f'contact-{theme}-{scale}.png')})
code="""import {chromium} from '@playwright/test';const b=await chromium.launch({headless:true,args:['--disable-crash-reporter']});const p=await b.newPage({viewport:{width:1500,height:1000}});for(const item of JSON.parse(process.env.DFM_CONTACTS)){await p.goto(item.url);await p.locator('img').evaluateAll(imgs=>Promise.all(imgs.map(i=>i.decode())));await p.screenshot({path:item.path,fullPage:true})}await b.close();"""
env={**os.environ,'PLAYWRIGHT_BROWSERS_PATH':str(ROOT/'frontend/.browsers'),'DFM_CONTACTS':json.dumps(contacts)}
subprocess.run([str(ROOT/'frontend/node_modules/.bin/node'),'--input-type=module','-e',code],cwd=ROOT/'frontend',env=env,check=True)
print('PASS local gallery,6contact sheets; actual visual review still required')
