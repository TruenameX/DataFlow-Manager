import { test, expect } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";

const pipeline = process.env.DFM_PIPELINE_ID!;
const prefix = process.env.DFM_PIPELINE_NAME!;
const out = resolve("../tests/v04/screenshots");
test.afterEach(async({page},info)=>{if(info.status!==info.expectedStatus && info.title.startsWith('real saved')){
  writeFileSync(resolve(process.env.DFM_PIPELINE_ARTIFACTS!, 'diagnostic.txt'), await page.locator('body').innerText());
  await page.screenshot({path:resolve(process.env.DFM_PIPELINE_ARTIFACTS!,'diagnostic.png')});
}});
test('legacy source CRUD and explicit Connection Check regression',async({page})=>{
  test.skip(!process.env.DFM_E2E_URL,'Requires attested v04 live harness');
  const name=prefix+' Legacy';
  await page.goto('/sources/new');
  await page.getByLabel('Название',{exact:true}).fill(name);
  await page.getByLabel('Host',{exact:true}).fill('127.0.0.1');
  await page.getByLabel('Port',{exact:true}).fill(process.env.DFM_SOURCE_PORT!);
  await page.getByLabel('Database',{exact:true}).fill(process.env.DFM_SOURCE_DATABASE!);
  await page.getByLabel('Username',{exact:true}).fill(process.env.DFM_SOURCE_USER!);
  await page.getByLabel('Пароль',{exact:true}).fill(process.env.DFM_SOURCE_PASSWORD!);
  await page.getByRole('button',{name:'Сохранить',exact:true}).click();
  await expect(page.getByRole('heading',{name,exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Проверить подключение',exact:true}).click();
  await expect(page.locator('.check-summary')).toContainText('Подключение установлено');
  await page.getByRole('button',{name:`Редактировать ${name}`,exact:true}).click();
  await page.getByLabel('Название',{exact:true}).fill(name+' edited');
  await page.getByRole('button',{name:'Сохранить',exact:true}).click();
  await expect(page.getByRole('heading',{name:name+' edited',exact:true})).toBeVisible();
  const stored=await page.evaluate(()=>JSON.stringify({local:{...localStorage},session:{...sessionStorage}}));
  expect(stored).not.toContain(process.env.DFM_SOURCE_PASSWORD!);
  await page.getByRole('button',{name:`Удалить ${name} edited`,exact:true}).click();
  await page.getByRole('dialog').getByRole('button',{name:'Отмена',exact:true}).click();
  await expect(page.getByRole('heading',{name:name+' edited',exact:true})).toBeVisible();
  await page.getByRole('button',{name:`Удалить ${name} edited`,exact:true}).click();
  await page.getByRole('dialog').getByRole('button',{name:'Удалить конфигурацию',exact:true}).click();
  await expect(page.getByRole('heading',{name:name+' edited',exact:true})).not.toBeVisible();
});
test("real saved metadata, offline graph editing, versions, plans, imports and scaled themes", async ({page,request}) => {
  test.skip(!process.env.DFM_E2E_URL, "Requires attested v04 live harness");
  const errors: string[]=[];let sourceOperations=0;
  page.on("pageerror",e=>{errors.push(e.message);console.log('PAGE_ERROR',e.message);});
  page.on("request",r=>{if(r.method()==="POST" && /\/(check|collections|schemas)$/.test(r.url())) sourceOperations++;});
  await page.setViewportSize({width:1440,height:900});
  await page.goto("/pipelines");
  await expect(page.getByRole("heading",{name:"Потоки данных",exact:true})).toBeVisible();
  await page.getByRole("button",{name:"Создать поток",exact:true}).click();
  const dialog=page.getByRole("dialog",{name:"Новый поток"});
  await dialog.getByLabel("Название",{exact:true}).fill(prefix+" UI draft");
  await dialog.getByRole("button",{name:"Создать",exact:true}).click();
  await expect(page.getByLabel("Название потока",{exact:true})).toHaveValue(prefix+" UI draft");
  const palette=page.locator(".pipeline-palette");
  await palette.getByRole("button",{name:/Filter/}).click();
  await expect(page.locator(".react-flow__node")).toHaveCount(1);
  await page.getByRole("button",{name:"Undo",exact:true}).click();
  await expect(page.locator(".react-flow__node")).toHaveCount(0);
  await page.getByRole("button",{name:"Redo",exact:true}).click();
  await expect(page.locator(".react-flow__node")).toHaveCount(1);
  await page.getByRole("button",{name:"Сохранить",exact:true}).click();
  await expect(page.locator(".pipeline-heading small")).toContainText("ревизия 2");
  const id=page.url().split("/").at(-1)!;
  const saved=await (await request.get(`/api/v1/pipelines/${id}`)).json();
  expect(saved.validation.structural_valid).toBe(false);
  await page.locator(".react-flow__node").first().click();
  await page.locator(".pipeline-toolbar").getByRole("button",{name:"Удалить",exact:true}).click();
  await page.getByRole("button",{name:"Сохранить",exact:true}).click();
  await expect(page.locator(".pipeline-heading small")).toContainText("ревизия 3");
  expect((await (await request.get(`/api/v1/pipelines/${id}`)).json()).definition.nodes).toHaveLength(0);
  // Real UI selection and connection, plus cycle preflight: graph with two unary
  // components allows one edge; the reverse edge must never be accepted.
  await palette.getByRole("button",{name:/Filter/}).click();
  await palette.getByRole("button",{name:/Distinct/}).click();
  await page.getByRole("button",{name:"Компоненты",exact:true}).click();
  await page.getByRole("button",{name:"Inspector",exact:true}).click();
  await page.getByRole("button",{name:"Расположить",exact:true}).click();
  await page.getByRole("button",{name:"fit view",exact:false}).click();
  const first=page.locator(".react-flow__node").nth(0),second=page.locator(".react-flow__node").nth(1);
  async function connect(from:typeof first,to:typeof first){
    const a=await from.locator('.react-flow__handle-right').boundingBox();
    const b=await to.locator('.react-flow__handle-left').boundingBox();
    expect(a).toBeTruthy();expect(b).toBeTruthy();
    await page.mouse.move(a!.x+a!.width/2,a!.y+a!.height/2);await page.mouse.down();
    await page.mouse.move(b!.x+b!.width/2,b!.y+b!.height/2,{steps:10});await page.mouse.up();
  }
  await connect(first,second);
  await expect(page.locator('.react-flow__edge')).toHaveCount(1);
  await connect(second,first);
  await expect(page.locator('.react-flow__edge')).toHaveCount(1);
  await page.getByRole("button",{name:"Сохранить",exact:true}).click();
  await expect(page.locator(".pipeline-heading small")).toContainText("ревизия 4");
  await page.getByRole('button',{name:'Компоненты',exact:true}).click();
  await palette.getByRole('button',{name:/Source/}).click();
  if(!(await page.getByRole('complementary',{name:'Inspector узла'}).isVisible()))
    await page.getByRole('button',{name:'Inspector',exact:true}).click();
  const refs=JSON.parse(process.env.DFM_PIPELINE_BINDINGS!);
  const ref=refs['Orders:orders'];
  const inspector=page.getByRole('complementary',{name:'Inspector узла'});
  await inspector.getByLabel('Подключение',{exact:true}).selectOption(ref.source_id);
  await inspector.getByLabel('Снимок',{exact:true}).selectOption(ref.snapshot_id);
  await inspector.getByRole('button',{name:/pipeline_demo.orders/}).click();
  await expect(inspector.locator('.badge')).toContainText('pipeline_demo.orders');
  await page.getByRole('button',{name:'Сохранить',exact:true}).click();
  await expect(page.locator('.pipeline-heading small')).toContainText('ревизия 5');
  const boundDraft=await(await request.get(`/api/v1/pipelines/${id}`)).json();
  expect(boundDraft.definition.nodes.find((n:{type:string})=>n.type==='Source').config.binding.snapshot_id).toBe(ref.snapshot_id);
  const widthBefore=(await inspector.boundingBox())!.width;
  await page.getByRole('separator',{name:'Ширина Inspector',exact:true}).focus();
  await page.keyboard.press('ArrowLeft');
  await expect.poll(async()=>(await inspector.boundingBox())!.width).toBeGreaterThan(widthBefore);
  await page.keyboard.press('ArrowRight');
  await page.getByLabel('Название потока',{exact:true}).focus();
  await page.keyboard.press('ControlOrMeta+s');
  await expect(page.locator('.pipeline-heading small')).toContainText('ревизия 6');
  // All thirteen components in a saved, server-validated real metadata model.
  await page.goto(`/pipelines/${pipeline}`);
  await expect(page.locator(".react-flow__node")).toHaveCount(14);
  await expect(page.locator(".pipeline-validation")).toContainText("REVIEW_REQUIRED");
  await page.getByRole("button",{name:"Версии / Plan / SQL",exact:true}).click();
  const history=page.getByRole("dialog",{name:"Версии и спецификация"});
  await history.getByRole("button",{name:"Logical Plan",exact:true}).click();
  await expect(history.locator("pre")).toContainText('"execution_supported": false');
  await history.getByRole("button",{name:"SQL Preview",exact:true}).click();
  await expect(history.locator("pre")).toContainText('"executed": false');
  await history.getByRole("button",{name:"Закрыть",exact:true}).click();
  const version=await (await request.get(`/api/v1/pipelines/${pipeline}/versions/1`)).json();
  const snapshotRefs=Object.values(JSON.parse(process.env.DFM_PIPELINE_BINDINGS!)) as {source_id:string;snapshot_id:string;object_index:number}[];
  const exported=await (await request.get(`/api/v1/pipelines/${pipeline}/export?format=json`)).json();
  const unmapped=await request.post('/api/v1/pipelines/import',{data:{...exported,name:prefix+' Imported'}});
  expect(unmapped.status()).toBe(201);
  expect((await unmapped.json()).validation.structural_valid).toBe(false);
  const stale=await request.patch(`/api/v1/pipelines/${id}`,{data:{expected_revision:1,name:prefix+' conflict'}});
  expect(stale.status()).toBe(409);
  expect(version).toBeTruthy();expect(snapshotRefs.length).toBeGreaterThan(0);
  mkdirSync(out,{recursive:true});const shots:string[]=[];
  for(const theme of ['light','dark'])for(const scale of [100,125,150]){
    await page.goto('/settings');
    await page.getByLabel('Тема',{exact:true}).selectOption(theme);
    await page.getByLabel('Масштаб интерфейса',{exact:true}).selectOption(String(scale));
    const shot=async(name:string)=>{await page.screenshot({path:resolve(out,`${theme}-${scale}-${name}.png`)});shots.push(`${theme}-${scale}-${name}.png`);};
    await page.goto('/pipelines');await expect(page.getByRole('heading',{name:'Потоки данных',exact:true})).toBeVisible();
    await expect(page.locator('.pipeline-catalog').getByRole('button',{name:prefix+' · Sales model',exact:true})).toBeVisible();await shot('catalog');
    await page.goto(`/pipelines/${pipeline}`);await expect(page.locator('.react-flow__node')).toHaveCount(14);
    await page.getByRole('button',{name:'Компоненты',exact:true}).click();
    await page.getByRole('button',{name:'Inspector',exact:true}).click();
    await page.getByRole('button',{name:'fit view',exact:false}).click();await shot('canvas');
    await page.getByRole('button',{name:'Максимизировать canvas',exact:true}).click();
    await page.getByRole('button',{name:'fit view',exact:false}).click();await shot('canvas-maximized');
    await page.getByRole('button',{name:'Восстановить',exact:true}).click();
    for(const node of ['orders','positive','computed','mapping','target']){
      const close=page.getByRole('button',{name:'Закрыть Inspector',exact:true});
      if(await close.isVisible())await close.click();
      await page.getByRole('button',{name:'fit view',exact:false}).click();
      await page.locator(`.react-flow__node[data-id="${node}"]`).click();
      await expect(page.getByRole('complementary',{name:'Inspector узла'})).toBeVisible();
      await expect(page.locator('.pipeline-inspector h2')).toContainText(({orders:'Source',positive:'Filter',computed:'Transform',mapping:'Mapping',target:'Target'} as Record<string,string>)[node]);
      if(node==='mapping')await inspector.getByRole('heading',{name:'Attribute Mapping',exact:true}).scrollIntoViewIfNeeded();
      if(node==='target')await inspector.getByLabel('Режим загрузки',{exact:true}).scrollIntoViewIfNeeded();
      await shot(node==='positive'?'expression':node);
      if(node==='mapping'){
        await inspector.locator('.mapping-visual [data-input-id]').first().click();
        await expect(inspector.locator('.mapping-connectors path')).toHaveCount(1);
        await shot('mapping-visual');
      }
    }
    await page.getByRole('button',{name:'Версии / Plan / SQL',exact:true}).click();
    await expect(history).toBeVisible();await expect(history.getByRole('button',{name:'Logical Plan',exact:true})).toBeVisible();await shot('versions');
    await history.getByRole('button',{name:'Logical Plan',exact:true}).click();await expect(history.locator('pre')).toBeVisible();await shot('plan');
    await history.getByRole('button',{name:'SQL Preview',exact:true}).click();await expect(history.locator('pre')).toContainText('"executed": false');await shot('sql-preview');
    await history.getByRole('button',{name:'Закрыть',exact:true}).click();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)).toBe(true);
  }
  for(const [width,height] of [[1024,768],[1280,800],[1440,900],[1536,960],[1792,1120],[1920,1080]]){
    await page.setViewportSize({width,height});
    await page.goto(`/pipelines/${pipeline}`);await expect(page.getByRole('button',{name:'Сохранить',exact:true})).toBeVisible();
    await expect.poll(async()=>(await page.locator('.pipeline-canvas').boundingBox())?.height??0).toBeGreaterThanOrEqual(100);
    await expect(page.locator('.pipeline-canvas')).toBeInViewport({ratio:.2});
    await expect(page.getByRole('button',{name:'Сохранить',exact:true})).toBeInViewport();
    if(width===1024){
      const before=(await page.locator('.pipeline-canvas').boundingBox())!.height;
      await expect(page.getByRole('button',{name:'fit view',exact:false})).toBeInViewport();
      await expect(page.locator('.react-flow__minimap')).not.toBeVisible();
      await page.getByRole('button',{name:'Максимизировать canvas',exact:true}).click();
      await expect.poll(async()=>(await page.locator('.pipeline-canvas').boundingBox())?.height??0).toBeGreaterThan(before);
      await page.getByRole('button',{name:'Восстановить',exact:true}).click();
    }
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)).toBe(true);
    const name=`responsive-${width}x${height}.png`;
    await page.screenshot({path:resolve(out,name)});shots.push(name);
  }
  expect(sourceOperations).toBe(0);expect(errors).toEqual([]);
  const storage=await page.evaluate(()=>({local:{...localStorage},session:{...sessionStorage}}));
  expect(JSON.stringify(storage)).not.toMatch(/password|ciphertext|Fernet|pipeline_demo|"nodes"/i);
  writeFileSync(resolve(out,'manifest.json'),JSON.stringify({shots,sourceOperations,pageErrors:errors,viewportWidths:[1024,1280,1440,1536,1792,1920]},null,2));
});
