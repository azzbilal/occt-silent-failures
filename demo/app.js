// occt-hunt demo: replay of real runs recorded by demo/trace.py.
// Every number and every mesh shown here comes from data/trace.json and data/*/*.glb.
// Presentation only: camera paths, the tool's slide-in path, the pulse, the panel flip, the wipe.
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
if (params.get("layout") === "vertical") { document.body.classList.add("vertical"); document.documentElement.classList.add("vertical"); }
const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
const reduced = () => motion.matches;

// Time source. Normally the browser clock. With ?record=1 the page runs on a virtual
// clock that demo/record.py advances by exactly one video frame at a time.
const RECORD = params.has("record");
let vnow = 0;
const vtimers = [];
const vticks = new Set();
const now = () => (RECORD ? vnow : performance.now());
const later = (fn, ms) => (RECORD ? vtimers.push({ t: vnow + ms, fn }) : setTimeout(fn, ms));
const onFrame = (fn) => (RECORD ? vticks.add(fn) : requestAnimationFrame(fn));

const COLORS = {
  graphite: 0x1c1f22, part: 0x8e969d, accent: 0x9cc7e0, fault: 0xe5484d, gridMajor: 0x3a4047, gridMinor: 0x2a2f34, neutral: 0xc9d0d6,
  capFill: "#6d757c", capHatch: "#474e55",
};

// Presentation only (camera direction in the CAD frame, distance). Not data.
const VIEW = {
  case1: { dir: [1.0, -1.25, 1.05], overview: 175, close: 118, xray: { dir: [0.32, -1.0, 0.42] } },
  case2: { dir: [1.0, -0.32, 0.38], overview: 120, close: 78, junction: { dir: [1.0, -0.62, 0.34], dist: 46 } },
};
// Presentation only: steps whose rejected face sits inside the part ease into x-ray when the
// fault appears. The viewer can switch x-ray on or off at any step that has a part.
const XRAY_AUTO = { case1: [4] };
const XRAY_OPACITY = 0.17;
// Presentation only: the label beside the tool while it holds before an empty-result cut.
const CUT_LABEL = { case1: { 5: "cut M6 hole here" } };
const TOOL_HOLD = 600;      // ms the tool holds at its real position before the split
const WIPE = 800;           // ms for the wipe into the split view

// --------------------------------------------------------------------------- formatting
const fx = (v, d = 3) => (v === null || v === undefined || Number.isNaN(v) ? "n/a" : Number(v).toFixed(d));
const sci = (v) => (v === null || v === undefined ? "n/a" : v >= 0.01 ? fx(v, 3) : Number(v).toExponential(1));
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
// every number in running text is set in the monospace face
const nums = (s) => esc(s).replace(/[-+]?\d[\d.,]*(?:e[-+]?\d+)?/g, (m) => `<span class="n">${m}</span>`);
const TICK = '<span aria-hidden="true">&#10003;</span>';

// --------------------------------------------------------------------------- three.js setup
const stage = $("stage");
const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true, stencil: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.localClippingEnabled = true;
renderer.setClearColor(COLORS.graphite, 1);
renderer.autoClear = false;            // draw() clears each pass inside its own scissor
stage.prepend(renderer.domElement);

const scene3 = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(32, 1, 1, 3000);
const fullCam = camera.clone();        // the pre-cut view, held still while the wipe passes over it
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.dampingFactor = 0.12;

scene3.add(new THREE.HemisphereLight(0xe6edf2, 0x1c1f22, 1.1));
const key = new THREE.DirectionalLight(0xffffff, 1.9);
key.position.set(90, 160, 110);
scene3.add(key);
const rim = new THREE.DirectionalLight(0xb8d4e6, 0.55);
rim.position.set(-120, 60, -90);
scene3.add(rim);
const grid = new THREE.GridHelper(240, 24, COLORS.gridMajor, COLORS.gridMinor);
grid.position.y = -0.05;
scene3.add(grid);

// CAD frame (Z up, mm) inside a Y-up three.js world
const root = new THREE.Group();
root.rotation.x = -Math.PI / 2;
scene3.add(root);
const c2t = ([x, y, z]) => new THREE.Vector3(x, z, -y);

function hatchTexture() {
  // drawing-style section hatch: thin 45 degree lines on a flat fill
  const c = document.createElement("canvas");
  c.width = c.height = 64;
  const g = c.getContext("2d");
  g.fillStyle = COLORS.capFill;
  g.fillRect(0, 0, 64, 64);
  g.strokeStyle = COLORS.capHatch;
  g.lineWidth = 3;
  for (let k = -64; k <= 128; k += 32) { g.beginPath(); g.moveTo(k, 64); g.lineTo(k + 64, 0); g.stroke(); }
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 4;
  return t;
}

const clipPlanes = [];
const partLook = { color: COLORS.part, metalness: 0.15, roughness: 0.58, side: THREE.DoubleSide,
  clippingPlanes: clipPlanes, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 };
const mat = {
  // the part is drawn in two layers. The front layer is depth-tested against itself (a depth
  // prepass when it fades), so a fading part never shows its inner faces over its outer ones.
  // The x-ray layer shows every face at low opacity.
  part: new THREE.MeshStandardMaterial(partLook),
  partDepth: new THREE.MeshBasicMaterial({ colorWrite: false, transparent: true, side: THREE.DoubleSide, clippingPlanes: clipPlanes,
    polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 }),
  partXray: new THREE.MeshStandardMaterial({ ...partLook, transparent: true, depthWrite: false, opacity: 0 }),
  // the expected result in the split view: the same colour and finish as the part, never
  // see-through. manifold3d's mesh is closed and wound outward, so only front faces are drawn:
  // with both sides, inner faces win the depth test along its long thin top triangles (dots).
  expected: new THREE.MeshStandardMaterial({ ...partLook, side: THREE.FrontSide, clippingPlanes: [], polygonOffset: false }),
  tool: new THREE.MeshBasicMaterial({ color: COLORS.accent, transparent: true, opacity: 0.0, depthWrite: false, side: THREE.DoubleSide, clippingPlanes: clipPlanes }),
  toolEdge: new THREE.LineBasicMaterial({ color: COLORS.accent, transparent: true, opacity: 0.0, clippingPlanes: clipPlanes }),
  // the parts of the tool hidden inside the part, drawn fainter (only before an empty-result cut)
  toolGhost: new THREE.MeshBasicMaterial({ color: COLORS.accent, transparent: true, opacity: 0.0, depthWrite: false, depthTest: false, side: THREE.DoubleSide }),
  toolGhostEdge: new THREE.LineBasicMaterial({ color: COLORS.accent, transparent: true, opacity: 0.0, depthTest: false }),
  faultFill: new THREE.MeshBasicMaterial({ color: COLORS.fault, transparent: true, opacity: 0.28, side: THREE.DoubleSide, depthWrite: false,
    polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2, clippingPlanes: clipPlanes }),
  faultEdge: new THREE.LineBasicMaterial({ color: COLORS.fault, transparent: true, opacity: 1, clippingPlanes: clipPlanes }),
  opening: new THREE.MeshBasicMaterial({ color: COLORS.accent, transparent: true, opacity: 0.62, side: THREE.DoubleSide, depthWrite: false,
    polygonOffset: true, polygonOffsetFactor: -6, polygonOffsetUnits: -6, clippingPlanes: clipPlanes }),
  openingEdge: new THREE.LineBasicMaterial({ color: COLORS.accent, transparent: true, opacity: 1, depthTest: false, clippingPlanes: clipPlanes }),
  faultLine: new THREE.LineBasicMaterial({ color: COLORS.fault, transparent: true, opacity: 0.9 }),
  tolSphere: new THREE.LineBasicMaterial({ color: COLORS.fault, transparent: true, opacity: 0.45 }),
  cap: new THREE.MeshBasicMaterial({ map: hatchTexture(), side: THREE.DoubleSide, stencilWrite: true, stencilRef: 0,
    stencilFunc: THREE.NotEqualStencilFunc, stencilFail: THREE.ReplaceStencilOp,
    stencilZFail: THREE.ReplaceStencilOp, stencilZPass: THREE.ReplaceStencilOp }),
  // x-ray: feature edges of the part, and the step's tool drawn neutral inside it
  partEdge: new THREE.LineBasicMaterial({ color: COLORS.neutral, transparent: true, opacity: 0, depthWrite: false, clippingPlanes: clipPlanes }),
  xrayTool: new THREE.MeshBasicMaterial({ color: COLORS.neutral, transparent: true, opacity: 0, depthWrite: false, side: THREE.DoubleSide,
    polygonOffset: true, polygonOffsetFactor: 2, polygonOffsetUnits: 2, clippingPlanes: clipPlanes }),
  xrayToolEdge: new THREE.LineBasicMaterial({ color: COLORS.neutral, transparent: true, opacity: 0, clippingPlanes: clipPlanes }),
  // faces BRepCheck rejects (solid red) and faces that only differ from the nominal run (outline, light fill)
  rejected: new THREE.MeshStandardMaterial({ color: COLORS.fault, emissive: 0x4a0c0e, metalness: 0, roughness: 0.6, side: THREE.DoubleSide,
    polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2, clippingPlanes: clipPlanes }),
  differsFill: new THREE.MeshBasicMaterial({ color: COLORS.fault, transparent: true, opacity: 0.13, side: THREE.DoubleSide, depthWrite: false,
    polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2, clippingPlanes: clipPlanes }),
  differsEdge: new THREE.LineBasicMaterial({ color: COLORS.fault, transparent: true, opacity: 0.95, clippingPlanes: clipPlanes }),
  // empty result: dashed outline of where the part OCCT dropped was
  goneDash: new THREE.LineDashedMaterial({ color: COLORS.fault, transparent: true, opacity: 0.95, depthTest: false, dashSize: 4, gapSize: 2.6 }),
  dot: new THREE.MeshBasicMaterial({ color: COLORS.fault, depthTest: false }),
};

function stencilMaterial(side, op) {
  return new THREE.MeshBasicMaterial({ side, colorWrite: false, depthWrite: false, depthTest: false, clippingPlanes: clipPlanes,
    stencilWrite: true, stencilFunc: THREE.AlwaysStencilFunc, stencilFail: op, stencilZFail: op, stencilZPass: op });
}
const stencilBack = stencilMaterial(THREE.BackSide, THREE.IncrementWrapStencilOp);
const stencilFront = stencilMaterial(THREE.FrontSide, THREE.DecrementWrapStencilOp);

const layer = { part: new THREE.Group(), cap: new THREE.Group(), tool: new THREE.Group(), fault: new THREE.Group(),
  truth: new THREE.Group(), marks: new THREE.Group(), xray: new THREE.Group(), gone: new THREE.Group(), expected: new THREE.Group() };
Object.values(layer).forEach((g) => root.add(g));
layer.marks.renderOrder = 5;
// which layers each view draws: the single view, and the two panes of the split
const PANE_LEFT = new Set(["expected"]);
const PANE_RIGHT = new Set(["gone"]);
const fullLayers = () => new Set(["part", "tool", "fault", "truth", "marks", "xray"].concat(state.capOn ? ["cap"] : []));

function resize() {
  const r = stage.getBoundingClientRect();
  renderer.setSize(r.width, r.height, false);
  // setSize clears the canvas; redraw now so a layout change never shows an empty frame
  if (state.trace) draw();
}
new ResizeObserver(resize).observe(stage);

// --------------------------------------------------------------------------- data
const loader = new GLTFLoader();
const cache = new Map();
async function geometry(url) {
  if (!url) return null;
  if (!cache.has(url)) {
    cache.set(url, loader.loadAsync("data/" + url.replace(/^data\//, "")).then((g) => {
      let geo = null;
      g.scene.traverse((o) => { if (o.isMesh && !geo) geo = o.geometry; });
      return geo;
    }));
  }
  return cache.get(url);
}

const state = { trace: null, sc: 0, step: 0, playing: false, token: 0, faultOn: false, callouts: [], pending: null,
  xray: 0, xrayOn: false, xrayPref: null, capOn: true, split: null, hold: false, box: null };
const current = () => state.trace.scenes[state.sc];
const lastStep = () => current().steps.length - 1;
const summaryIndex = () => current().steps.length;          // the end card comes after the last step
const atSummary = () => state.step === summaryIndex();
// a step whose boolean returned no part: shown as the split view (expected | what OCCT returned)
const emptyAt = (step) => !!step && step.index > 0 && !step.mesh;

// --------------------------------------------------------------------------- view rectangles
// the 3D area: the viewport minus the end card band when it is shown
function viewRect() {
  const r = stage.getBoundingClientRect();
  const card = $("endcard");
  const band = card.hidden ? 0 : card.offsetHeight;
  return { x: 0, y: 0, w: r.width, h: Math.max(1, r.height - band), W: r.width, H: r.height };
}
const paneRect = (side, R) => ({ x: side === "right" ? R.w / 2 : 0, y: 0, w: R.w / 2, h: R.h });

// --------------------------------------------------------------------------- building blocks
function clear(group) { for (const o of [...group.children]) group.remove(o); }
const edgeCache = new WeakMap();
function edgesOf(geo, material, angle = 28) {
  const k = `${angle}`;
  if (!edgeCache.has(geo)) edgeCache.set(geo, {});
  const c = edgeCache.get(geo);
  if (!c[k]) c[k] = new THREE.EdgesGeometry(geo, angle);
  return new THREE.LineSegments(c[k], material);
}
// Shading normals for manifold3d's flat-shaded display mesh (trace.py stores one normal per
// triangle). At each vertex: the area-weighted mean of the stored face normals that meet at
// exactly that position and lie within 30 degrees of the triangle's own. Positions are unchanged;
// thin sliver triangles weigh almost nothing, so they take their neighbours' shading.
const creasedCache = new WeakMap();
function creased(geo) {
  if (creasedCache.has(geo)) return creasedCache.get(geo);
  const g = geo.index ? geo.toNonIndexed() : geo.clone();
  const p = g.attributes.position.array, fn = g.attributes.normal.array;
  const area = new Float64Array(p.length / 9);
  for (let t = 0; t < area.length; t++) {
    const o = 9 * t;
    const ux = p[o + 3] - p[o], uy = p[o + 4] - p[o + 1], uz = p[o + 5] - p[o + 2];
    const vx = p[o + 6] - p[o], vy = p[o + 7] - p[o + 1], vz = p[o + 8] - p[o + 2];
    area[t] = 0.5 * Math.hypot(uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx);
  }
  const at = new Map();
  const key = (i) => `${p[3 * i]},${p[3 * i + 1]},${p[3 * i + 2]}`;
  for (let i = 0; i < p.length / 3; i++) { const k = key(i); if (!at.has(k)) at.set(k, []); at.get(k).push(i); }
  const crease = Math.cos(THREE.MathUtils.degToRad(30));
  const out = new Float32Array(p.length);
  for (let i = 0; i < p.length / 3; i++) {
    let x = 0, y = 0, z = 0;
    for (const j of at.get(key(i))) {
      const d = fn[3 * i] * fn[3 * j] + fn[3 * i + 1] * fn[3 * j + 1] + fn[3 * i + 2] * fn[3 * j + 2];
      if (d > crease) { const w = area[Math.floor(j / 3)]; x += w * fn[3 * j]; y += w * fn[3 * j + 1]; z += w * fn[3 * j + 2]; }
    }
    const l = Math.hypot(x, y, z);
    if (l > 0) { out[3 * i] = x / l; out[3 * i + 1] = y / l; out[3 * i + 2] = z / l; }
    else { out[3 * i] = fn[3 * i]; out[3 * i + 1] = fn[3 * i + 1]; out[3 * i + 2] = fn[3 * i + 2]; }
  }
  g.setAttribute("normal", new THREE.BufferAttribute(out, 3));
  creasedCache.set(geo, g);
  return g;
}

function wireSphere(radius, centre) {
  // a few great circles: the tolerance OCCT stored on the edge, drawn to scale
  const pts = [];
  const seg = 96;
  const ring = (f) => { for (let i = 0; i < seg; i++) pts.push(f(i / seg), f((i + 1) / seg)); };
  for (let m = 0; m < 6; m++) {
    const a = (m / 6) * Math.PI;
    ring((t) => new THREE.Vector3(Math.cos(a) * Math.cos(2 * Math.PI * t), Math.sin(a) * Math.cos(2 * Math.PI * t), Math.sin(2 * Math.PI * t)).multiplyScalar(radius));
  }
  for (const lat of [-0.6, -0.3, 0, 0.3, 0.6]) {
    const r = Math.cos(lat * Math.PI / 2) * radius, z = Math.sin(lat * Math.PI / 2) * radius;
    ring((t) => new THREE.Vector3(r * Math.cos(2 * Math.PI * t), r * Math.sin(2 * Math.PI * t), z));
  }
  const s = new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(pts), mat.tolSphere);
  s.position.set(...centre);
  return s;
}

function capPlane() {
  // hatched section cap lying in the cutting plane, drawn only where the stencil says "inside material"
  const sc = current();
  const n = new THREE.Vector3(...sc.section.normal).normalize();
  const geo = new THREE.PlaneGeometry(200, 200);
  const size = 200, period = 3.0;                 // hatch period in mm
  mat.cap.map.repeat.set(size / (period * 2), size / (period * 2));
  const m = new THREE.Mesh(geo, mat.cap);
  m.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), n);
  m.position.set(...sc.section.point);
  m.renderOrder = 1.1;
  m.onAfterRender = (r) => r.clearStencil();
  return m;
}

// the last step that returned a part, before this one (what an empty result replaced)
function previousStep(step) {
  const steps = current().steps;
  for (let i = step.index - 1; i >= 0; i--) if (steps[i].mesh) return steps[i];
  return null;
}

// the face drawn from its surface because OCCT's own mesh of it is broken, in a step whose part
// is on screen: the largest such face that has a mesh of its own (the step's rejected or fault mesh)
function patchedFace(s) {
  if (!s || !(s.mesh_patched_faces || []).length) return null;
  const info = s.fault_faces_info || [];
  const own = (url, pick) => { const l = info.filter(pick); return url && l.length === 1 ? { url, index: l[0].index } : null; };
  const m = own(s.rejected_mesh, (f) => f.rejected_by_brepcheck && f.shown_in_red) || own(s.fault_mesh, (f) => f.shown_in_red);
  return m && s.mesh_patched_faces.some((p) => p.index === m.index) ? m : null;
}

// every mesh a step can need, loaded before anything on screen changes
async function load(step) {
  const prev = step.mesh ? null : previousStep(step);
  const note = patchedFace(step.mesh ? step : prev);
  const urls = { part: step.mesh, prev: prev && prev.mesh, fault: step.fault_mesh,
    rejected: step.rejected_mesh, differs: step.differs_mesh, truth: step.truth_mesh, opening: step.opening_mesh, tool: step.tool_mesh,
    note: note && note.url };
  const out = {};
  await Promise.all(Object.entries(urls).map(async ([k, u]) => { out[k] = await geometry(u); }));
  return out;
}

function setPart(geo) {
  // synchronous swap: the old part is replaced in the same frame the new one appears
  clear(layer.part); clear(layer.cap);
  if (!geo) return;
  const front = new THREE.Mesh(geo, mat.part), depth = new THREE.Mesh(geo, mat.partDepth), see = new THREE.Mesh(geo, mat.partXray);
  see.renderOrder = 2; depth.renderOrder = 3; front.renderOrder = 4;
  front.userData.front = true;
  layer.part.add(see, depth, front);
  layer.part.add(edgesOf(geo, mat.partEdge, 28));          // feature edges, drawn in x-ray only
  if (current().section) {
    const back = new THREE.Mesh(geo, stencilBack); back.renderOrder = 1;
    const frontS = new THREE.Mesh(geo, stencilFront); frontS.renderOrder = 1;
    layer.cap.add(back, frontS, capPlane());
  }
}

// x-ray level a: the front layer fades out over its own depth while the x-ray layer fades in
function applyPart() {
  const a = state.xray, f = 1 - a;
  const see = f < 0.999;
  if (mat.part.transparent !== see) { mat.part.transparent = see; mat.part.depthWrite = !see; mat.part.needsUpdate = true; }
  mat.part.opacity = f;
  mat.part.visible = f > 0.002;
  mat.partDepth.visible = see && f > 0.002;
  mat.partXray.opacity = XRAY_OPACITY * a;
  mat.partXray.visible = a > 0.002;
  mat.partEdge.opacity = 0.5 * a;
  mat.partEdge.visible = a > 0.002;
  state.capOn = !see;
}

function setXray(a) {
  state.xray = a;
  applyPart();
  mat.xrayTool.opacity = 0.1 * a;
  mat.xrayToolEdge.opacity = 0.7 * a;
  mat.xrayTool.visible = mat.xrayToolEdge.visible = a > 0.002;
  const on = a >= 0.5;
  if (on !== state.xrayOn) {
    state.xrayOn = on;
    $("xray").setAttribute("aria-pressed", String(on));
    if (state.trace) renderTitleblock();
  }
}

const xrayAuto = (step) => !!step && step.checks.verdict === "fault" && (XRAY_AUTO[current().id] || []).includes(step.index);
// the viewer's choice wins; otherwise x-ray comes on with the fault of an auto step.
// A step with no part has nothing to x-ray: its split view is always opaque.
const xrayWanted = (step, settled) => !emptyAt(step) && (state.xrayPref !== null ? state.xrayPref : settled && xrayAuto(step));
function easeXray(to, ms, token) {
  const x0 = state.xray;
  if (x0 === to) return Promise.resolve(true);
  return tween(ms, (t) => setXray(x0 + (to - x0) * t), token);
}
function setXrayEnabled(step) {
  const off = emptyAt(step);
  $("xray").disabled = off;
  $("xray").title = off ? "X-ray: no part in this view" : "X-ray (x)";
}

function clearFault() {
  clear(layer.fault); clear(layer.truth); clear(layer.marks); clear(layer.gone); clear(layer.xray); clear(layer.expected);
  state.faultOn = false; state.callouts = []; state.box = null;
  drawCallouts();
}

function boxOutline(box) {
  // the 12 edges of the part's bounding box, each with its two face normals; draw() keeps
  // the ones on the silhouette
  const { min: a, max: b } = box;
  const P = (i, j, k) => new THREE.Vector3(i ? b.x : a.x, j ? b.y : a.y, k ? b.z : a.z);
  const edges = [];
  for (const [axis, n1, n2] of [["x", "y", "z"], ["y", "x", "z"], ["z", "x", "y"]]) {
    for (const s1 of [0, 1]) for (const s2 of [0, 1]) {
      const at = (s) => { const v = { x: 0, y: 0, z: 0 }; v[axis] = s; v[n1] = s1; v[n2] = s2; return P(v.x, v.y, v.z); };
      const normal = (ax, s) => { const v = new THREE.Vector3(); v[ax] = s ? 1 : -1; return v; };
      edges.push({ p: [at(0), at(1)], faces: [normal(n1, s1), normal(n2, s2)] });
    }
  }
  return edges.map((e) => {
    const dashed = new THREE.Line(new THREE.BufferGeometry().setFromPoints(e.p), mat.goneDash);
    dashed.computeLineDistances();
    dashed.userData.faces = e.faces;
    dashed.renderOrder = 4;
    return dashed;
  });
}

function restLook() {
  // shared state back to rest, so an interrupted tween or wipe cannot leak into a step
  state.split = null; state.hold = false;
  mat.tool.opacity = 0; mat.toolEdge.opacity = 0; mat.toolGhost.opacity = 0; mat.toolGhostEdge.opacity = 0;
  applyPart();
}

// "OCCT's own mesh of this face is broken": a label on a face trace.py drew from its surface,
// at a point of that face the camera of `view` can see (unless the part is in x-ray)
const ray = new THREE.Raycaster();
function meshNote(s, faceGeo, view, xray) {
  const face = patchedFace(s);
  const front = layer.part.children.find((o) => o.userData.front);
  if (!face || !faceGeo || !front) return null;
  const R = viewRect();
  const cam = camera.clone();
  cam.aspect = R.w / R.h;
  cam.position.copy(view.pos); cam.lookAt(view.target);
  cam.updateProjectionMatrix(); cam.updateMatrixWorld();
  root.updateMatrixWorld(true);
  const pos = faceGeo.attributes.position;
  const step = Math.max(1, Math.floor(pos.count / 160));
  const seen = [];
  for (let i = 0; i < pos.count; i += step) {
    const local = new THREE.Vector3().fromBufferAttribute(pos, i);
    const w = local.clone().applyMatrix4(root.matrixWorld);
    const ndc = w.clone().project(cam);
    if (Math.abs(ndc.x) > 0.9 || Math.abs(ndc.y) > 0.9 || ndc.z > 1) continue;
    if (!xray) {
      const d = w.distanceTo(cam.position);
      ray.set(cam.position, w.clone().sub(cam.position).normalize());
      ray.far = d + 1;
      const hit = ray.intersectObject(front, false)[0];
      if (!hit || hit.distance < d - 0.25) continue;            // something of the part is in front
    }
    seen.push({ local, ndc });
  }
  if (!seen.length) return null;
  const cx = seen.reduce((a, p) => a + p.ndc.x, 0) / seen.length, cy = seen.reduce((a, p) => a + p.ndc.y, 0) / seen.length;
  const best = seen.reduce((a, p) => (Math.hypot(p.ndc.x - cx, p.ndc.y - cy) < Math.hypot(a.ndc.x - cx, a.ndc.y - cy) ? p : a));
  return { at: best.local.toArray(), cls: "meshnote", dx: -1, dy: -1, html: "OCCT's own mesh of this face is broken" };
}

function buildFault(step, g, view) {
  // the step's marks and x-ray contents, built in one synchronous pass
  clearFault();
  if (g.tool) {                      // x-ray: the step's tool path, neutral, inside the part
    layer.xray.add(new THREE.Mesh(g.tool, mat.xrayTool), edgesOf(g.tool, mat.xrayToolEdge, 30));
  }
  const note = step.mesh && meshNote(step, g.note, view, xrayWanted(step, true));
  if (note) state.callouts.push(note);
  if (step.checks.verdict !== "fault") return;
  state.faultOn = true;
  const c = step.checks;
  const reasons = c.reasons || [];
  if (g.rejected) {
    layer.fault.add(new THREE.Mesh(g.rejected, mat.rejected));                 // BRepCheck rejects it on its own
    if (g.differs) layer.fault.add(new THREE.Mesh(g.differs, mat.differsFill), edgesOf(g.differs, mat.differsEdge, 20));
  } else if (g.fault) {
    layer.fault.add(new THREE.Mesh(g.fault, mat.faultFill));
    layer.fault.add(edgesOf(g.fault, mat.faultEdge, 20));     // outline of the faulty faces
  }
  if (g.opening && c.opening_centre) {
    // manifold3d: the part of the bore wall that the A drilling removes
    layer.truth.add(new THREE.Mesh(g.opening, mat.opening));
    layer.truth.add(edgesOf(g.opening, mat.openingEdge, 35));
    state.callouts.push({ at: c.opening_centre, cls: "truth", dx: -1, dy: -1, html: "should be a hole here" });
  }
  const dotAt = (p) => {
    const dot = new THREE.Mesh(new THREE.SphereGeometry(0.7, 16, 12), mat.dot);
    dot.position.set(...p); dot.renderOrder = 6;
    layer.marks.add(dot);
  };
  const loose = (step.loose_edges || []).slice().sort((a, b) => b.tolerance_mm - a.tolerance_mm)[0];
  if (loose) {
    layer.marks.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(loose.points.map((p) => new THREE.Vector3(...p))), mat.faultLine));
    dotAt(loose.centre);
    layer.marks.add(wireSphere(loose.tolerance_mm, loose.centre));
    state.callouts.push({ at: loose.centre, cls: "", dx: 1, dy: -1,
      html: `edge <b>${fx(loose.length_mm * 1000, 1)} um</b> long, tolerance <b>${fx(loose.tolerance_mm, 1)} mm</b>` });
  } else if ((step.loose_vertices || [])[0] && reasons.includes("invalid")) {
    const v = step.loose_vertices[0];
    dotAt(v.point);
    state.callouts.push({ at: v.point, cls: "", dx: 1, dy: -1, html: `vertex tolerance <b>${fx(v.tolerance_mm, 1)} mm</b>` });
  }
}

function buildSplit(step, g) {
  // an empty result: left pane, the manifold3d result of the same booleans as an opaque solid;
  // right pane, what OCCT returned (nothing) inside the dashed outline of the part it dropped
  if (g.truth) layer.expected.add(new THREE.Mesh(creased(g.truth), mat.expected));
  if (g.prev) {
    g.prev.computeBoundingBox();
    const box = g.prev.boundingBox.clone();
    state.box = box;
    layer.gone.add(...boxOutline(box));
    state.callouts.push({ at: box.getCenter(new THREE.Vector3()).toArray(), pane: "right", center: true, cls: "",
      html: `empty (<b>${step.checks.solids} solids</b>)` });
  }
  state.faultOn = true;
}

function settle(step, g) {
  // a step's final look: used by direct jumps, reduced motion, the summary and the end of a cut
  clear(layer.tool);
  restLook();
  setXrayEnabled(step);
  setPart(g.part);
  setXray(xrayWanted(step, true) ? 1 : 0);
  if (emptyAt(step)) {
    clearFault();
    buildSplit(step, g);
    setSplit(1);
  } else buildFault(step, g, viewFor(step.index === 0 ? null : step, step.index > 0, true));
  renderTitleblock();
  drawCallouts();
}

function showTool(step, geo, ghost = false) {
  clear(layer.tool);
  if (!geo) return null;
  const g = new THREE.Group();
  g.add(new THREE.Mesh(geo, mat.tool));
  g.add(edgesOf(geo, mat.toolEdge, 30));
  if (ghost) {
    const m = new THREE.Mesh(geo, mat.toolGhost), e = edgesOf(geo, mat.toolGhostEdge, 30);
    m.renderOrder = e.renderOrder = 7;
    g.add(m, e);
  }
  layer.tool.add(g);
  return g;
}
function toolAlpha(t, ghost) {
  mat.tool.opacity = 0.28 * t; mat.toolEdge.opacity = 0.9 * t;
  mat.toolGhost.opacity = ghost ? 0.12 * t : 0; mat.toolGhostEdge.opacity = ghost ? 0.5 * t : 0;
}

// --------------------------------------------------------------------------- the split view
function setSplit(u) {
  // u: how far the wipe has come across the 3D area (0 to 1); 1 is the settled split
  state.split = u;
  renderTitleblock();
}

function placePanes(R) {
  const el = $("panes");
  const on = state.split !== null;
  if (el.hidden === on) el.hidden = !on;
  if (!on) return;
  el.style.width = `${R.w}px`; el.style.height = `${R.h}px`;
  el.style.clipPath = state.split < 1 ? `inset(0 ${(1 - state.split) * 100}% 0 0)` : "";
}

// --------------------------------------------------------------------------- callouts with leader lines
const v3 = new THREE.Vector3();
function screenRect(box, F, cam) {
  // the part's bounding box projected into a view rectangle, in pixels
  const R = { x0: Infinity, y0: Infinity, x1: -Infinity, y1: -Infinity };
  for (const i of [0, 1]) for (const j of [0, 1]) for (const k of [0, 1]) {
    v3.set(i ? box.max.x : box.min.x, j ? box.max.y : box.min.y, k ? box.max.z : box.min.z).applyMatrix4(root.matrixWorld).project(cam);
    const x = F.x + (v3.x * 0.5 + 0.5) * F.w, y = F.y + (-v3.y * 0.5 + 0.5) * F.h;
    R.x0 = Math.min(R.x0, x); R.x1 = Math.max(R.x1, x); R.y0 = Math.min(R.y0, y); R.y1 = Math.max(R.y1, y);
  }
  return R;
}

const LEADER = { truth: "var(--accent)", tool: "var(--accent)", meshnote: "var(--muted)" };
function drawCallouts() {
  const svg = $("leaders");
  stage.querySelectorAll(".callout").forEach((el, i) => { if (i >= state.callouts.length) el.remove(); });
  const R = viewRect();
  const split = state.split !== null;
  const wiping = split && state.split < 1;
  const wx = split ? state.split * R.w : Infinity;          // the wipe edge
  const r = stage.getBoundingClientRect();
  const sr = stage.querySelector(".sheet").getBoundingClientRect();
  const sheet = sr.width ? { x0: sr.left - r.left - 8, x1: sr.right - r.left, y0: sr.top - r.top - 8, y1: sr.bottom - r.top } : null;
  let oldLines = "", newLines = "";
  state.callouts.forEach((c, i) => {
    let el = stage.querySelectorAll(".callout")[i];
    if (!el) { el = document.createElement("div"); stage.append(el); }
    el.className = `callout num ${c.cls}`;
    if (el.innerHTML !== c.html) el.innerHTML = c.html;
    // a pane label belongs to the split; any other label to the single view (held still during the wipe)
    const F = c.pane ? paneRect(c.pane, R) : R;
    const cam = !c.pane && split ? fullCam : camera;
    v3.set(...c.at).applyMatrix4(root.matrixWorld).project(cam);
    const px = F.x + (v3.x * 0.5 + 0.5) * F.w, py = F.y + (-v3.y * 0.5 + 0.5) * F.h;
    const w = el.offsetWidth, h = el.offsetHeight;
    const clampX = (x) => Math.min(Math.max(x, F.x + 12), F.x + F.w - w - 12);
    const clampY = (y) => Math.min(Math.max(y, F.y + 12), F.y + F.h - h - 12);
    let lx, ly, ax, ay, leader = true;
    if (c.center && state.box) {
      // inside the outline of what is gone: centred on it, no leader
      const B = screenRect(state.box, F, cam);
      lx = clampX((B.x0 + B.x1) / 2 - w / 2); ly = clampY((B.y0 + B.y1) / 2 - h / 2); leader = false;
    } else {
      const off = Math.min(160, F.w * 0.16);
      lx = clampX(px + c.dx * off - (c.dx < 0 ? w : 0));
      ly = clampY(py + c.dy * off * 0.7 - h);
      ax = lx + (c.dx < 0 ? w : 0); ay = ly + h;            // corner of the label nearest the point
      if (sheet && lx < sheet.x1 && lx + w > sheet.x0 && ly < sheet.y1 && ly + h > sheet.y0) {
        lx = clampX(sheet.x0 - w - 12);                      // never over the title block and x-ray switch
        ax = lx + (c.dx < 0 ? w : 0);
      }
    }
    el.style.left = `${lx}px`; el.style.top = `${ly}px`;
    // during the wipe a pane label shows left of the edge, a single-view label right of it
    el.style.clipPath = !wiping ? "" : c.pane ? `inset(0 ${Math.max(0, lx + w - wx)}px 0 0)` : `inset(0 0 0 ${Math.max(0, wx - lx)}px)`;
    const alpha = c.alpha === undefined ? 1 : c.alpha;
    el.style.opacity = alpha < 1 ? String(alpha) : "";
    el.hidden = v3.z > 1 || alpha <= 0.01 || (c.pane && wx <= lx) || (!c.pane && split && wx >= lx + w);
    const col = LEADER[c.cls] || "var(--fault)";
    const line = `<g opacity="${alpha}"><line x1="${ax}" y1="${ay}" x2="${px}" y2="${py}" stroke="${col}"/><circle cx="${px}" cy="${py}" r="3.5" stroke="${col}"/></g>`;
    if (!el.hidden && leader) { if (c.pane) newLines += line; else oldLines += line; }
  });
  svg.innerHTML = !wiping ? oldLines + newLines
    : `<defs><clipPath id="cl-new"><rect x="0" y="0" width="${wx}" height="${R.h}"/></clipPath>`
      + `<clipPath id="cl-old"><rect x="${wx}" y="0" width="${Math.max(0, R.w - wx)}" height="${R.h}"/></clipPath></defs>`
      + `<g clip-path="url(#cl-old)">${oldLines}</g><g clip-path="url(#cl-new)">${newLines}</g>`;
}

// --------------------------------------------------------------------------- animation helpers
const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
function tween(ms, fn, token) {
  if (reduced() || ms <= 0) { fn(1); return Promise.resolve(token === state.token); }
  return new Promise((resolve) => {
    const t0 = now();
    const tick = () => {
      if (token !== state.token) return resolve(false);
      const t = Math.min(1, (now() - t0) / ms);
      fn(ease(t));
      if (t < 1) onFrame(tick); else resolve(true);
    };
    onFrame(tick);
  });
}
// holds are reading time, not motion: they apply with reduced motion too
const wait = (ms, token) => new Promise((r) => later(() => r(token === state.token), ms));

function flip(el, token) {
  // the verdict card turns over to the named failure (presentation only)
  return tween(520, (t) => {
    el.style.transform = t < 1 ? `perspective(600px) rotateX(${-88 * (1 - t)}deg)` : "";
    el.style.opacity = String(0.2 + 0.8 * t);
  }, token);
}

function fitDistance(radius, aspect) {
  // camera distance at which a sphere of this radius fits the narrower field of view
  const half = THREE.MathUtils.degToRad(camera.fov / 2);
  const fit = Math.min(half, Math.atan(Math.tan(half) * aspect));
  return radius / Math.sin(fit);
}

function viewFor(step, close, settled = false) {
  // settled: the step's verdict is on screen, so frame the fault rather than the tool
  const sc = current();
  const v = VIEW[sc.id];
  const R = viewRect();
  const fault = settled && step && step.checks.verdict === "fault";
  const loose = fault && (step.loose_edges || [])[0];
  const junction = fault && (step.checks.reasons || []).includes("covered") && step.checks.opening_centre && v.junction;
  const xray = fault && v.xray && step._xrayFrame && xrayWanted(step, true);
  let focus = step ? step.focus : [0, 0, 25];
  let dir = v.dir, dist = close ? v.close : v.overview;
  if (settled && emptyAt(step) && sc._block) {
    // the split: the whole block fits each pane, the same camera in both
    focus = sc._block.centre; dist = fitDistance(sc._block.radius, R.w / 2 / R.h) * 1.02;
  } else if (xray) {
    // frame the tool path and the rejected face inside the part
    const f = step._xrayFrame;
    focus = f.centre; dir = v.xray.dir; dist = fitDistance(f.radius, R.w / R.h) * 1.08;
  } else if (loose) { focus = loose.centre; dist = Math.max(v.close, loose.tolerance_mm * 4.2); }
  else if (junction) { focus = step.checks.opening_centre; dir = v.junction.dir; dist = v.junction.dist; }
  else if (fault && step._faultCentre) focus = step._faultCentre;
  const target = c2t(focus);
  return { target, pos: target.clone().add(c2t(dir).normalize().multiplyScalar(dist)) };
}

function flyTo(view, ms, token) {
  const p0 = camera.position.clone(), t0 = controls.target.clone();
  return tween(ms, (t) => {
    camera.position.lerpVectors(p0, view.pos, t);
    controls.target.lerpVectors(t0, view.target, t);
  }, token);
}

// --------------------------------------------------------------------------- panel
function row(k, v, cls = "") { return `<div><dt>${k}</dt><dd class="num ${cls}">${v}</dd></div>`; }

function renderPanel(step, phase = "done") {
  const n = lastStep();
  $("step-title").innerHTML = step.index === 0 ? esc(step.operation)
    : `<span class="n">${step.index}</span> of <span class="n">${n}</span>&ensp;${esc(step.operation)}`;
  $("step-params").textContent = step.params;
  const c = step.checks;

  // OCCT says: what the boolean reports to your code, then what you only learn if you ask
  const says = $("says");
  if (!step.occt) {
    says.innerHTML = `<div class="block"><h5>Reported to your code</h5><dl>${row("Operation", "none yet")}</dl></div>`;
  } else if (phase === "running") {
    says.innerHTML = `<div class="block"><h5>Reported to your code</h5><dl>${row("IsDone", "running")}</dl></div>`;
  } else {
    const o = step.occt;
    const done = o.is_done ? `<span class="pill">${TICK}done</span>` : `<span class="pill not">not done</span>`;
    const brep = !o.brepcheck_valid ? "invalid" : c.solids === 0 ? "valid (the part is empty)" : "valid";
    says.innerHTML = `
      <div class="block"><h5>Reported to your code</h5><dl>
        <div><dt>IsDone</dt><dd class="num">${done}</dd></div>
        ${row("Errors", o.has_errors ? "reported" : "none", o.has_errors ? "bad" : "")}
        ${row("Warnings", o.has_warnings ? "reported" : "none")}
      </dl></div>
      <div class="block secondary"><h5>Only if you ask</h5><dl>
        ${row("BRepCheck", brep, o.brepcheck_valid ? "" : "bad")}
      </dl></div>`;
  }

  const verdict = $("verdict"), checks = $("checks"), insight = $("insight"), more = $("more");
  if (phase === "running") {
    verdict.className = "verdict";
    verdict.innerHTML = `<p class="name">Checking</p>`;
    checks.innerHTML = "";
    insight.hidden = true; more.hidden = true;
    return;
  }
  const fault = c.verdict === "fault";
  verdict.className = "verdict" + (fault ? " fault" : " ok");
  verdict.innerHTML = fault
    ? `<p class="name">${esc(c.verdict_title)}</p><ul>${(c.detail_lines || []).map((l) => `<li>${nums(l)}</li>`).join("")}</ul>`
    : `<p class="name"><span class="tick">${TICK}</span> Matches the truth</p>`;
  verdict.style.transform = ""; verdict.style.opacity = "";
  if (fault && phase === "reveal") flip(verdict, state.token);
  insight.hidden = !c.insight;
  insight.innerHTML = c.insight ? nums(c.insight) : "";

  const diff = c.volume - c.truth_m3;
  const rows = [
    row("Volume", `${fx(c.volume)} mm3`, (c.reasons || []).some((r) => r === "volume" || r === "empty") ? "bad" : ""),
    row("Truth, manifold3d", `${fx(c.truth_m3)} ± ${fx(c.truth_m3_err)}`),
    row("Difference", `${diff >= 0 ? "+" : ""}${fx(diff)} mm3`, fault && Math.abs(diff) > 1 ? "bad" : ""),
    row("Solids", `${c.solids}`, c.solids !== 1 ? "bad" : ""),
    row("Max edge tolerance", c.max_tolerance === null ? "n/a (empty)" : `${sci(c.max_tolerance)} mm`, c.max_tolerance > 1e-3 ? "bad" : ""),
  ];
  if (c.p_wall_area !== undefined) {
    rows.push(row("Bore wall kept by OCCT", `${fx(c.p_wall_area, 1)} of ${fx(c.p_wall_full_area, 1)} mm2`, c.p_wall_covers_opening ? "bad" : ""));
    const open = c.truth_air_pockets === 1 && c.truth_material_on_A_axis < 1e-9;
    rows.push(row("Junction, manifold3d", `${open ? "open" : "closed"}, ${c.truth_air_pockets} connected cavity`));
    rows.push(row("Opening, manifold3d", `${fx(c.truth_opening_area, 1)} mm2`));
  }
  checks.innerHTML = rows.join("");
  more.hidden = false;
  $("checks-more").innerHTML = row("Truth, SDF", `${fx(c.truth_sdf, 1)} ± ${fx(c.truth_sdf_err, 1)}`)
    + row("Faces flagged", `${(step.fault_faces || []).length}`);
}

function renderNote() {
  const sc = current();
  const m = state.trace.meta;
  const truth = sc.steps.some((s) => s.opening_mesh);
  $("note").innerHTML = `
    <p class="legend"><span class="l-part">result</span>${sc.section ? '<span class="l-cut">cut face</span>' : ""}<span class="l-tool">tool</span><span class="l-fault">fault</span>${truth ? '<span class="l-truth">truth (manifold3d)</span>' : ""}</p>
    ${sc.footnote ? `<p>Note: ${nums(sc.footnote)}</p>` : ""}
    <p class="num">trace.py, CadQuery ${m.cadquery}, OCCT ${m.occt}, manifold3d ${m.manifold3d}</p>`;
}

function renderTitleblock() {
  const sc = current();
  const step = sc.steps[Math.min(state.step, lastStep())];
  const view = state.split !== null ? "split, same camera" : state.xrayOn ? "x-ray" : sc.section ? "half section, x = -22" : "full part";
  const rows = [
    ["Step", atSummary() ? "summary" : `${step.index} / ${lastStep()}  ${step.label === "block" ? "start" : step.label}`],
    ["View", view], ["Grid", "10 mm"],
  ];
  $("titleblock").innerHTML = rows.map(([k, v]) => `<div>${k}</div><div class="num">${v}</div>`).join("");
}

function renderTimeline() {
  const sc = current();
  const items = sc.steps.map((s) => {
    const done = s.index <= state.step && s.index !== state.pending;
    const mark = !done ? "future" : s.checks.verdict === "fault" ? "fault" : "ok";
    const label = mark === "fault" ? "fault found" : mark === "ok" ? "matches the truth" : "not yet run";
    return `<li><button data-step="${s.index}" ${s.index === state.step ? 'aria-current="step"' : ""}>
      <span class="num">${s.index}</span>
      <span class="op">${esc(s.operation)}<small>${esc(s.params)}</small></span>
      <span class="mark ${mark}" role="img" aria-label="${label}"></span></button></li>`;
  });
  items.push(`<li class="summary"><button data-step="${summaryIndex()}" ${atSummary() ? 'aria-current="step"' : ""}>
      <span class="num"></span><span class="op">Summary</span><span></span></button></li>`);
  $("steps").innerHTML = items.join("");
}

function renderScenes() {
  $("scenes").innerHTML = state.trace.scenes.map((s, i) =>
    `<button data-scene="${i}" aria-pressed="${i === state.sc}"><span class="num">${i + 1}</span>${esc(s.title)}</button>`).join("");
}

function renderEndcard(show) {
  // a band along the bottom of the viewport; the 3D view stays visible above it
  const el = $("endcard");
  if (!show) { el.hidden = true; stage.style.removeProperty("--band"); return; }
  const e = current().end_card;
  el.innerHTML = `
    <h2>${nums(e.headline)}</h2>
    <div class="row">
      <dl class="io"><dt>In</dt><dd>${nums(e.in)}</dd><dt>Out</dt><dd class="out">${nums(e.out)}</dd></dl>
      <div class="side">
        <p class="facts num">${e.facts.map(esc).join("</span><span>").replace(/^/, "<span>")}</span></p>
        <button id="replay" type="button">Replay</button>
      </div>
    </div>`;
  el.hidden = false;
  stage.style.setProperty("--band", `${el.offsetHeight}px`);
  $("replay").addEventListener("click", () => { stop(); play(); });
}

// --------------------------------------------------------------------------- steps
async function show(index, { animate = false } = {}) {
  const token = ++state.token;
  state.pending = null;
  const sc = current();
  if (index === summaryIndex()) {
    // end card over the last step's final state
    const last = sc.steps[lastStep()];
    const g = await load(last);
    if (token !== state.token) return false;
    state.step = index;
    $("scrub").value = String(index);
    renderEndcard(true);                 // first, so the 3D area and the camera fit leave room for it
    settle(last, g);
    renderTimeline(); renderTitleblock(); renderPanel(last, "done");
    flyTo(viewFor(last, true, true), animate ? 700 : 0, token);
    $("play").textContent = "Replay"; $("play").setAttribute("aria-label", "Replay");
    return true;
  }
  const step = sc.steps[index];
  const forward = animate && index === state.step + 1 && index > 0;
  const g = await load(step);           // cached after setScene; nothing on screen changes until it is here
  if (token !== state.token) return false;
  renderEndcard(false);
  state.step = index;
  $("scrub").value = String(index);
  renderTimeline();
  renderTitleblock();

  if (!forward) {
    settle(step, g);
    renderPanel(step, "done");
    flyTo(viewFor(index === 0 ? null : step, index > 0, true), animate ? 700 : 0, token);
    return true;
  }

  // cinematic forward step: camera, tool in, cut, verdict
  state.pending = index;          // its verdict is not on screen yet
  renderTimeline();
  renderPanel(step, "running");
  restLook();
  setXrayEnabled(step);
  if (emptyAt(step)) return emptyCut(step, g, token);
  const xrayWas = state.xray > 0;
  if (xrayWas) { state.callouts = []; drawCallouts(); } else clearFault();
  const moved = await Promise.all([flyTo(viewFor(step, true), 900, token), easeXray(xrayWanted(step, false) ? 1 : 0, 450, token)]);
  if (!moved.every(Boolean)) return false;
  if (xrayWas) clearFault();      // the last step's marks go once x-ray has eased out over them
  const tool = showTool(step, g.tool);
  if (tool) {
    const start = new THREE.Vector3(...step.tool_axis).multiplyScalar(-26);
    tool.position.copy(start);
    await tween(250, (t) => toolAlpha(t, false), token);
    if (!(await tween(950, (t) => tool.position.copy(start).multiplyScalar(1 - t), token))) return false;
  }
  setPart(g.part);
  renderPanel(step, "occt");
  await tween(380, (t) => toolAlpha(1 - t, false), token);
  clear(layer.tool);
  if (!(await wait(260, token))) return false;
  const view = viewFor(step, true, true);
  buildFault(step, g, view);
  state.pending = null;
  renderTimeline();
  renderPanel(step, "reveal");
  if (step.checks.verdict === "fault") {
    const x = xrayWanted(step, true) ? 1 : 0;
    await Promise.all([flyTo(view, x ? 1100 : 900, token), easeXray(x, 1100, token)]);
  } else await easeXray(xrayWanted(step, true) ? 1 : 0, 450, token);
  return token === state.token;
}

async function emptyCut(step, g, token) {
  // before the cut: the last part OCCT returned, opaque, and the step's real tool at its real
  // position. Then the split: the expected result left, what OCCT returned right.
  const xrayWas = state.xray > 0;
  if (xrayWas) { state.callouts = []; drawCallouts(); } else clearFault();
  const pre = viewFor(step, true);
  // the last step's red faces go as soon as the part is opaque again, before the tool comes in
  const opaque = easeXray(0, 450, token).then((ok) => { if (ok) clearFault(); return ok; });
  const moved = await Promise.all([flyTo(pre, 900, token), opaque]);
  if (!moved.every(Boolean)) return false;
  const note = meshNote(previousStep(step), g.note, pre, false);
  if (note) state.callouts.push(note);
  const tool = showTool(step, g.tool, true);
  if (tool) {
    const start = new THREE.Vector3(...step.tool_axis).multiplyScalar(-26);
    tool.position.copy(start);
    await tween(250, (t) => toolAlpha(t, true), token);
    if (!(await tween(950, (t) => tool.position.copy(start).multiplyScalar(1 - t), token))) return false;
    // label at the tool's mouth on the part's top
    g.tool.computeBoundingBox();
    const block = current()._block.box, b = g.tool.boundingBox.clone().intersect(block);
    const label = (CUT_LABEL[current().id] || {})[step.index];
    if (label) state.callouts.push({ at: [(b.min.x + b.max.x) / 2, (b.min.y + b.max.y) / 2, b.max.z], cls: "tool", dx: 1, dy: -1, html: esc(label) });
  }
  state.hold = true;
  if (!(await wait(TOOL_HOLD, token))) return false;
  state.hold = false;
  renderPanel(step, "occt");
  // the wipe: the split is revealed from the left over the held pre-cut view
  fullCam.copy(camera);
  buildSplit(step, g);
  const v = viewFor(step, true, true);
  camera.position.copy(v.pos); controls.target.copy(v.target); controls.update();
  setSplit(0);
  if (!(await tween(WIPE, (t) => setSplit(t), token))) return false;
  setSplit(1);
  clear(layer.tool); setPart(null);
  state.callouts = state.callouts.filter((c) => c.pane);
  drawCallouts();
  state.pending = null;
  renderTimeline();
  renderPanel(step, "reveal");
  return token === state.token;
}

async function play() {
  if (state.playing) return;
  state.playing = true;
  $("play").textContent = "Pause";
  $("play").setAttribute("aria-label", "Pause");
  const sc = current();
  if (state.step >= lastStep()) await show(0, { animate: true });
  if (!(await wait(500, state.token)) || !state.playing) return;
  while (state.playing && state.step < lastStep()) {
    const ok = await show(state.step + 1, { animate: true });
    if (!ok || !state.playing) return;
    const hold = sc.steps[state.step].checks.verdict === "fault" ? 3600 : 1100;
    if (!(await wait(hold, state.token)) || !state.playing) return;
  }
  if (state.playing) await show(summaryIndex(), { animate: true });
  stop();
}

function stop() {
  state.playing = false;
  const end = state.step >= lastStep();
  $("play").textContent = end ? "Replay" : "Play";
  $("play").setAttribute("aria-label", $("play").textContent);
}

async function setScene(i) {
  stop();
  state.sc = i;
  state.step = 0;
  const sc = current();
  renderScenes();
  $("caption").innerHTML = nums(sc.caption);
  $("caption-sub").hidden = !sc.caption_sub;
  $("caption-sub").innerHTML = sc.caption_sub ? nums(sc.caption_sub) : "";
  $("trigger").innerHTML = `Trigger, as tested: ${nums(sc.trigger)}`;
  $("scrub").max = String(summaryIndex());
  renderNote();
  const token = ++state.token;            // stops any running step; the old part stays until the new one is loaded
  await Promise.all(sc.steps.flatMap((s) => [s.mesh, s.tool_mesh, s.fault_mesh, s.truth_mesh, s.opening_mesh,
    s.rejected_mesh, s.differs_mesh]).filter(Boolean).map(geometry));
  if (token !== state.token) return;
  const block = await geometry(sc.steps[0].mesh);
  block.computeBoundingBox();
  const sphere = block.boundingBox.getBoundingSphere(new THREE.Sphere());
  sc._block = { box: block.boundingBox, centre: sphere.center.toArray(), radius: sphere.radius };
  for (const s of sc.steps) {   // centre of the faulty faces, from the fault mesh itself
    const g = await geometry(s.fault_mesh);
    if (g) { g.computeBoundingBox(); const c = new THREE.Vector3(); g.boundingBox.getCenter(c); s._faultCentre = c.toArray(); }
    const rej = await geometry(s.rejected_mesh), tool = await geometry(s.tool_mesh);
    if (rej && tool) {
      // x-ray framing: the rejected face, the tool path inside the block, and the loose vertex
      rej.computeBoundingBox(); tool.computeBoundingBox();
      const box = rej.boundingBox.clone().union(tool.boundingBox.clone().intersect(block.boundingBox));
      (s.loose_vertices || []).slice(0, 1).forEach((v) => box.expandByPoint(new THREE.Vector3(...v.point)));
      const sp = box.getBoundingSphere(new THREE.Sphere());
      s._xrayFrame = { centre: sp.center.toArray(), radius: sp.radius };
    }
  }
  // clipping changes only now, in the same frame as the new scene's first part
  clipPlanes.length = 0;
  if (sc.section) {
    const n = c2t(sc.section.normal).normalize();
    clipPlanes.push(new THREE.Plane().setFromNormalAndCoplanarPoint(n, c2t(sc.section.point)));
  }
  [...Object.values(mat), stencilBack, stencilFront].forEach((m) => { m.needsUpdate = true; });
  state.xrayPref = null;
  renderEndcard(false);
  const v = viewFor(null, false);
  camera.position.copy(v.pos); controls.target.copy(v.target);
  await show(0);
  stop();
}

function toggleXray() {
  // the viewer's choice; it holds until they switch again or change scene
  if ($("xray").disabled) return;
  state.xrayPref = !state.xrayOn;
  easeXray(state.xrayPref ? 1 : 0, 450, state.token);
}

// --------------------------------------------------------------------------- input
$("play").addEventListener("click", () => (state.playing ? stop() : play()));
$("prev").addEventListener("click", () => { stop(); if (state.step > 0) show(state.step - 1); });
$("next").addEventListener("click", () => { stop(); if (state.step < summaryIndex()) show(state.step + 1, { animate: true }); });
$("scrub").addEventListener("input", (e) => { stop(); show(Number(e.target.value)); });
$("steps").addEventListener("click", (e) => { const b = e.target.closest("button[data-step]"); if (b) { stop(); show(Number(b.dataset.step)); } });
$("scenes").addEventListener("click", (e) => { const b = e.target.closest("button[data-scene]"); if (b) setScene(Number(b.dataset.scene)); });
$("xray").addEventListener("click", toggleXray);
document.addEventListener("keydown", (e) => {
  if (e.altKey || e.ctrlKey || e.metaKey) return;
  const onControl = e.target.closest("button, input, summary");
  if (e.key === " " && !onControl) { e.preventDefault(); $("play").click(); }
  else if (e.key === "ArrowRight" && !e.target.matches("input")) { e.preventDefault(); $("next").click(); }
  else if (e.key === "ArrowLeft" && !e.target.matches("input")) { e.preventDefault(); $("prev").click(); }
  else if (e.key === "Home") { stop(); show(0); }
  else if (e.key === "End") { stop(); show(summaryIndex()); }
  else if ((e.key === "x" || e.key === "X") && !e.target.matches("input")) toggleXray();
  else if (/^[1-9]$/.test(e.key) && Number(e.key) <= state.trace.scenes.length) setScene(Number(e.key) - 1);
});

// --------------------------------------------------------------------------- render loop
function pass(cam, rect, x0, x1, show, H) {
  // one view into `rect` (CSS px from the top left), drawn only between x0 and x1
  const a = Math.max(rect.x, x0), b = Math.min(rect.x + rect.w, x1);
  if (b - a < 0.5) return;
  const y = H - rect.y - rect.h;
  renderer.setViewport(rect.x, y, rect.w, rect.h);
  renderer.setScissor(a, y, b - a, rect.h);
  for (const k in layer) layer[k].visible = show.has(k);
  renderer.clear();
  renderer.render(scene3, cam);
}

function draw() {
  controls.update();
  if (state.faultOn) {
    const p = reduced() ? 0.5 : 0.5 + 0.5 * Math.sin(now() / 260);
    mat.faultFill.opacity = 0.18 + 0.2 * p;
    mat.tolSphere.opacity = 0.3 + 0.2 * p;
  }
  const R = viewRect();
  const split = state.split !== null;
  camera.aspect = (split ? R.w / 2 : R.w) / R.h;
  camera.updateProjectionMatrix();
  if (layer.gone.children.length) {
    // outline of the dropped part: keep the box edges between a face toward the camera and one away
    const eye = root.worldToLocal(camera.position.clone());
    const box = state.box;
    const faces = (n) => {
      const p = n.x ? (n.x > 0 ? box.max.x : box.min.x) : n.y ? (n.y > 0 ? box.max.y : box.min.y) : (n.z > 0 ? box.max.z : box.min.z);
      const e = n.x ? eye.x : n.y ? eye.y : eye.z;
      return (n.x + n.y + n.z) * (e - p) > 0;
    };
    layer.gone.children.forEach((g) => { const [a, b] = g.userData.faces; g.visible = faces(a) !== faces(b); });
  }
  renderer.setScissorTest(true);
  renderer.setViewport(0, 0, R.W, R.H);
  renderer.setScissor(0, 0, R.W, R.H);
  renderer.clear();
  if (!split) pass(camera, R, 0, R.w, fullLayers(), R.H);
  else {
    const wx = state.split * R.w;
    pass(camera, paneRect("left", R), 0, wx, PANE_LEFT, R.H);
    pass(camera, paneRect("right", R), 0, wx, PANE_RIGHT, R.H);
    if (state.split < 1) {
      fullCam.aspect = R.w / R.h;
      fullCam.updateProjectionMatrix();
      pass(fullCam, R, wx, R.w, fullLayers(), R.H);
    }
  }
  placePanes(R);
  if (state.callouts.length || $("leaders").childElementCount) drawCallouts();
}
function frame() { draw(); requestAnimationFrame(frame); }

// record mode: advance virtual time by one frame, let promise chains settle, draw once
window.__advance = async (ms) => {
  vnow += ms;
  for (let round = 0; round < 4; round++) {     // timers that schedule timers inside one frame
    const due = vtimers.filter((x) => x.t <= vnow);
    if (!due.length) break;
    for (const x of due) vtimers.splice(vtimers.indexOf(x), 1);
    due.sort((a, b) => a.t - b.t).forEach((x) => x.fn());
    await new Promise((r) => setTimeout(r, 0));
  }
  const ticks = [...vticks];
  vticks.clear();
  ticks.forEach((f) => f());
  await new Promise((r) => setTimeout(r, 0));   // continuations after tweens finish
  draw();
};

// what is on screen this frame, for record.py's per-frame checks
function probe() {
  const rect = (el) => { const b = el.getBoundingClientRect(); return [b.x, b.y, b.width, b.height]; };
  const sheet = stage.querySelector(".sheet");
  const b = stage.getBoundingClientRect(), R = viewRect();
  const split = state.split;
  const single = split === null || split < 1;
  return {
    step: state.step, pending: state.pending, split, hold: state.hold, xray: state.xray,
    // the front layer of the part writes depth (opaque) or has a depth prepass (fading)
    partDepth: !mat.part.transparent ? mat.part.depthWrite : mat.partDepth.visible || !mat.part.visible,
    viewport: [b.x + R.x, b.y + R.y, R.w, R.h], skip: sheet.offsetParent ? rect(sheet) : null,
    part: single && layer.part.children.length ? Math.max(mat.part.opacity, mat.partXray.opacity) : 0,
    expected: split !== null && layer.expected.children.length ? split : 0,
    gone: split !== null && layer.gone.children.length ? mat.goneDash.opacity * split : 0,
    tool: layer.tool.children.length ? mat.tool.opacity : 0,
    callouts: state.callouts.map((c) => c.html.replace(/<[^>]+>/g, "")),
  };
}

// --------------------------------------------------------------------------- boot
(async () => {
  const res = await fetch("data/trace.json");
  if (!res.ok) { $("caption").textContent = "No data yet. Run python demo/trace.py, then reload."; return; }
  state.trace = await res.json();
  resize();
  if (RECORD) draw(); else requestAnimationFrame(frame);
  const hash = Number((location.hash.match(/scene=(\d)/) || [])[1] || 1) - 1;
  await setScene(Math.max(0, Math.min(hash, state.trace.scenes.length - 1)));
  window.__demo = { state, show, setScene, play, stop, summaryIndex, toggleXray, probe };   // used by shoot.py and record.py
})();
