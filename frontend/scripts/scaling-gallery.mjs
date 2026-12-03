import {chromium} from '@playwright/test';
import {readFile,writeFile,mkdir} from 'node:fs/promises';
import path from 'node:path';
const root=path.resolve('tests/ui_scaling');const screens=['dashboard','catalog','detail','create','edit','check','delete','settings'];
const sizes=['1024x768','1280x800','1440x900','1536x960','1792x1120','1920x1080'];
await mkdir(path.join(root,'contact'),{recursive:true});
const browser=await chromium.launch({headless:true});
try{
 const page=await browser.newPage({viewport:{width:1440,height:2440}});
 for(const size of sizes)for(const theme of ['light','dark']){
  let body='<body style="margin:0;background:#b8c2ca;font:14px system-ui;display:grid;grid-template-columns:repeat(3,480px)">';
  for(const screen of screens)for(const scale of [100,125,150]){
   const file=`${theme}-${size}-${scale}-${screen}.png`;const png=await readFile(path.join(root,'screenshots',file));
   body+=`<div style="height:305px"><div style="height:23px;padding:3px 6px">${screen} · ${size} · ${scale}% · ${theme}</div><img style="width:480px;height:280px;object-fit:contain;object-position:top left" src="data:image/png;base64,${png.toString('base64')}"></div>`;
  }
  await page.setContent(body+'</body>');await page.locator('img').evaluateAll(imgs=>Promise.all(imgs.map(img=>img.decode())));await page.screenshot({path:path.join(root,'contact',`${theme}-${size}.png`)});
 }
}finally{await browser.close();}
let html=`<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>DataOps Console · UI Scaling · До и после</title><style>body{background:#10151d;color:#e2e8f0;font:16px/1.5 system-ui;margin:24px}a{color:#5eead4}h1{font-size:28px}select,button{font:inherit;padding:8px;background:#171f29;color:inherit;border:1px solid #2b3744;border-radius:4px}nav{display:flex;gap:12px;flex-wrap:wrap;position:sticky;top:0;background:#10151d;padding:12px 0;z-index:2}section{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:16px}figure{margin:0;border:1px solid #2b3744;border-radius:6px;padding:12px}img{width:100%;height:auto}figcaption{padding:10px 0}#compare{grid-template-columns:1fr 1fr}.shot[hidden]{display:none}</style><h1>DataOps Console — читаемость и масштаб</h1><p>Базовый текст16px/вспомогательный14px, scale90/100/110/125/150. Плотность независима. Все изображения — реальные screenshots браузера с реальным FastAPI/PostgreSQL. CSS viewport отличается от физического raster DPR2.</p><h2>До / после</h2><section id="compare">`;
for(const [before,after,label] of [['light-1440-dashboard.png','light-1440x900-100-dashboard.png','Обзор100%'],['dark-1440-catalog.png','dark-1440x900-125-catalog.png','Каталог125%'],['light-1024-create.png','light-1024x768-150-create.png','Создание150%'],['dark-1440-settings.png','dark-1440x900-125-settings.png','Настройки125%']]){
 html+=`<figure><a href="before/${before}"><img loading="lazy" src="before/${before}"></a><figcaption>До · ${label.split('%')[0].replace(/[0-9]/g,'')}</figcaption></figure><figure><a href="screenshots/${after}"><img loading="lazy" src="screenshots/${after}"></a><figcaption>После · ${label}</figcaption></figure>`;
}
html+='</section><h2>Все8 экранов /2 темы /3 масштаба /6 viewport</h2><nav><select id="theme"><option>light</option><option>dark</option></select><select id="size">'+sizes.map(v=>`<option ${v==='1792x1120'?'selected':''}>${v}</option>`).join('')+'</select><select id="scale"><option>100</option><option selected>125</option><option>150</option></select></nav><section id="shots">';
for(const theme of ['light','dark'])for(const size of sizes)for(const scale of [100,125,150])for(const screen of screens){const file=`${theme}-${size}-${scale}-${screen}.png`;html+=`<figure class="shot" data-theme="${theme}" data-size="${size}" data-scale="${scale}"><a href="screenshots/${file}"><img loading="lazy" src="screenshots/${file}" alt="${screen} ${scale}% ${size} ${theme}"></a><figcaption>${screen} · ${size} · ${scale}% · ${theme}</figcaption></figure>`;}
html+='</section><h2>Retina / DPR2</h2><a href="screenshots/retina-dpr2-1536-125-settings.png">1536×960 CSSpx, DPR2,125% (3072×1920 raster)</a><p><a href="REPORT.md">Отчёт, размеры, проверки и ограничения</a></p><script>const apply=()=>document.querySelectorAll(".shot").forEach(s=>s.hidden=s.dataset.theme!==document.querySelector("#theme").value||s.dataset.size!==document.querySelector("#size").value||s.dataset.scale!==document.querySelector("#scale").value);document.querySelectorAll("nav select").forEach(s=>s.onchange=apply);apply();</script></html>';
await writeFile(path.join(root,'index.html'),html);
