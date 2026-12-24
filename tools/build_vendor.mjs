// Rebuilds vendor/ from the mini-games folder next door (only reads it):
//   three.js            the parts of three.js this game uses, in one small file
//   critters.bin        the passengers, packed together: [u32 header length][JSON {name: [start, length]}][GLBs]
//                       (Chibi Critters 3D may be shipped inside a game, but not as separate model files)
//   fredoka.woff2       the Mini Games font
// Run: node tools/build_vendor.mjs   then raise ASSET_VERSION in abc-balloon-pop.html.
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
const here = path.resolve(import.meta.dirname, '..');
const mini = path.resolve(here, '../mini-games'), mods = mini + '/node_modules';
const { build } = await import(pathToFileURL(mods + '/rolldown/dist/index.mjs'));
fs.mkdirSync(here + '/vendor', { recursive: true });

const entry = 'virtual-entry';
await build({
  input: entry,
  plugins: [{
    name: 'entry',
    resolveId: id => (id === entry ? id : null),
    load: id => (id === entry ? `
      export { WebGLRenderer, Scene, PerspectiveCamera, Group, Mesh, InstancedMesh, Color, Fog, Vector3, Matrix4, Quaternion, Euler,
        BufferGeometry, BufferAttribute, Float32BufferAttribute, BoxGeometry, SphereGeometry, IcosahedronGeometry, CylinderGeometry,
        ConeGeometry, CircleGeometry, PlaneGeometry, TorusGeometry, TubeGeometry, ExtrudeGeometry, Shape, CatmullRomCurve3,
        MeshStandardMaterial, MeshBasicMaterial, HemisphereLight, DirectionalLight, CanvasTexture, SRGBColorSpace, RepeatWrapping,
        DoubleSide, PCFShadowMap, AnimationMixer, LoopOnce, DynamicDrawUsage } from '${mods}/three/build/three.module.js';
      export { GLTFLoader } from '${mods}/three/examples/jsm/loaders/GLTFLoader.js';` : null),
  }],
  output: { file: here + '/vendor/three.js', format: 'esm', minify: true },
});

const names = ['Fox', 'Panda', 'Bunny', 'Frog', 'Penguin', 'Bear'];
const glbs = names.map(n => fs.readFileSync(`${mini}/ChibiCritters3D_v1.0/Models/GLB/Pop${n}.glb`));
let at = 0;
const index = {};
names.forEach((n, i) => { index[n.toLowerCase()] = [at, glbs[i].length]; at += glbs[i].length; });
const head = Buffer.from(JSON.stringify(index)), len = Buffer.alloc(4);
len.writeUInt32LE(head.length);
fs.writeFileSync(here + '/vendor/critters.bin', Buffer.concat([len, head, ...glbs]));
fs.copyFileSync(mods + '/@fontsource-variable/fredoka/files/fredoka-latin-wght-normal.woff2', here + '/vendor/fredoka.woff2');
fs.copyFileSync(mods + '/three/LICENSE', here + '/vendor/three-LICENSE.txt');
