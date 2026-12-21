"""Insert additional checks only in the session copy of storage-browser.mjs."""
if not __debug__:
    raise RuntimeError('Assertions required for ST05')
from pathlib import Path
import hashlib
import json
import os

here=Path(__file__).parent
manifest=json.loads((here/'CANDIDATE_MANIFEST.json').read_text())
b=Path('/private/tmp/dfm-st05-fa11ceb01bc8')
assert json.loads((b/'.owner').read_text()) == [os.getuid(),b.stat().st_dev,b.stat().st_ino,manifest['initial']['candidate'][:12]]
name='frontend/scripts/storage-browser.mjs'
p=b/name
assert hashlib.sha256(p.read_bytes()).hexdigest()==manifest['sha256'][name]
code=p.read_text()
insert='''  await page.goto("/");
  await expect(page.getByRole("heading",{name:"Обзор рабочей среды"})).toBeVisible();
  await page.goto("/sources");
  await expect(page.getByRole("heading",{name:"Источники данных",exact:true})).toBeVisible();
  expect(await page.evaluate(()=>window.devicePixelRatio)).toBe(2);
  result.checks.push("Dashboard, Source Management and DPR=2");
'''
probe='''  phase="resource-limit";
  const excessive = explorer.getByRole("checkbox", { name: /zz-limit[.]csv$/ });
  await excessive.check();
  const refused = page.waitForResponse(r => r.url().endsWith("/preview") && r.request().method()==="POST");
  await button(explorer,"Preview Data").click();
  const refusal=await (await refused).json();
  expect(refusal.status).toBe("failed");
  expect(refusal.error_category).toBe("resource_limit");
  await expect(explorer.getByText("Операция отклонена · resource_limit")).toBeVisible();
  await expect(field(page, "Предпросмотр данных")).toHaveCount(0);
  await excessive.uncheck();
  result.checks.push("real oversized CSV preview refused, safe resource_limit and no rows");
'''
for marker,extra in [('  await page.goto("/connectors");',insert),('  const first = explorer.getByRole("checkbox"',probe)]:
    assert marker in code
    index=code.index(marker,code.index('page.on("pageerror"'))
    code=code[:index]+extra+code[index:]
p.write_text(code)
