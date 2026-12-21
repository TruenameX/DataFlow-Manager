import {createHash} from 'node:crypto';
import {resolve,dirname} from 'node:path';
import {mkdirSync,writeFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
import {createRequire} from 'node:module';
import assert from 'node:assert/strict';
const require=createRequire(resolve('package.json'));
const {build}=await import(pathToFileURL(require.resolve('vite')));
async function compile(){
 const out=await build({envFile:false,publicDir:false,build:{write:false},logLevel:'error'});
 const files={},hashes={};
 for(const asset of [out].flat().flatMap(b=>b.output)){
  const key=asset.fileName;
  assert(/^(index\.html|assets\/[a-zA-Z0-9_-]+\.(js|css))$/.test(key));
  files[key]=asset.type==='chunk'?asset.code:asset.source;
  hashes[key]=createHash('sha256').update(files[key]).digest('hex');
 }
 assert(hashes['index.html'] && Object.keys(files).some(k=>k.includes('Designer-')));
 return {files,hashes};
}
const {files,hashes}=await compile();
assert.deepEqual((await compile()).hashes,hashes);
for(const [key,data] of Object.entries(files)){
 const p=resolve(import.meta.dirname,'build',key);
 mkdirSync(dirname(p),{recursive:true});
 writeFileSync(p,data,{flag:'wx'});
}
writeFileSync(resolve(import.meta.dirname,'assets.json'),JSON.stringify(hashes,null,2)+'\n',{flag:'wx'});
console.log('Two identical builds',Object.keys(files).length);
