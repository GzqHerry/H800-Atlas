import { Mesh, MeshStandardMaterial, Object3D, WebGLRenderer } from 'three';

// Keep the author's panel layout and markings. Adjust the physical response of
// the different surfaces instead of tinting the complete rendered photograph.
export function finishStation(model: Object3D, renderer: WebGLRenderer) {
  const finished = new Set<MeshStandardMaterial>();
  model.traverse(object => {
    if (!(object as Mesh).isMesh) return;
    const mesh = object as Mesh;
    mesh.castShadow = true; mesh.receiveShadow = true;
    for (const material of Array.isArray(mesh.material) ? mesh.material : [mesh.material]) {
      const m = material as MeshStandardMaterial;
      if (!m.isMeshStandardMaterial || finished.has(m)) continue;
      finished.add(m);
      const metal = m.name === 'Metal' || m.name === 'RollingShuttle';
      const glass = m.name.startsWith('Glass');
      const lamp = m.name === 'Light';
      m.color.set(metal ? 0xa9afb4 : glass ? 0x68737f : 0xe0e0db);
      m.metalness = metal ? .72 : glass ? .12 : .035;
      m.roughness = metal ? .48 : glass ? .22 : .86;
      m.emissiveIntensity = lamp ? .28 : 0;
      if (m.map) m.map.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
      if (glass || lamp) continue;
      // Very low-amplitude, band-limited surface variation, fixed to geometry.
      // It changes paint reflectance/roughness, not the silhouette. Attenuating
      // unresolved grain avoids sparkling on a small animated cover.
      m.onBeforeCompile = shader => {
        shader.vertexShader = shader.vertexShader.replace('#include <common>',
          '#include <common>\nvarying vec3 vStationSurface;');
        shader.vertexShader = shader.vertexShader.replace('#include <begin_vertex>',
          '#include <begin_vertex>\nvStationSurface = position;');
        shader.fragmentShader = shader.fragmentShader.replace('#include <common>', `
          #include <common>
          varying vec3 vStationSurface;
          float stationHash(vec3 p) {
            p = fract(p * .1031); p += dot(p, p.yzx + 33.33);
            return fract((p.x + p.y) * p.z);
          }
          float stationNoise(vec3 p) {
            vec3 i = floor(p), f = fract(p); f = f*f*(3.0-2.0*f);
            return mix(mix(mix(stationHash(i),stationHash(i+vec3(1,0,0)),f.x),
              mix(stationHash(i+vec3(0,1,0)),stationHash(i+vec3(1,1,0)),f.x),f.y),
              mix(mix(stationHash(i+vec3(0,0,1)),stationHash(i+vec3(1,0,1)),f.x),
              mix(stationHash(i+vec3(0,1,1)),stationHash(i+vec3(1,1,1)),f.x),f.y),f.z);
          }
        `);
        shader.fragmentShader = shader.fragmentShader.replace('#include <map_fragment>', `
          #include <map_fragment>
          float stationWear = stationNoise(vStationSurface * 32.0);
          float stationFootprint = length(fwidth(vStationSurface * 180.0));
          float stationGrain = (stationNoise(vStationSurface * 180.0) - .5)
            * (1.0-smoothstep(.25,1.0,stationFootprint));
          diffuseColor.rgb *= .92 + .08 * stationWear + .018 * stationGrain;
        `);
        shader.fragmentShader = shader.fragmentShader.replace('#include <roughnessmap_fragment>', `
          #include <roughnessmap_fragment>
          roughnessFactor = clamp(roughnessFactor + .07 * (stationWear-.5)
            + .035 * stationGrain, ${metal ? '.3, .68' : '.66, .95'});
        `);
        shader.fragmentShader = shader.fragmentShader.replace('#include <normal_fragment_maps>', `
          #include <normal_fragment_maps>
          // Tiny ceramic surface relief; filtered with the same pixel footprint
          // as the roughness variation, so distant panels cannot shimmer.
          float stationHeight = ${metal ? '.00008' : '.00024'} * stationGrain;
          vec3 stationDx = dFdx(-vViewPosition), stationDy = dFdy(-vViewPosition);
          vec3 stationR1 = cross(stationDy, normal), stationR2 = cross(normal, stationDx);
          float stationDet = dot(stationDx, stationR1) * faceDirection;
          vec3 stationGradient = sign(stationDet) * (dFdx(stationHeight) * stationR1
            + dFdy(stationHeight) * stationR2);
          if (abs(stationDet) > 1e-10) normal = normalize(abs(stationDet) * normal - stationGradient);
        `);
      };
      m.customProgramCacheKey = () => `atlas-station-finish-1-${metal ? 'metal' : 'ceramic'}`;
      m.needsUpdate = true;
    }
  });
}
