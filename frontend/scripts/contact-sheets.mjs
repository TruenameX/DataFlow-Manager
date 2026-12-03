import {chromium} from '@playwright/test';
import {readFile} from 'node:fs/promises';
import path from 'node:path';
const root=path.resolve('tests/v02/screenshots');
const browser=await chromium.launch({headless:true});
try{
 const page=await browser.newPage({viewport:{width:1440,height:1480},deviceScaleFactor:1});
 for(const theme of ['light','dark'])for(const width of [1920,1440,1280,1024]){
  let content='<body style="margin:0;background:#b8c2ca;font:14px sans-serif;display:grid;grid-template-columns:repeat(2,720px);gap:0">';
  for(const screen of ['dashboard','catalog','detail','create','edit','check','settings']){
   const file=`${theme}-${width}-${screen}.png`;const image=await readFile(path.join(root,file));
   content+=`<div style="height:370px;overflow:hidden"><p style="margin:4px 8px">${file}</p><img style="width:720px;height:340px;object-fit:contain;object-position:top left" src="data:image/png;base64,${image.toString('base64')}"></div>`;
  }
  await page.setContent(content+'</body>');await page.locator('img').evaluateAll(imgs=>Promise.all(imgs.map(img=>img.decode())));
  await page.screenshot({path:path.join(root,`contact-${theme}-${width}.png`)});
 }
}finally{await browser.close();}
