import { test, expect } from "@playwright/test";
import { readFileSync, writeFileSync, mkdirSync, existsSync } from "node:fs";
import path from "node:path";
const fixture = JSON.parse(readFileSync(process.env.DFM_ANALYTICAL_FIXTURE!, "utf8"));
const out = process.env.DFM_ANALYTICAL_SCREENSHOTS!;
const names: Record<string,string> = {greenplum:"Greenplum",vertica:"Vertica",starrocks:"StarRocks",teradata:"Teradata"};
for (const ident of Object.keys(fixture.connections)) test(`${ident}: real create/check/discover/offline/explicit native write`, async ({page,request}) => {
  const item=fixture.connections[ident]; const errors:string[]=[]; page.on("pageerror",e=>errors.push(e.message));
  await page.setViewportSize({width:1536,height:1100}); await page.goto("/connectors");
  await page.getByRole("button",{name:"Создать подключение "+names[ident],exact:true}).click();
  const form=page.locator("form.connector-form").first();
  await form.locator('[name="name"]').fill("Browser "+ident+" "+item.pipeline);
  for(const [key,value] of Object.entries(item.configuration)) if(value!==null && key!=="tls")
    { const field=form.locator(`[name="config-${key}"]`); if(await field.evaluate(e=>e.tagName)==="SELECT") await field.selectOption(String(value)); else await field.fill(String(value)); }
  for(const [key,value] of Object.entries(item.credentials)) await form.locator(`[name="auth-${key}"]`).fill(String(value));
  const created=page.waitForResponse(r=>r.url().endsWith("/api/v1/connections") && r.request().method()==="POST");
  await form.getByRole("button",{name:"Сохранить подключение",exact:true}).click();
  const response=await created; expect(response.status()).toBe(201); const saved=await response.json();
  expect(JSON.stringify(saved)).not.toContain(item.credentials.password);
  await expect(page.getByLabel("Активное подключение")).toHaveValue(saved.source_id);
  await page.getByRole("button",{name:"Проверить подключение",exact:true}).click();
  await expect(page.getByRole("status")).toHaveText("Подключение установлено",{timeout:60000});
  await page.getByRole("button",{name:"Обнаружить Dataset",exact:true}).click();
  await expect(page.getByLabel("Обнаруженные Dataset",{exact:true})).toBeVisible({timeout:60000});
  await page.getByLabel("Имя таблицы / object key / новый dataset prefix").fill(item.dataset);
  const metadata=page.waitForResponse(r=>r.url().endsWith(`/connections/${saved.source_id}/metadata`) && r.request().method()==="POST");
  await page.getByRole("button",{name:"Сохранить снимок Dataset",exact:true}).click();
  const snapshot=(await (await metadata).json()).id; expect(snapshot).toBeTruthy();
  await expect(page.getByLabel("Offline Object Inspector",{exact:true})).toBeVisible({timeout:60000});
  await page.getByRole("combobox",{name:"Подключение для сравнения",exact:true}).selectOption(saved.source_id);
  await expect(page.getByRole("combobox",{name:"Снимок для сравнения",exact:true}).locator(`option[value="${snapshot}"]`)).toHaveCount(1);
  await page.getByRole("combobox",{name:"Снимок для сравнения",exact:true}).selectOption(snapshot);
  await page.getByRole("button",{name:"Сравнить Dataset offline",exact:true}).click();
  await expect(page.getByLabel("Результат offline сравнения")).toContainText('"status": "unchanged"');
  const download=page.waitForEvent("download");await page.getByRole("button",{name:"Экспорт сохранённого снимка JSON",exact:true}).click();await download;
  const before=await request.get(`/api/v1/connections/${saved.source_id}`);expect(JSON.stringify(await before.json())).not.toContain(item.credentials.password);
  await page.goto("/pipelines/"+item.pipeline); await page.getByRole("button",{name:"Подготовить запуск",exact:true}).click();
  await expect(page.getByText("Запись разрешена",{exact:true})).toBeVisible();
  await page.getByRole("button",{name:"Проверить готовность",exact:true}).click();await page.waitForURL(/\/execution\/[a-f0-9-]+$/);
  const run=page.url().split("/").pop()!;await expect(page.getByRole("button",{name:"Запустить ETL…"})).toBeEnabled({timeout:60000});
  await page.getByRole("button",{name:"Запустить ETL…"}).click();await page.getByRole("button",{name:"Подтверждаю: запустить ETL"}).click();
  await expect(page.locator(".page-heading").getByText("Завершён",{exact:true})).toBeVisible({timeout:60000});
  const targets=await (await request.get(`/api/v1/execution/runs/${run}/targets`)).json();expect(targets[0].state).toBe(ident==="starrocks"?"PUBLISHED":"COMMITTED");expect(targets[0].effects.strategy).toBe(ident==="starrocks"?"asynchronous_load":"transactional_commit"); if(ident==="starrocks"){expect(targets[0].effects.loads.length).toBeGreaterThan(0);expect(targets[0].effects.loads.every((l:any)=>l.publication_status==="PUBLISHED")).toBe(true);}
  const records=existsSync(fixture.result)?JSON.parse(readFileSync(fixture.result,"utf8")):{}; records[ident]={run,source:saved.source_id,snapshot,targets};writeFileSync(fixture.result,JSON.stringify(records));
  expect(JSON.stringify(await page.evaluate(()=>localStorage))).not.toContain(item.credentials.password);expect(errors).toEqual([]);
});
test("analytical catalog, forms, offline inspector, native outcomes both themes/scales",async({page,browser,baseURL})=>{
  mkdirSync(out,{recursive:true});const records=JSON.parse(readFileSync(fixture.result,"utf8")); const selected=Object.keys(fixture.connections);
  await page.setViewportSize({width:1536,height:1100});
  for(const theme of ["light","dark"]) for(const scale of [100,125,150]){
    await page.goto("/settings");await page.getByLabel("Тема",{exact:true}).selectOption(theme);await page.getByLabel("Масштаб интерфейса",{exact:true}).selectOption(String(scale));
    await page.getByLabel("Показывать результаты",{exact:true}).uncheck();await page.getByLabel("Показывать Explorer",{exact:true}).setChecked(scale===100);
    await page.goto("/connectors");await expect(page.getByRole("heading",{name:"Коннекторы",exact:true})).toBeVisible();
    await expect(page.getByRole("button",{name:"Создать подключение Greenplum",exact:true})).toBeVisible();
    await expect(page.getByRole("button",{name:"Создать подключение Teradata",exact:true})).toBeDisabled();
    await page.screenshot({path:path.join(out,`${theme}-${scale}-catalog.png`)});
    for(const ident of selected){
      await page.getByRole("button",{name:"Создать подключение "+names[ident],exact:true}).click();
      const form=page.locator("form.connector-form").first();await form.scrollIntoViewIfNeeded();
      await page.screenshot({path:path.join(out,`${theme}-${scale}-${ident}-form.png`)});
      await form.getByRole("button",{name:"Сохранить подключение",exact:true}).scrollIntoViewIfNeeded();
      await page.screenshot({path:path.join(out,`${theme}-${scale}-${ident}-form-bottom.png`)});await form.getByRole("button",{name:"Отмена",exact:true}).click();
      if(!records[ident])continue;
      await page.getByLabel("Активное подключение").selectOption(records[ident].source);
      await page.getByRole("combobox",{name:"Offline-снимок",exact:true}).selectOption(records[ident].snapshot);
      const inspector=page.getByLabel("Offline Object Inspector",{exact:true});await expect(inspector).toBeVisible();await inspector.scrollIntoViewIfNeeded();
      await page.screenshot({path:path.join(out,`${theme}-${scale}-${ident}-metadata.png`)});
    }
    await page.goto("/execution/"+records[selected[0]].run);await page.getByRole("navigation",{name:"Разделы запуска"}).getByRole("button",{name:"Целевые транзакции",exact:true}).click();
    await expect(page.locator("td").filter({hasText:selected[0]==="starrocks"?"asynchronous_load":"transactional_commit"}).first()).toBeVisible();await page.screenshot({path:path.join(out,`${theme}-${scale}-transaction.png`)});
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2)).toBe(true);
  }
  for(const theme of ["light","dark"]){
    const context=await browser.newContext({baseURL,viewport:{width:1536,height:960},deviceScaleFactor:2});
    const retina=await context.newPage();await retina.goto("/settings");
    await retina.getByLabel("Тема",{exact:true}).selectOption(theme);
    await retina.getByLabel("Масштаб интерфейса",{exact:true}).selectOption("125");
    await retina.getByLabel("Показывать Explorer",{exact:true}).uncheck();
    await retina.getByLabel("Показывать результаты",{exact:true}).uncheck();
    await retina.goto("/connectors");await expect(retina.getByRole("button",{name:"Создать подключение Greenplum",exact:true})).toBeVisible();
    await retina.screenshot({path:path.join(out,`retina-${theme}-125-catalog.png`)});
    expect(await retina.evaluate(()=>devicePixelRatio)).toBe(2);await context.close();
  }
});

test("Teradata NOT VERIFIED is enforced by backend as well as catalog",async({page,request})=>{
 await page.goto('/connectors');await expect(page.getByRole('button',{name:'Создать подключение Teradata',exact:true})).toBeDisabled();
 const response=await request.post('/api/v1/connections',{data:{connector_id:'teradata',connector_config_version:1,name:'Unverified must not connect',configuration:{host:'127.0.0.1',port:443,database:'synthetic'},authentication_method:'password',credentials:{username:'synthetic',password:'synthetic-only-not-a-real-credential'},read_enabled:true}});
 expect(response.status()).toBeGreaterThanOrEqual(400);expect(response.status()).toBeLessThan(500);
});
