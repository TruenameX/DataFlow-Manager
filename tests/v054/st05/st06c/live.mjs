import {createRequire} from "node:module";
import {resolve} from "node:path";
import {readFileSync,writeFileSync} from "node:fs";
import assert from "node:assert/strict";
const {chromium}=createRequire(resolve("package.json"))("@playwright/test");
const dir=import.meta.dirname;
const original=process.argv[2];
const demo=original?JSON.parse(readFileSync(dir+"/layouts.json"))[Number(original)]:JSON.parse(readFileSync(dir+"/example.json"));
const base="http://127.0.0.1:57258",route="/pipelines/"+demo.id;
const browser=await chromium.launch();
const page=await browser.newPage({viewport:{width:2120,height:1180},deviceScaleFactor:2,serviceWorkers:"block"});
const errors=[];
page.on("pageerror",e=>errors.push(e.name));
page.on("response",r=>{if(r.status()>=400)errors.push([new URL(r.url()).pathname,r.status()])});
await page.route("**/*",r=>{
 const u=new URL(r.request().url()),m=r.request().method();
 if(u.origin===base&&(m==="GET"||m==="PATCH"&&u.pathname==="/api/v1"+route||m==="POST"&&["/validate","/versions"].includes(u.pathname.slice(("/api/v1"+route).length))&&u.pathname.startsWith("/api/v1"+route)))return r.continue();
 return r.abort();
});
page.setDefaultTimeout(7500);
async function get(){
 const data=await page.evaluate(async path=>(await fetch("/api/v1"+path)).json(),route);
 if(original)demo.edges=data.definition.edges;else assert.deepEqual(data.definition.edges,demo.edges);
 return data;
}
async function settle(){
 await page.waitForFunction(({length,original})=>document.querySelectorAll(".react-flow__edge").length===length&&(original||document.querySelector('[data-id="union"] .pipeline-node-columns')?.textContent.includes("very_long_attribute")),{length:demo.edges.length,original});
 await page.evaluate(async()=>{await document.fonts.ready;for(let i=0;i<6;i++)await new Promise(requestAnimationFrame)});
}
async function measure(){
 await settle();
 const result=await page.evaluate(edges=>{
 const rect=e=>e.getBoundingClientRect();
 const nodes=[...document.querySelectorAll(".react-flow__node")],issues=[];
 const box=id=>document.querySelector('.react-flow__node[data-id="'+id+'"]');
 const lines=e=>{const r=new Range();r.selectNodeContents(e);return [...r.getClientRects()]};
 const cross=(a,b)=>a.left<b.right&&b.left<a.right&&a.top<b.bottom&&b.top<a.bottom;
 for(const n of nodes){
 const id=n.dataset.id,heading=rect(n.querySelector(".pipeline-node-heading")),schema=n.querySelector(".pipeline-node-columns");
 const ports=rect(n.querySelector(".pipeline-node-ports"));
 if(ports.top<heading.bottom-.1||ports.bottom>rect(schema).top+.1)issues.push([id,"order"]);
 for(const label of n.querySelectorAll(".pipeline-port-label span")){
 const handle=rect(label.parentElement.querySelector(".react-flow__handle"));
 if(Math.abs(handle.top+handle.height/2-rect(label).top-rect(label).height/2)>1)issues.push([id,"center"]);
 for(const line of lines(label))if(line.top<heading.bottom||lines(schema).some(s=>cross(line,s)))issues.push([id,"overlap"]);
 }
 for(const s of lines(schema))if(s.right>rect(n).right+1||s.bottom>rect(n).bottom+1||s.left<rect(n).left-1)issues.push([id,"clipping"]);
 for(const other of nodes)if(other!==n&&cross(rect(n),rect(other)))issues.push([id,other.dataset.id,"cards"]);
 }
 for(const e of edges){
 const path=document.querySelector('.react-flow__edge[data-id="'+e.id+'"] .react-flow__edge-path');
 for(const [id,port,out] of [[e.source,e.source_port,true],[e.target,e.target_port,false]]){
 const h=rect(box(id).querySelector('[data-handleid="'+port+'"]'));
 const p=path.getPointAtLength(out?0:path.getTotalLength()).matrixTransform(path.getScreenCTM());
 if(Math.abs(p.x-(out?h.right:h.left))>2||Math.abs(p.y-h.top-h.height/2)>2)issues.push([id,port,"edge"]);
 }
 }
 const root=document.documentElement;
 return {theme:root.dataset.theme,scale:getComputedStyle(root).fontSize,dpr:devicePixelRatio,zoom:new DOMMatrix(getComputedStyle(document.querySelector(".react-flow__viewport")).transform).a,join:box("join")?rect(box("join")).height:null,nodes:nodes.length,edges:edges.length,issues};
 },demo.edges);
 assert.equal(result.nodes,original==="0"?3:14);
 assert.deepEqual(result.issues,[]);
 return result;
}
try{
 await page.goto(base+route,{waitUntil:"networkidle"});
 const current=await get();
 console.log("initial",current.revision,current.latest_version,await measure());
 if(!original&&!current.latest_version){
 const before=await measure();
 await page.locator('.react-flow__node[data-id="join"] .pipeline-node-heading').click();
 const label=page.getByLabel("Название узла",{exact:true});
 await label.fill("Join — проверка геометрии длинного заголовка");
 const taller=await measure();
 assert(taller.join>before.join);
 await label.fill("Join");
 const after=await measure();
 assert.equal(after.join,before.join);
 await page.getByLabel("Закрыть Inspector").click();
 await page.getByText("Сведения и описание",{exact:true}).click();
 await page.getByLabel("Описание потока").fill("UAT-001 · Проверка карточек. Не повторять append в заполненный etl.result.");
 await page.getByText("Сведения и описание",{exact:true}).click();
 const published=page.waitForResponse(r=>r.request().method()==="POST"&&r.url().endsWith(route+"/versions"));
 await page.getByRole("button",{name:"Сохранить версию",exact:true}).click();
 assert((await published).ok());
 await page.reload({waitUntil:"networkidle"});
 const reopened=await get();
 assert.equal(reopened.latest_version,1);
 assert(reopened.description.includes("UAT-001"));
 assert.deepEqual(reopened.definition,current.definition);
 writeFileSync(dir+"/persistence.json",JSON.stringify({id:demo.id,before:before.join,expanded:taller.join,restored:after.join,version:reopened.latest_version,revision:reopened.revision,definitionIdentical:true,edges:demo.edges.length},null,2));
 }
 const results=[];
 for(const theme of ["light","dark"])for(const scale of [100,125,150]){
 await page.evaluate(state=>localStorage.setItem("dfm-ui-v2",JSON.stringify({state,version:0})),{theme,scale,explorer:false});
 await page.reload({waitUntil:"networkidle"});
 const start=await measure();
 assert.equal(start.theme,theme);assert.equal(start.scale,16*scale/100+"px");
 results.push(start);
 for(const direction of ["zoomin","zoomout","zoomout"]){
 await page.locator(".react-flow__controls-"+direction).click();
 await page.waitForTimeout(360);
 const next=await measure();
 if(direction==="zoomin")assert(next.zoom>start.zoom);
 results.push(next);
 }
 assert(results.at(-1).zoom<start.zoom);
 console.log(theme,scale,"PASS");
 }
 assert.deepEqual(errors,[]);
 writeFileSync(dir+"/live"+(original??"")+".json",JSON.stringify(results,null,2));
}finally{console.log(errors);await browser.close()}
