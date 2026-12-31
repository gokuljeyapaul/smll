// The sky: sun, haze and drifting clouds, painted per pixel, and the light it throws on everything.
import * as THREE from '../vendor/three.module.min.js';

export class Sky {
  constructor() {
    this.u = { uTop: { value: new THREE.Color() }, uLow: { value: new THREE.Color() }, uSun: { value: new THREE.Vector3(0, 1, 0) }, uGlow: { value: new THREE.Color() }, uCloud: { value: new THREE.Color() }, uShade: { value: new THREE.Color() }, uCover: { value: 0.5 }, uStars: { value: 0 }, uTime: { value: 0 }, uGround: { value: new THREE.Color() }, uDisc: { value: 1 } };
    this.mesh = new THREE.Mesh(new THREE.SphereGeometry(1, 32, 20), new THREE.ShaderMaterial({ uniforms: this.u, side: THREE.BackSide, depthWrite: false, depthTest: false, fog: false, vertexShader: 'varying vec3 vD; void main(){ vD=position; vec4 p=projectionMatrix*mat4(mat3(modelViewMatrix))*vec4(position,1.); gl_Position=p.xyww; }',
      fragmentShader: `varying vec3 vD; uniform vec3 uTop,uLow,uSun,uGlow,uCloud,uShade,uGround; uniform float uCover,uStars,uTime,uDisc;
        float h2(vec2 p){ p=fract(p*vec2(123.34,456.21)); p+=dot(p,p+45.32); return fract(p.x*p.y); }
        float n2(vec2 p){ vec2 i=floor(p),f=fract(p); f=f*f*(3.-2.*f); return mix(mix(h2(i),h2(i+vec2(1,0)),f.x),mix(h2(i+vec2(0,1)),h2(i+vec2(1,1)),f.x),f.y); }
        float fbm(vec2 p){ float a=.5,s=0.; for(int i=0;i<5;i++){ s+=a*n2(p); p=p*2.07+vec2(17.3,9.1); a*=.5; } return s; }
        void main(){ vec3 d=normalize(vD); float up=max(d.y,0.); vec3 c=mix(uLow,uTop,pow(up,.52)); float s=max(dot(d,uSun),0.);
          c+=uGlow*(pow(s,6.)*.22+pow(s,48.)*.45); c+=uGlow*uDisc*smoothstep(.99925,.99965,s)*14.;
          if(uStars>0.&&d.y>0.){ vec2 q=d.xz/(d.y+.35)*90.; float t=h2(floor(q)); c+=uStars*step(.9965,t)*smoothstep(.5,.0,length(fract(q)-.5))*vec3(.9,.95,1.); }
          if(d.y>.012){ vec2 q=d.xz/(d.y+.09)*1.05+uTime*vec2(.004,.002); float n=fbm(q),e=fbm(q+uSun.xz*.16); float k=smoothstep(1.-uCover,1.-uCover+.26,n); vec3 cl=mix(uCloud,uShade,clamp((n-.42)*1.7+(e-n)*2.4,0.,1.)); cl+=uGlow*pow(s,5.)*.35*(1.-k); c=mix(c,cl,k*smoothstep(.012,.16,d.y)); }
          c=mix(c,uGround,smoothstep(.0,-.05,d.y)); gl_FragColor=vec4(c,1.); }` }));
    this.mesh.frustumCulled = false; this.mesh.renderOrder = -10; this.mesh.layers.enableAll();
  }
  set(T) { const u = this.u; u.uTop.value.set(T.sky[0]); u.uLow.value.set(T.sky[1]); u.uSun.value.set(...T.dir).normalize(); u.uGlow.value.set(T.sun).multiplyScalar(T.night ? 0.25 : T.wet ? 0.3 : 1); u.uDisc.value = T.wet || T.mist ? 0 : T.night ? 0.12 : 1; u.uCover.value = T.cover ?? 0.5; u.uStars.value = T.night && !T.wet ? 1 : 0; u.uCloud.value.set(T.cloud?.[0] ?? '#ffffff'); u.uShade.value.set(T.cloud?.[1] ?? '#9aa9ba'); u.uGround.value.set(T.fog); }
  // Light from all of the sky at once.
  light(r) { const p = new THREE.PMREMGenerator(r), s = new THREE.Scene(), m = this.mesh.clone(); const g = this.u.uGround.value.clone(); this.u.uGround.value.multiplyScalar(0.42); const disc = this.u.uDisc.value; this.u.uDisc.value = 0; s.add(m); this.env?.dispose(); this.env = p.fromScene(s, 0, 0.1, 10); p.dispose(); this.u.uGround.value.copy(g); this.u.uDisc.value = disc; return this.env.texture; }
}
