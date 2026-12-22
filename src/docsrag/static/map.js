// The 3D map: one sheet of paper per chunk, placed by meaning. See map.py for the positions.
import {
  BoxGeometry, BufferAttribute, BufferGeometry, CanvasTexture, Color, DirectionalLight, DynamicDrawUsage,
  HemisphereLight, IcosahedronGeometry, InstancedMesh, LineBasicMaterial, LineSegments, Matrix4,
  Mesh, MeshStandardMaterial, OrbitControls, PerspectiveCamera, Quaternion, Raycaster, SRGBColorSpace,
  Scene, Vector2, Vector3, WebGLRenderer,
} from "./three.min.js";

const SPREAD = 10; // the positions run from about -1 to 1
const SHEET = [0.17, 0.23, 0.014];
const STAGES = { idle: 0, found: 1, kept: 2, quoted: 3 };
const MOVE_MS = 700;
const OPEN_MS = 1500;

const ease = (t) => 1 - (1 - t) ** 3;
const clamp = (t) => Math.min(1, Math.max(0, t));

// A number from 0 to 1 that is always the same for the same sheet.
const scatter = (index, salt) => {
  const value = Math.sin(index * 127.1 + salt * 311.7) * 43758.5453;
  return value - Math.floor(value);
};

// Grey lines on white, so that a sheet up close looks like a page. The tint colors it.
function printedPage() {
  const page = document.createElement("canvas");
  [page.width, page.height] = [96, 128];
  const draw = page.getContext("2d");
  draw.fillStyle = "#fff";
  draw.fillRect(0, 0, 96, 128);
  draw.fillStyle = "#c4c9c6";
  draw.fillRect(12, 14, 46, 8);
  for (let line = 0; line < 8; line++) draw.fillRect(12, 34 + line * 10, line % 4 === 3 ? 44 : 72, 4);
  const texture = new CanvasTexture(page);
  texture.colorSpace = SRGBColorSpace;
  texture.anisotropy = 4;
  return texture;
}

/** Throws if the browser has no WebGL. */
export function createMap({ container, labels, points, onHover, onSelect }) {
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  const dark = matchMedia("(prefers-color-scheme: dark)");
  const renderer = new WebGLRenderer({ antialias: true, alpha: true });
  const canvas = renderer.domElement;
  canvas.setAttribute("aria-hidden", "true"); // the page lists the same results as text
  container.prepend(canvas);

  const scene = new Scene();
  const camera = new PerspectiveCamera(42, 1, 0.1, 300);
  const controls = new OrbitControls(camera, canvas);
  Object.assign(controls, { enableDamping: true, enablePan: false, minDistance: 3, maxDistance: 90 });
  const sky = new HemisphereLight(0xffffff, 0x9aa39e, 1.9);
  const sun = new DirectionalLight(0xffffff, 1.6);
  sun.position.set(4, 9, 6);
  scene.add(sky, sun);

  const homes = points.map((p) => new Vector3(...p.position).multiplyScalar(SPREAD));
  const tilts = points.map((_, i) => {
    const axis = new Vector3(scatter(i, 1) - 0.5, scatter(i, 2) - 0.5, scatter(i, 3) - 0.5);
    return new Quaternion().setFromAxisAngle(axis.normalize(), scatter(i, 4) * 1.6);
  });
  const indexOf = new Map(points.map((p, i) => [p.id, i]));
  const sheets = new InstancedMesh(
    new BoxGeometry(...SHEET), new MeshStandardMaterial({ map: printedPage(), roughness: 0.85 }), points.length);
  sheets.instanceMatrix.setUsage(DynamicDrawUsage);
  sheets.frustumCulled = false;
  scene.add(sheets);

  const marker = new Mesh(
    new IcosahedronGeometry(0.2, 1), new MeshStandardMaterial({ flatShading: true, roughness: 0.4 }));
  marker.visible = false;
  const links = new LineSegments(
    new BufferGeometry(), new LineBasicMaterial({ vertexColors: true, transparent: true }));
  links.frustumCulled = false;
  links.visible = false;
  scene.add(marker, links);

  // Each sheet moves from its last look to its next one.
  const size = { from: new Float32Array(points.length).fill(1), to: new Float32Array(points.length).fill(1) };
  const facing = { from: new Float32Array(points.length), to: new Float32Array(points.length) };
  const tint = { from: points.map(() => new Color()), to: points.map(() => new Color()) };
  const colors = {};
  let moveStarted = -Infinity;
  let openStarted = -Infinity; // the opening, when the pile of sheets comes apart
  let trace = null; // { question: Vector3, items: [{ index, kind, source, quoted }] }
  let stage = STAGES.idle;
  let hovered = -1;
  let selected = -1;
  let flight = null; // a camera move
  let queued = false;
  let sized = false;

  // Three.js cannot read light-dark(), so an element works the colors out first.
  function readColors() {
    const probe = container.appendChild(document.createElement("i"));
    for (const name of ["paper", "paper-far", "accent", "text", "meaning", "keyword", "both"]) {
      probe.style.color = `var(--map-${name})`;
      colors[name] = new Color(getComputedStyle(probe).color);
    }
    probe.remove();
    sky.groundColor.set(dark.matches ? 0x3c4643 : 0xd5dad6);
    sky.intensity = dark.matches ? 1.9 : 2.6;
    marker.material.color.copy(colors.text);
  }

  const isShown = (item) => stage < STAGES.kept || (stage === STAGES.kept ? item.source : item.quoted);

  function restyle(animate = true) {
    const now = performance.now();
    const t = ease(clamp((now - moveStarted) / MOVE_MS));
    for (let i = 0; i < points.length; i++) {
      size.from[i] += (size.to[i] - size.from[i]) * t;
      facing.from[i] += (facing.to[i] - facing.from[i]) * t;
      tint.from[i].lerp(tint.to[i], t);
      size.to[i] = trace ? 0.45 : 1;
      facing.to[i] = 0;
      tint.to[i].copy(trace ? colors["paper-far"] : colors.paper);
    }
    for (const item of trace?.items ?? []) {
      if (!isShown(item)) continue;
      size.to[item.index] = stage === STAGES.kept || stage === STAGES.quoted ? 3 : 1.7;
      facing.to[item.index] = 1;
      tint.to[item.index].copy(colors[item.kind]);
    }
    if (selected >= 0) {
      size.to[selected] = Math.max(size.to[selected], 2.6);
      facing.to[selected] = 1;
      if (!trace?.items.some((item) => item.index === selected && isShown(item)))
        tint.to[selected].copy(colors.accent);
    }
    moveStarted = animate && !still.matches ? now : -Infinity;
    drawLinks();
    request();
  }

  function drawLinks() {
    const shown = trace && stage > STAGES.idle ? trace.items.filter(isShown) : [];
    links.visible = shown.length > 0;
    marker.visible = Boolean(trace);
    if (!shown.length) return;
    const place = new Float32Array(shown.length * 6);
    const color = new Float32Array(shown.length * 6);
    shown.forEach((item, n) => {
      trace.question.toArray(place, n * 6);
      homes[item.index].toArray(place, n * 6 + 3);
      colors[item.kind].toArray(color, n * 6);
      colors[item.kind].toArray(color, n * 6 + 3);
    });
    links.geometry.dispose();
    links.geometry = new BufferGeometry();
    links.geometry.setAttribute("position", new BufferAttribute(place, 3));
    links.geometry.setAttribute("color", new BufferAttribute(color, 3));
  }

  // Labels are normal page text, moved to where the 3D point is on the screen.
  function addLabel(text, className, at) {
    const node = labels.appendChild(document.createElement("span"));
    node.textContent = text;
    node.className = className;
    return { node, at };
  }

  // The top folders name the areas of the map.
  const areas = new Map();
  points.forEach((p, i) => {
    const area = p.document.includes("/") ? p.document.split("/")[0] : null;
    if (area) areas.set(area, [...(areas.get(area) ?? []), i]);
  });
  const areaLabels = areas.size < 2 ? [] : [...areas].map(([name, members]) => {
    const middle = members.reduce((sum, i) => sum.add(homes[i]), new Vector3());
    const text = name.replaceAll("-", " ");
    return addLabel(
      text[0].toUpperCase() + text.slice(1), "area", middle.multiplyScalar(1.3 / members.length));
  });
  let resultLabels = [];

  const spot = new Vector3();
  function placeLabel({ node, at, lift = 0 }, width, height, visible, taken = null) {
    spot.copy(at).project(camera);
    const inside = visible && spot.z < 1 && Math.abs(spot.x) < 1 && Math.abs(spot.y) < 1;
    node.style.visibility = inside ? "visible" : "hidden";
    if (!inside) return;
    const x = ((spot.x + 1) / 2) * width;
    let y = ((1 - spot.y) / 2) * height - lift;
    if (taken) {
      // Labels that would cover each other are stacked instead.
      const reach = node.offsetWidth / 2;
      const near = taken.filter((other) => Math.abs(other.x - x) < other.reach + reach + 4);
      while (near.some((other) => Math.abs(other.y - y) < 24)) y -= 4;
      taken.push({ x, y, reach });
    }
    node.style.transform = `translate(${x}px, ${y}px) translate(-50%, -50%)`;
  }

  const matrix = new Matrix4();
  const at = new Vector3();
  const turn = new Quaternion();
  const scale = new Vector3();
  const shade = new Color();
  const flat = new Quaternion().setFromAxisAngle(new Vector3(1, 0, 0), -Math.PI / 2);

  function drawSheets(now) {
    const moved = clamp((now - moveStarted) / MOVE_MS);
    const opened = clamp((now - openStarted) / OPEN_MS);
    const t = ease(moved);
    for (let i = 0; i < points.length; i++) {
      const height = i / points.length; // in the pile, which comes apart from the top
      const own = ease(clamp(opened * 1.7 - (1 - height) * 0.7));
      at.set(0, (height - 0.5) * 3, 0).lerp(homes[i], own);
      turn.copy(flat).slerp(tilts[i], own);
      turn.slerp(camera.quaternion, facing.from[i] + (facing.to[i] - facing.from[i]) * t);
      const grown = size.from[i] + (size.to[i] - size.from[i]) * t;
      scale.setScalar(grown * (4 - 3 * own) * (i === hovered ? 1.35 : 1));
      sheets.setMatrixAt(i, matrix.compose(at, turn, scale));
      shade.copy(tint.from[i]).lerp(tint.to[i], t);
      if (i === hovered) shade.lerp(colors.accent, 0.6);
      sheets.setColorAt(i, shade);
    }
    sheets.instanceMatrix.needsUpdate = true;
    sheets.instanceColor.needsUpdate = true;
    sheets.boundingSphere = null; // worked out again, so that moved sheets can be pointed at
    links.material.opacity = 0.75 * t;
    return moved < 1 || opened < 1;
  }

  function frame(now) {
    queued = false;
    let busy = false;
    if (flight) {
      const t = clamp((now - flight.started) / flight.duration);
      camera.position.lerpVectors(flight.from, flight.to, ease(t));
      controls.target.lerpVectors(flight.targetFrom, flight.targetTo, ease(t));
      if (t === 1) flight = null;
      busy = true;
    }
    busy = controls.update() || busy;
    busy = drawSheets(now) || busy;
    renderer.render(scene, camera);
    const { clientWidth: width, clientHeight: height } = container;
    const settled = now - openStarted > OPEN_MS - 200;
    for (const label of areaLabels) placeLabel(label, width, height, !trace && settled);
    const taken = [];
    for (const label of resultLabels) placeLabel(label, width, height, label.shown(), taken);
    if (busy) request();
  }

  // Nothing is drawn while nothing changes.
  function request() {
    if (queued || !sized) return;
    queued = true;
    requestAnimationFrame(frame);
  }

  function fly(target, distance) {
    const away = camera.position.clone().sub(controls.target).normalize();
    flight = {
      from: camera.position.clone(),
      to: target.clone().addScaledVector(away, distance),
      targetFrom: controls.target.clone(),
      targetTo: target.clone(),
      started: performance.now(),
      duration: still.matches ? 1 : 900,
    };
    request();
  }

  // Far enough away to see everything, also in a tall narrow window.
  const overview = () => 30 / Math.min(1, camera.aspect * 0.95);

  function resize() {
    const { clientWidth: width, clientHeight: height } = container;
    if (!width || !height) return;
    renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    if (!sized) camera.position.set(0.55, 0.35, 1).normalize().multiplyScalar(overview());
    sized = true;
    request();
  }

  const ray = new Raycaster();
  const pointer = new Vector2();
  function sheetAt(event) {
    const box = canvas.getBoundingClientRect();
    pointer.x = ((event.clientX - box.left) / box.width) * 2 - 1;
    pointer.y = 1 - ((event.clientY - box.top) / box.height) * 2;
    ray.setFromCamera(pointer, camera);
    return ray.intersectObject(sheets)[0]?.instanceId ?? -1;
  }
  function hover(index, event) {
    canvas.style.cursor = index >= 0 ? "pointer" : "grab";
    if (index !== hovered) {
      hovered = index;
      request();
    }
    onHover(points[index] ?? null, event);
  }
  let pressed = null;
  canvas.addEventListener("pointerdown", (event) => { pressed = [event.clientX, event.clientY]; });
  canvas.addEventListener("pointermove", (event) => {
    if (event.buttons || event.pointerType === "touch") hover(-1);
    else hover(sheetAt(event), event);
  });
  canvas.addEventListener("pointerleave", () => hover(-1));
  canvas.addEventListener("pointerup", (event) => {
    if (!pressed || Math.hypot(event.clientX - pressed[0], event.clientY - pressed[1]) > 5) return;
    const index = sheetAt(event);
    if (index !== -1 || selected !== -1) onSelect(points[index] ?? null);
  });

  controls.addEventListener("start", () => { flight = null; });
  controls.addEventListener("change", request);
  new ResizeObserver(resize).observe(container);
  dark.addEventListener("change", () => {
    readColors();
    restyle(false);
  });

  readColors();
  resize();
  restyle(false);
  if (!still.matches) openStarted = performance.now();

  function clear() {
    for (const { node } of resultLabels) node.remove();
    resultLabels = [];
    trace = null;
    stage = STAGES.idle;
    selected = -1;
    restyle();
  }

  return {
    clear,

    /** Show a search. Candidates are { id, kind, source, quoted }; source is its number or null. */
    show(question, candidates) {
      clear();
      const items = candidates
        .filter((c) => indexOf.has(c.id))
        .map((c) => ({ ...c, index: indexOf.get(c.id) }));
      trace = { question: new Vector3(...question).multiplyScalar(SPREAD), items };
      marker.position.copy(trace.question);
      resultLabels = [
        { ...addLabel("Your question", "question", trace.question), lift: 28, shown: () => true },
        ...items.filter((item) => item.source).map((item) => ({
          ...addLabel(item.source, "number", homes[item.index]),
          lift: 34,
          shown: () => stage >= STAGES.kept && isShown(item),
        })),
      ];
    },

    setStage(name) {
      stage = STAGES[name];
      restyle();
      const seen = [trace.question, ...trace.items.filter(isShown).map((item) => homes[item.index])];
      const middle = seen.reduce((sum, p) => sum.add(p), new Vector3()).divideScalar(seen.length);
      const reach = Math.max(...seen.map((p) => p.distanceTo(middle)));
      fly(middle, Math.max(9, reach * 3.1) / Math.min(1, camera.aspect));
    },

    select(id) {
      selected = indexOf.get(id) ?? -1;
      restyle();
    },

    reset: () => fly(new Vector3(), overview()),
  };
}
