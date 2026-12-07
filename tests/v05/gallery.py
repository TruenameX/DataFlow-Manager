"""Contact sheets of actual E2E images; no added plotting dependencies."""
import json
import os
from pathlib import Path
import subprocess
ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'tests/v05'
files=sorted(p for p in (OUT/'screenshots').glob('*.png') if p.name!='failure.png')
style='body{font:16px system-ui;background:#e8edf2;color:#18232e;margin:20px}main{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}figure{margin:0;background:white;padding:6px}img{width:100%;display:block}figcaption{padding:6px;overflow-wrap:anywhere}a{color:inherit}'
def items(paths):return ''.join(f'<figure><a href="screenshots/{p.name}"><img src="screenshots/{p.name}"></a><figcaption>{p.name}</figcaption></figure>' for p in paths)
(OUT/'index.html').write_text(f'<!doctype html><meta charset="utf-8"><title>Execution v0.5 visual evidence</title><style>{style}</style><h1>ETL Execution Engine v0.5</h1><p>Actual synthetic PG14/18 HTTP Browser ETL; owner evaluation required before release tag.</p><main>{items(files)}</main>')
contacts=[]
for theme in ('light','dark'):
    for scale in (100,125,150):
        chosen=[p for p in files if p.name.startswith(f'{theme}-{scale}-')]
        path=OUT/f'contact-{theme}-{scale}.html'
        path.write_text(f'<!doctype html><meta charset="utf-8"><style>{style}</style><h1>{theme} · {scale}% · Execution</h1><main>{items(chosen)}</main>')
        contacts.append({'url':path.as_uri(),'path':str(OUT/f'contact-{theme}-{scale}.png')})
chosen=[p for p in files if p.name.startswith(('responsive-','retina-'))]
path=OUT/'contact-responsive.html';path.write_text(f'<!doctype html><meta charset="utf-8"><style>{style}</style><h1>CSS viewports / HiDPI</h1><main>{items(chosen)}</main>')
contacts.append({'url':path.as_uri(),'path':str(OUT/'contact-responsive.png')})
code="""import {chromium} from '@playwright/test';const b=await chromium.launch({headless:true,args:['--disable-crash-reporter']});const p=await b.newPage({viewport:{width:2000,height:1000}});for(const item of JSON.parse(process.env.DFM_CONTACTS)){await p.goto(item.url);await p.locator('img').evaluateAll(imgs=>Promise.all(imgs.map(i=>i.decode())));await p.screenshot({path:item.path,fullPage:true})}await b.close();"""
subprocess.run([str(ROOT/'frontend/node_modules/.bin/node'),'--input-type=module','-e',code],cwd=ROOT/'frontend',
    env={'PATH':os.defpath,'PLAYWRIGHT_BROWSERS_PATH':str(ROOT/'frontend/.browsers'),'DFM_CONTACTS':json.dumps(contacts)},check=True)
print(f'PASS gallery {len(files)} originals / {len(contacts)} contact sheets; visual inspection still required')
