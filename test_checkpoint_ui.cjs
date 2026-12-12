// Consumer regressions for mounted storage, replicas and native checkpoint rows.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const page=fs.readFileSync('dist/index.html','utf8');
const slice=(a,b)=>page.slice(page.indexOf('function '+a),page.indexOf('function '+b));
const ctx={ckSources:{identities:{}},ckStore:'all',overview:{checkpointUploadEnabled:true},transferRows:[],storeLabel:x=>({'NAS':'NAS · datasets','NAS-Orion':'NAS · Orion'})[x]||x,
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
named.uploadCapabilities={NAS:{allowed:true},Grus:{allowed:true,payload:'archive'},Tianji:{allowed:true,payload:'archive'},AGX:{allowed:true,payload:'archive'}};
const html=ctx.checkpointLocations(named);
assert.match(html,/上传到 NAS/);assert.match(html,/上传到 AGX/);assert.match(html,/原始训练格式/);
assert.doesNotMatch(html.match(/<button[^>]*data-destination="NAS"[^>]*>/)[0],/data-readonly/);
assert.doesNotMatch(html.match(/<button[^>]*data-destination="Grus"[^>]*>/)[0],/data-readonly/);
assert.equal(ctx.sourceGroups([local,named])[0].count,2);
const orion={...named,copies:[{store:'NAS-Orion',source:named.path,destination:'/mnt/orion/data/public/alice/checkpoints/old/policy.pt',bytes:100,verified:false,previouslyVerified:true}],otherLocal:[]};
const oldGroup=ctx.sourceGroups([orion])[0];
assert.equal(oldGroup.nas,0);assert.equal(oldGroup.orion,1);assert.equal(oldGroup.count,1);
assert.equal(ctx.checkpointStorageLocations(orion).find(x=>x.store==='NAS-Orion').bytes,100);
const oldMarkup=ctx.checkpointLocations(orion);
assert.match(oldMarkup,/NAS · datasets/);assert.match(oldMarkup,/NAS · Orion/);
assert.doesNotMatch(oldMarkup.match(/<button[^>]*data-destination="NAS"[^>]*>/)[0],/data-stored(?:\s|>)/);
console.log('Checkpoint UI regressions passed: NAS attribution, physical-copy deduplication, logical counts and unsupported-transfer controls.');
