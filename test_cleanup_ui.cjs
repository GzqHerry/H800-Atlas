// Confirmation must submit exactly the previewed source identities, never a fresh hidden selection.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const page=fs.readFileSync('dist/index.html','utf8');
for(const m of page.matchAll(/<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/g))new vm.Script(m[1]);
const elements=new Map();
const $=id=>{
 if(!elements.has(id))elements.set(id,{open:false,disabled:false,textContent:'',innerHTML:'',handlers:{},
  showModal(){this.open=true},close(){this.open=false;this.handlers.close?.()},addEventListener(k,fn){this.handlers[k]=fn}});
 return elements.get(id);
};
const item={path:'/workspace/alice/run/policy.pt',destination:'/nfs/datasets/backup/policy.pt',identity:'a'.repeat(64),bytes:100};
let preview={items:[item],skipped:[],user:'alice'},submitted=[];
const ctx={$,api:async()=>preview,esc:String,fmt:String,storeLabel:String,transferRows:[],transferRevision:0,
 atlasFetch:async(url,args)=>{submitted.push({url,args});return {ok:true,status:202,json:async()=>({jobs:[{id:'job',source:item.path,action:'remove',state:'等待复核'}],skipped:[]})}},
 refreshTransferViews:()=>{},loginPage:()=>{throw Error('Unexpected login')}};
vm.createContext(ctx);
vm.runInContext(page.slice(page.indexOf('let bulkCleanupItems='),page.indexOf('function previewGrus(')),ctx);
(async()=>{
 await ctx.previewBulkCleanup();assert.equal(submitted.length,0);assert.equal($('ckBulkConfirm').disabled,false);
 assert.match($('ckBulkList').innerHTML,/policy.pt/);
 // A new catalog entry arriving after preview must not be included in the destructive request.
 preview={...preview,items:[item,{...item,path:'/new/unreviewed'}]};
 await $('ckBulkConfirm').onclick();
 assert.equal(submitted.length,1);assert.equal(submitted[0].args.headers['X-Atlas-Action'],'cleanup-submit');
 assert.deepEqual(JSON.parse(submitted[0].args.body),{items:[{path:item.path,identity:item.identity}]});
 await $('ckBulkConfirm').onclick();assert.equal(submitted.length,1);
 assert.equal(ctx.transferRows[0].id,'job');
 preview={items:[],skipped:[],note:'No verified backup records',user:'alice'};
 await ctx.previewBulkCleanup();assert.equal($('ckBulkConfirm').disabled,true);
 assert.equal($('ckBulkStatus').textContent,'No verified backup records');
 await $('ckBulkConfirm').onclick();assert.equal(submitted.length,1);
 let resolvePreview;ctx.api=()=>new Promise(resolve=>{resolvePreview=resolve});
 const pending=ctx.previewBulkCleanup();$('ckBulkDialog').close();
 resolvePreview({...preview,items:[item]});await pending;
 assert.equal($('ckBulkConfirm').disabled,true);
 ctx.api=async()=>({items:[item],skipped:[],user:'alice',mode:'upload'});
 await ctx.previewNasBatch('upload');assert.equal(submitted.length,1);
 assert.equal($('nasBatchConfirm').disabled,false);
 await $('nasBatchConfirm').onclick();
 assert.equal(submitted.length,2);
 assert.deepEqual(JSON.parse(submitted[1].args.body),{mode:'upload',destination:'NAS',items:[{path:item.path,identity:item.identity}]});
 await ctx.previewNasBatch('verify');await $('nasBatchConfirm').onclick();
 assert.equal(JSON.parse(submitted[2].args.body).mode,'verify');
 $('nasBatchTarget').value='NAS-Orion';await $('nasBatchTarget').onchange();await $('nasBatchConfirm').onclick();
 assert.equal(JSON.parse(submitted[3].args.body).destination,'NAS-Orion');
 console.log('Bulk cleanup UI passed: preview-only opening, explicit confirmation, exact reviewed selection, duplicate guard and empty/cancelled previews.');
})().catch(e=>{console.error(e);process.exitCode=1});
