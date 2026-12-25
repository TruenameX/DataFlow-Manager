import { chromium } from "../../../frontend/node_modules/@playwright/test/index.mjs";
import assert from "node:assert/strict";
const [url, pipeline, run] = process.argv.slice(2);
const browser = await chromium.launch();
const page = await browser.newPage({viewport:{width:1440,height:900}});
page.setDefaultTimeout(12000);
const button = name => page.getByRole("button",{name}).first();
let step="settings";
try {
  await page.goto(url+"/settings");
  await button("Проверить mTLS").click();
  await page.getByText(/Шлюз подтвердил профиль/).waitFor();
  step="pipeline";
  await page.goto(url+"/pipelines/"+pipeline);
  await button("Подготовить запуск").click();
  step="backend";
  await page.getByLabel("Движок исполнения").selectOption("demo");
  await page.getByText(/План v1 · Pipeline/).waitFor();
  step="prepare";
  await button("Подготовить без экспорта").click();
  await page.waitForURL(url+"/execution/"+run);
  step="export";
  await button(/Условия экспорта/).click();
  const confirm=button(/Подтверждаю.*запустить ETL/);
  assert(await confirm.isDisabled());
  await page.getByLabel(/Разрешаю передачу/).check();
  // Remove consent in transit. The response comes from the real execution API.
  step="refusal";
  await page.route("**/runs/"+run+"/start",route=>{
    const body=route.request().postDataJSON();
    assert.equal(body.export.cluster,"demo");
    delete body.export;
    return route.continue({postData:JSON.stringify(body)});
  });
  const reply=page.waitForResponse(r=>r.url().endsWith("/runs/"+run+"/start"));
  await confirm.click();
  const response=await reply;
  assert(response.status()>=400 && response.status()<500);
  assert.match(await response.text(),/target_confirmation_required/);
  await page.getByText(/Подтвердите каждое назначение/).first().waitFor();
  console.log("export-refused");
  step="cancel";
  await button("Вернуться").click();
  await button(/Отменить запуск/).click();
  await button("Запросить отмену").click();
  await page.getByText("Отменён",{exact:true}).first().waitFor();
  console.log("cancelled");
} catch(e) {
  console.log("failed",step,e.name);
  process.exitCode=1;
} finally { await browser.close(); }
