import { chromium } from "@playwright/test";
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
  await confirm.click();
  step="monitor";
  const monitor=page.getByLabel("Состояние задания Spark");
  await monitor.getByText(/Application app-/).waitFor({timeout:145000});
  await monitor.getByText(/SUCCEEDED/).waitFor({timeout:65000});
  step="history";
  for(const theme of ["light","dark"]) for(const scale of [100,125,150]){
    await page.evaluate(({theme,scale})=>localStorage.setItem("dfm-ui-v2",JSON.stringify({state:{theme,scale},version:0})),{theme,scale});
    await page.goto(url+"/execution");
    await page.locator("tbody tr").filter({hasText:"Spark final"}).first().waitFor();
    step="reload";
    await page.goto(url+"/execution/"+run);
    await monitor.getByText(/Application app-/).waitFor();
    await monitor.getByText(/SUCCEEDED/).waitFor();
    assert(await monitor.locator("dd").allTextContents().then(x=>x.includes("62")&&x.includes("8")));
    step="target";
    await button(/Целевые транзакции/).click();
    await page.getByText("Commit подтверждён",{exact:true}).first().waitFor();
    assert.equal(await page.locator("table tbody tr").filter({hasText:"Commit подтверждён"}).first().locator("td").nth(3).innerText(),"8");
    step="width";
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    console.log("history",theme,scale);
  }
  console.log("browser-complete");
} catch(e) {
  console.log("failed",step,e.name);
  process.exitCode=1;
} finally { await browser.close(); }
