// Effects: wet road with mirror reflections, raymarched fire and smoke, rain, breakage, and the
// final pass with motion blur and bloom.
import * as THREE from '../vendor/three.module.min.js';
import { Debris, DEBRIS } from './core.js';
import { shatter, triangles, centre, volume, rng } from './fracture.js';

const NOISE = /* glsl */`
float hash3(vec3 p){ p=fract(p*.3183099+.1); p*=17.; return fract(p.x*p.y*p.z*(p.x+p.y+p.z)); }
float noise3(vec3 x){ vec3 i=floor(x),f=fract(x); f=f*f*(3.-2.*f);
  return mix(mix(mix(hash3(i),hash3(i+vec3(1,0,0)),f.x),mix(hash3(i+vec3(0,1,0)),hash3(i+vec3(1,1,0)),f.x),f.y),mix(mix(hash3(i+vec3(0,0,1)),hash3(i+vec3(1,0,1)),f.x),mix(hash3(i+vec3(0,1,1)),hash3(i+vec3(1,1,1)),f.x),f.y),f.z); }
float fbm3(vec3 p){ return noise3(p)*.5+noise3(p*2.03)*.27+noise3(p*4.1)*.15; }`;

// Road material. Water collects in low spots, darkens the tarmac around it, ripples under rain and
// mirrors the street, all in one standard material so every lamp still lights it.
export class WetRoad {
  constructor() { this.u = { uTime: { value: 0 }, uWet: { value: 0 }, uRain: { value: 0 }, uReflect: { value: null }, uReflectOn: { value: 0 }, uReflectM: { value: new THREE.Matrix4() }, uPools: { value: Array.from({ length: 6 }, () => new THREE.Vector4(0, 0, 0, 0)) } };
    this.cam = new THREE.PerspectiveCamera(); this.plane = [new THREE.Plane(new THREE.Vector3(0, 1, 0), -0.03)]; }
  resize(w, h) { this.rt?.dispose(); this.rt = new THREE.WebGLRenderTarget(Math.max(64, w >> 1), Math.max(64, h >> 1), { type: THREE.HalfFloatType, generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter }); this.u.uReflect.value = this.rt.texture; }
  material(o) {
    const m = new THREE.MeshStandardMaterial(o); m.customProgramCacheKey = () => 'wetroad';
    m.onBeforeCompile = s => {
      Object.assign(s.uniforms, this.u);
      s.vertexShader = s.vertexShader.replace('#include <common>', '#include <common>\nvarying vec3 vRoad;').replace('#include <begin_vertex>', '#include <begin_vertex>\nvRoad=(modelMatrix*vec4(position,1.)).xyz;');
      s.fragmentShader = s.fragmentShader.replace('#include <common>', `#include <common>
        varying vec3 vRoad; uniform float uTime,uWet,uRain,uReflectOn; uniform sampler2D uReflect; uniform mat4 uReflectM; uniform vec4 uPools[6]; float gPool; vec2 gTilt; ${NOISE}
        vec2 rings(vec2 p){ vec2 t=vec2(0.); for(int k=0;k<2;k++){ vec2 q=p*(1.7+float(k)*1.1)+float(k)*7.3, c=floor(q), f=fract(q)-.5; float h=hash3(vec3(c,float(k))), a=fract(uTime*(.7+h*.5)+h*9.), d=length(f-(h-.5)*.5); t+=normalize(f+1e-4)*sin((d-a*.5)*46.)*smoothstep(.09,0.,abs(d-a*.5))*(1.-a); } return t; }`)
        .replace('#include <map_fragment>', `#include <map_fragment>
        float low=fbm3(vec3(vRoad.xz*.33,3.)); gPool=smoothstep(.47,.56,low); for(int i=0;i<6;i++){ vec4 b=uPools[i]; if(b.z>0.){ vec2 q=(vRoad.xz-b.xy)/b.zw; gPool=max(gPool,smoothstep(1.12,.86,length(q)+.12*noise3(vec3(vRoad.xz*1.7,1.)))); } }
        gPool*=uWet; float damp=uWet*(.55+.45*smoothstep(.3,.5,low)); diffuseColor.rgb*=1.-damp*.5; diffuseColor.rgb=mix(diffuseColor.rgb,diffuseColor.rgb*.55,gPool);
        gTilt=(rings(vRoad.xz)*.055*uRain+(vec2(noise3(vec3(vRoad.xz*2.4,uTime*.6)),noise3(vec3(vRoad.zx*2.4,uTime*.6+4.)))-.46)*.03)*gPool+(vec2(noise3(vec3(vRoad.xz*21.,1.)),noise3(vec3(vRoad.xz*21.,8.)))-.46)*.12*uWet*(1.-gPool);`)
        .replace('#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\nroughnessFactor=mix(mix(roughnessFactor,.34,damp),.05,gPool);')
        .replace('#include <normal_fragment_maps>', '#include <normal_fragment_maps>\nnormal=normalize(normal+(viewMatrix*vec4(gTilt.x,0.,gTilt.y,0.)).xyz);')
        .replace('#include <opaque_fragment>', `if(uReflectOn>.5&&uWet>0.){ vec4 rp=uReflectM*vec4(vRoad,1.); vec2 ruv=rp.xy/rp.w+gTilt*vec2(.9,1.6); vec3 V=normalize(cameraPosition-vRoad); float fr=.04+.96*pow(1.-max(V.y,0.),4.);
          vec3 rc=textureLod(uReflect,clamp(ruv,.002,.998),mix(3.6*(1.-gPool),.3,gPool)).rgb; outgoingLight=mix(outgoingLight,rc,clamp(fr*mix(.34*uWet,1.05,gPool)+gPool*.12,0.,.92)); }
        #include <opaque_fragment>`);
    };
    return m;
  }
  setPools(zones) { this.u.uPools.value.forEach((v, i) => { const z = zones[i]; z ? v.set(z.x, z.z, z.w / 2, z.l / 2) : v.set(0, 0, 0, 0); }); }
  // Draw the street from below the road, as the puddles see it.
  reflect(r, scene, cam) {
    const v = this.cam, e = cam.matrixWorld.elements, eye = new THREE.Vector3(e[12], -e[13], e[14]), look = new THREE.Vector3(-e[8], e[9], -e[10]), up = new THREE.Vector3(e[4], -e[5], e[6]);
    v.position.copy(eye); v.up.copy(up); v.lookAt(eye.clone().add(look)); v.projectionMatrix.copy(cam.projectionMatrix); v.projectionMatrixInverse.copy(cam.projectionMatrixInverse); v.layers.mask = cam.layers.mask; v.updateMatrixWorld();
    this.u.uReflectM.value.set(0.5, 0, 0, 0.5, 0, 0.5, 0, 0.5, 0, 0, 0.5, 0.5, 0, 0, 0, 1).multiply(v.projectionMatrix).multiply(v.matrixWorldInverse);
    this.u.uReflectOn.value = 0; this.u.uReflect.value = this.blank ??= new THREE.DataTexture(new Uint8Array(4), 1, 1); r.clippingPlanes = this.plane; r.setRenderTarget(this.rt); r.clear(); r.render(scene, v); r.clippingPlanes = []; this.u.uReflect.value = this.rt.texture; this.u.uReflectOn.value = 1;
  }
}

// Fire you can see into: a box of moving noise, marched through pixel by pixel, that glows where it
// is hot and turns to smoke as it cools.
export class Fire {
  constructor(size = 1) {
    this.u = { uTime: { value: 0 }, uPower: { value: 0 }, uSeed: { value: Math.random() * 40 }, uSteps: { value: 34 }, uLight: { value: 1 } };
    const m = new THREE.ShaderMaterial({ uniforms: this.u, transparent: true, depthWrite: false, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor,
      vertexShader: 'varying vec3 vP; varying vec3 vEye; void main(){ vP=position; vEye=(inverse(modelMatrix)*vec4(cameraPosition,1.)).xyz; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }',
      fragmentShader: `varying vec3 vP; varying vec3 vEye; uniform float uTime,uPower,uSeed,uSteps,uLight; ${NOISE}
        void main(){ vec3 d=normalize(vP-vEye), inv=1./d, t0=(vec3(-.5,0.,-.5)-vP)*inv, t1=(vec3(.5,1.,.5)-vP)*inv, tm=max(t0,t1); float end=min(tm.x,min(tm.y,tm.z)), n=uSteps, dt=end/n; vec3 p=vP+d*dt*hash3(vec3(gl_FragCoord.xy,fract(uTime)*60.));
          vec3 col=vec3(0.); float a=0.;
          for(int i=0;i<40;i++){ if(float(i)>=n||a>.96) break; float y=p.y; vec2 sway=vec2(noise3(vec3(y*3.,uTime*1.1,uSeed)),noise3(vec3(y*3.,uTime*1.1,uSeed+9.)))-.46; vec2 q=p.xz-sway*y*.5; float r=length(q);
            float f=fbm3(vec3(q*6.5,y*4.6-uTime*2.7)+uSeed), shape=(1.-smoothstep(.03,.36-.26*y,r))*smoothstep(0.,.05,y); float heat=shape*(f*2.5-.42-y*1.35)*uPower;
            float smoke=smoothstep(.3,.75,y)*(1.-smoothstep(.85,1.,y))*(1.-smoothstep(.1,.42,r))*smoothstep(.38,.62,fbm3(vec3(q*4.,y*2.6-uTime*1.1)+uSeed))*uPower;
            if(heat>0.){ float h=min(heat,1.4), k=h*dt*15.; col+=(1.-a)*k*mix(vec3(1.7,.16,.02),vec3(4.2,2.3,.75),smoothstep(.15,.95,h)); a+=(1.-a)*min(k*.95,1.); }
            float s=smoke*dt*3.4; col+=(1.-a)*s*vec3(.075,.068,.062)*uLight; a+=(1.-a)*s; p+=d*dt; }
          gl_FragColor=vec4(col,a); }` });
    this.mesh = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1).translate(0, 0.5, 0), m); this.mesh.scale.set(1.5 * size, 2.6 * size, 1.5 * size); this.mesh.renderOrder = 5; this.size = size;
  }
  update(t) { this.u.uTime.value = t; this.mesh.visible = this.u.uPower.value > 0.01; }
  get flicker() { const t = this.u.uTime.value * 11 + this.u.uSeed.value; return this.u.uPower.value * (0.82 + 0.1 * Math.sin(t) + 0.08 * Math.sin(t * 2.7) + 0.06 * Math.sin(t * 6.1)); }
}

export function rain(count) {
  const r = rng(5), pos = [], tip = []; for (let i = 0; i < count; i++) { const p = [r(), r(), r()]; pos.push(...p, ...p); tip.push(0, 1); }
  const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('tip', new THREE.Float32BufferAttribute(tip, 1));
  const m = new THREE.ShaderMaterial({ transparent: true, depthWrite: false, uniforms: { uTime: { value: 0 }, uAt: { value: new THREE.Vector3() } },
    vertexShader: 'attribute float tip; uniform float uTime; uniform vec3 uAt; varying float vA; void main(){ vec3 s=vec3(26.,11.,26.); vec3 p=position*s; p.y-=uTime*(9.+position.x*4.); p.x+=uTime*.8; p=mod(p-uAt,s)-s*.5+uAt; p.y+=3.5-uAt.y+uAt.y*.0; p+=vec3(-.02,.34,0.)*tip; vA=(1.-tip)*.35+.1; float d=distance(p,cameraPosition); vA*=smoothstep(1.2,3.,d); gl_Position=projectionMatrix*viewMatrix*vec4(p,1.); }',
    fragmentShader: 'varying float vA; void main(){ gl_FragColor=vec4(vec3(.72,.78,.84),vA); }' });
  const l = new THREE.LineSegments(g, m); l.frustumCulled = false; return l;
}

// Loose pieces: Voronoi chunks cut from what was hit, moved by the Blood debris solver.
const MAX = 150;
export class Breakage {
  constructor(core) { this.core = core; this.sim = new Debris(core, MAX); this.items = []; this.next = 0; this.group = new THREE.Group(); this.holes = []; }
  clear() { this.sim.clear(); for (const m of this.items) if (m) { this.group.remove(m); m.geometry.dispose(); } this.items = []; this.next = 0; for (const undo of this.holes) undo(); this.holes = []; }
  add(faces, matrix, m, v, spin, bounce) {
    const c = centre(faces), t = triangles(faces, c), g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(t.pos, 3)); g.setAttribute('normal', new THREE.Float32BufferAttribute(t.nor, 3)); g.setAttribute('uv', new THREE.Float32BufferAttribute(new Float32Array(t.pos.length / 3 * 2), 2));
    // Chunks carry the wall's rotation in their vertices, so the solver starts from zero.
    const turn = new THREE.Matrix4().extractRotation(matrix); g.applyMatrix4(turn);
    const i = this.next; this.next = (this.next + 1) % MAX; if (this.items[i]) { this.group.remove(this.items[i]); this.items[i].geometry.dispose(); }
    const mesh = new THREE.Mesh(g, m), p = new THREE.Vector3(...c).applyMatrix4(matrix), r = Math.max(0.012, Math.cbrt(volume(faces)) * 0.42); mesh.castShadow = true; this.group.add(mesh); this.items[i] = mesh;
    this.sim.set(i, { p: [p.x, Math.max(p.y, r), p.z], v, w: spin, r, bounce });
  }
  // `away` is the unit direction the blow travels; `speed` the car's.
  burst({ at, y, half, turn, count, material, seed, away, speed, focus, bounce = 0.25, spread = 1 }) {
    const M = new THREE.Matrix4().makeRotationY(turn).setPosition(at[0], y, at[1]), r = rng(seed + 3);
    for (const c of shatter(half, count, seed, focus)) { const k = 0.35 + r() * 0.8, side = (r() - 0.5) * 2 * spread; this.add(c, M, material, [away[0] * speed * k * 0.6 - away[1] * side * speed * 0.35, 0.6 + r() * speed * 0.42, away[1] * speed * k * 0.6 + away[0] * side * speed * 0.35], [(r() - 0.5) * speed * 3, (r() - 0.5) * speed * 3, (r() - 0.5) * speed * 3], bounce); }
  }
  step(dt) { if (!this.items.length) return; this.sim.step(dt); const a = this.sim.a; this.items.forEach((m, i) => { const o = i * DEBRIS; m.position.set(a[o], a[o + 1], a[o + 2]); m.quaternion.set(a[o + 3], a[o + 4], a[o + 5], a[o + 6]); }); }
}

// Last pass. Rebuilds where every pixel was one frame ago from depth and the previous camera, and
// smears along that path; then bloom, vignette and film response.
export class Finish {
  constructor() {
    this.scene = new THREE.Scene(); this.cam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1); this.before = new THREE.Matrix4(); this.ready = false;
    this.u = { tScene: { value: null }, tDepth: { value: null }, uInv: { value: new THREE.Matrix4() }, uPrev: { value: new THREE.Matrix4() }, uBlur: { value: 0 }, uBloom: { value: 0.1 }, uVignette: { value: 0.3 }, uSize: { value: new THREE.Vector2() } };
    this.scene.add(new THREE.Mesh(new THREE.PlaneGeometry(2, 2), this.mat = new THREE.ShaderMaterial({ defines: {}, uniforms: this.u, depthTest: false, depthWrite: false, vertexShader: 'varying vec2 vUv; void main(){ vUv=uv; gl_Position=vec4(position.xy,0.,1.); }',
      fragmentShader: `varying vec2 vUv; uniform sampler2D tScene,tDepth; uniform mat4 uInv,uPrev; uniform float uBlur,uBloom,uVignette; uniform vec2 uSize;
        vec3 glowAt(float l){ vec2 e=exp2(l)*.6/uSize; vec3 c=textureLod(tScene,vUv+e*vec2(1,.4),l).rgb+textureLod(tScene,vUv+e*vec2(-.4,1),l).rgb+textureLod(tScene,vUv+e*vec2(-1,-.4),l).rgb+textureLod(tScene,vUv+e*vec2(.4,-1),l).rgb; c*=.25; float m=max(c.r,max(c.g,c.b)); return c*max(m-.95,0.)/max(m,1e-4); }
        #ifdef LITE
        void main(){ vec3 c=textureLod(tScene,vUv,0.).rgb; vec2 k=vUv-.5; c*=1.-uVignette*dot(k,k)*1.5; gl_FragColor=vec4(c,1.);
        #else
        void main(){ float z=texture2D(tDepth,vUv).x; vec4 w=uInv*vec4(vec3(vUv,z)*2.-1.,1.); w/=w.w; vec4 q=uPrev*w; vec2 v=(vUv-(q.xy/q.w*.5+.5))*uBlur; float l=length(v); v*=min(1.,.045/max(l,1e-5)); if(q.w<=0.) v=vec2(0.);
          float j=fract(52.9829189*fract(dot(gl_FragCoord.xy,vec2(.06711056,.00583715))))-.5; vec3 c=vec3(0.);
          if(l*uSize.y<.8) c=textureLod(tScene,vUv,0.).rgb; else { for(int i=0;i<9;i++) c+=textureLod(tScene,vUv+v*((float(i)+j)/8.-.5),0.).rgb; c/=9.; }
          c+=(glowAt(3.)+glowAt(4.5)+glowAt(6.))*uBloom; vec2 k=vUv-.5; c*=1.-uVignette*dot(k,k)*1.5; gl_FragColor=vec4(c,1.);
        #endif
          #include <tonemapping_fragment>
          #include <colorspace_fragment>
        }` })));
  }
  // The weakest machines get the picture without glow or blur.
  resize(w, h, samples, lite = false) {
    if (lite !== ('LITE' in this.mat.defines)) { if (lite) this.mat.defines.LITE = 1; else delete this.mat.defines.LITE; this.mat.needsUpdate = true; }
    this.rt?.depthTexture?.dispose(); this.rt?.dispose();
    this.rt = new THREE.WebGLRenderTarget(w, h, { type: THREE.HalfFloatType, samples, generateMipmaps: !lite, minFilter: lite ? THREE.LinearFilter : THREE.LinearMipmapLinearFilter, depthTexture: new THREE.DepthTexture(w, h) }); this.u.tScene.value = this.rt.texture; this.u.tDepth.value = this.rt.depthTexture; this.u.uSize.value.set(w, h); this.ready = false;
  }
  // `amount` is the shutter: how much of the last frame's movement is smeared.
  draw(r, cam, amount) {
    const now = new THREE.Matrix4().multiplyMatrices(cam.projectionMatrix, cam.matrixWorldInverse); this.u.uInv.value.copy(now).invert(); this.u.uPrev.value.copy(this.ready ? this.before : now); this.before.copy(now); this.ready = true; this.u.uBlur.value = amount; r.render(this.scene, this.cam);
  }
}
