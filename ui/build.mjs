import { build } from 'esbuild';
import { readFile, writeFile, unlink } from 'node:fs/promises';
import { execFileSync } from 'node:child_process';
import postcss from 'postcss';
await build({entryPoints:['station-3d.ts'],bundle:true,minify:true,format:'iife',target:'es2022',outfile:'../dist/station-3d.js',loader:{'.glb':'base64','.webp':'dataurl'},legalComments:'eof'});
await writeFile('../dist/vendor/three-LICENSE.txt',await readFile('node_modules/three/LICENSE','utf8'));
await writeFile('../dist/vendor/meshoptimizer-LICENSE.txt',await readFile('node_modules/meshoptimizer/LICENSE.md','utf8'));
await build({entryPoints:['atlas-liquid.tsx'],bundle:true,minify:true,format:'iife',target:'es2022',jsx:'automatic',outfile:'../dist/liquid.js',define:{'process.env.NODE_ENV':'"production"'},legalComments:'eof'});
execFileSync(process.execPath,['node_modules/@tailwindcss/cli/dist/index.mjs','-i','utility.css','-o','.utilities.css','--minify'],{stdio:'inherit'});
const utilities=await readFile('.utilities.css','utf8');
const sheet=postcss.parse(utilities), outside=postcss.root();
sheet.walkRules(rule=>{if(rule.selector.includes(':root')||rule.selector.includes(':host')){const copy=rule.clone({selector:'html[data-design-system="liquid"]'});outside.append(copy);rule.remove();}});
sheet.walkAtRules('property',rule=>{outside.append(rule.clone());rule.remove();});
await writeFile('../dist/liquid.css',`/* Liquid Glass UI utilities, isolated to the optional theme. */\n${outside}\n@scope (html[data-design-system="liquid"]) {\n${sheet}\n}\n`+await readFile('theme.css','utf8'));
await unlink('.utilities.css');
const licenses=[];
for(const name of ['react','react-dom','scheduler','@ui-sdk/core','@ui-sdk/react','tailwindcss']){
  const meta=JSON.parse(await readFile(`node_modules/${name}/package.json`,'utf8'));
  licenses.push(`${name} ${meta.version}\n${await readFile(`node_modules/${name}/LICENSE`,'utf8')}`);
}
await writeFile('../dist/vendor/liquid-glass-NOTICES.txt',licenses.join('\n\n---\n\n'));
