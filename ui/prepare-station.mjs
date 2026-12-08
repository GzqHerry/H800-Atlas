// Usage (from ui): node prepare-station.mjs /path/to/original.glb
import {NodeIO} from '@gltf-transform/core';
import {ALL_EXTENSIONS} from '@gltf-transform/extensions';
import {dedup,flatten,join,prune,meshopt} from '@gltf-transform/functions';
import {MeshoptEncoder,MeshoptDecoder} from 'meshoptimizer';
import {mkdir} from 'node:fs/promises';
if (!process.argv[2]) throw new Error('Supply the source GLB path; see docs/endurance-3d.md');
await MeshoptEncoder.ready;
const io=new NodeIO().registerExtensions(ALL_EXTENSIONS).registerDependencies({'meshopt.encoder':MeshoptEncoder,'meshopt.decoder':MeshoptDecoder});
const doc=await io.read(process.argv[2]);
await doc.transform(dedup(),flatten(),join(),prune(),meshopt({encoder:MeshoptEncoder,level:'high'}));
await mkdir('assets',{recursive:true});await io.write('assets/endurance.glb',doc);
console.log('Prepared Endurance geometry');
