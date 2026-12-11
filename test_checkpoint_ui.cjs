// Consumer regressions for mounted storage, replicas and native checkpoint rows.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const page=fs.readFileSync('dist/index.html','utf8');
const slice=(a,b)=>page.slice(page.indexOf('function '+a),page.indexOf('function '+b));
const ctx={ckSources:{identities:{}},ckStore:'all',overview:{checkpointUploadEnabled:true},transferRows:[],
 esc:x=>String(x??''),attr:x=>String(x??''),fmt:x=>String(x),button:(kind,path,label,cls,attrs)=>`<button data-${kind}="${path}" ${attrs||""}>${label}</button>`,checkpointProgress:()=>''};
vm.createContext(ctx);
vm.runInContext(slice('checkpointCopyIcon','sourceGroups')+slice('sourceGroups','groupDetailView'),ctx);
const mounted={path:'/nfs/datasets/alice/run/checkpoint-10',group:'/run',name:'checkpoint-10',present:true,localStore:'NAS',bytes:null,updated:1,transferable:false,copies:[],otherLocal:[]};
let groups=ctx.sourceGroups([mounted]);
assert.equal(groups[0].nas,1);assert.equal(groups[0].h800,0);assert.equal(groups[0].count,1);
assert.match(ctx.checkpointLocations(mounted),/NAS/);
assert.match(ctx.checkpointLocations(mounted),/data-readonly/);
const local={...mounted,path:'/workspace/alice/run/checkpoint-10',localStore:'H800',bytes:100,
 otherLocal:[{store:'NAS',path:mounted.path,bytes:null}],copies:[{destination:mounted.path,bytes:100}]};
groups=ctx.sourceGroups([local]);
assert.equal(groups[0].h800,1);assert.equal(groups[0].nas,1);assert.equal(groups[0].count,1);
const locations=ctx.checkpointStorageLocations(local);
assert.equal(locations.length,2);
assert.equal(locations.find(x=>x.store==='NAS').bytes,100);
const named={...local,path:'/workspace/alice/run/policy_best.pt',name:'policy_best.pt',kind:'file',format:'single-file',copies:[],otherLocal:[]};
named.uploadCapabilities={NAS:{allowed:true},Grus:{allowed:false,reason:'请先由训练框架导出'},Tianji:{allowed:false,reason:'请先由训练框架导出'},AGX:{allowed:false,reason:'请先由训练框架导出'}};
const html=ctx.checkpointLocations(named);
assert.match(html,/上传到 NAS/);assert.match(html,/上传到 AGX/);assert.match(html,/需先导出推理格式/);
assert.doesNotMatch(html.match(/<button[^>]*data-destination="NAS"[^>]*>/)[0],/data-readonly/);
assert.match(html.match(/<button[^>]*data-destination="Grus"[^>]*>/)[0],/data-readonly/);
assert.equal(ctx.sourceGroups([local,named])[0].count,2);
console.log('Checkpoint UI regressions passed: NAS attribution, physical-copy deduplication, logical counts and unsupported-transfer controls.');
