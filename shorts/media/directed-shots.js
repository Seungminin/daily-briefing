import * as THREE from './three.module.js';

const paletteTone = {
  ink: 'var(--shot-ink)', accent: 'var(--shot-accent)', secondary: 'var(--shot-secondary)', surface: 'var(--shot-surface)',
};
const ease = (t) => { const p = Math.max(0, Math.min(1, t)); return p * p * (3 - 2 * p); };
const blend = (a, b, t) => a.map((value, index) => value + (b[index] - value) * t);
const rgb = (value) => value.match(/\w\w/g).map((pair) => parseInt(pair, 16));
const svgNS = 'http://www.w3.org/2000/svg';
function luminance(hex) {
  return rgb(hex).reduce((sum, channel, index) => {
    const x = channel / 255;
    return sum + [0.2126, 0.7152, 0.0722][index] * (x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4);
  }, 0);
}

function html(tag, name, content) {
  const element = document.createElement(tag);
  element.className = name;
  if (content) element.textContent = content;
  return element;
}

function volumeStage(canvas) {
  const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true });
  renderer.setSize(720, 1280, false);
  const scene = new THREE.Scene();
  const camera = new THREE.OrthographicCamera(0, 108, 0, -192, 0.1, 100);
  camera.position.z = 70;
  scene.add(new THREE.HemisphereLight(0xffffff, 0x7989a6, 2.4));
  const light = new THREE.DirectionalLight(0xffffff, 2.0);
  light.position.set(-40, 30, 80);
  scene.add(light);
  const geometry = new THREE.BoxGeometry(1, 1, 1);
  const objects = new THREE.Group();
  scene.add(objects);
  return {
    reset() {
      for (const object of objects.children) {
        for (const part of object.children) part.material.dispose();
      }
      objects.clear();
    },
    add(shape, color) {
      const object = new THREE.Group();
      const layers = shape === 'stack' ? 4 : 1;
      for (let i = 0; i < layers; i += 1) {
        const part = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({
          color, transparent: true, roughness: 0.68,
        }));
        part.scale.y = 0.74 / layers;
        part.position.y = (i - (layers - 1) / 2) / layers;
        object.add(part);
      }
      objects.add(object);
      return object;
    },
    place(object, pose, movement) {
      const [x, y, w, h, alpha] = pose;
      object.visible = alpha > 0.1;
      object.position.set((x + w / 2) * 1.08, -(y + h * 0.42) * 1.92, 0);
      object.scale.set(w * 0.76, h * 1.19, Math.min(w, h) * 0.57);
      object.rotation.set(0.28, -0.44 + 0.35 * movement, 0.04);
      for (const part of object.children) part.material.opacity = alpha / 100;
    },
    draw() { renderer.render(scene, camera); },
  };
}

export function createDirectedShots(story, root) {
  root.classList.add('directed-style');
  const layer = html('div', 'shot-objects');
  const canvas = html('canvas', 'shot-volumes');
  const badge = html('span', 'shot-disclosure');
  const credit = html('span', 'shot-credit');
  const photo = document.getElementById('planned-image');
  root.prepend(canvas, layer, badge, credit);
  const palette = story.visual_plan.palette;
  let volumes;
  let objects = [];
  let active;
  let imageReady = Promise.resolve();

  function setShot(scene) {
    active = scene;
    const spec = scene.direction;
    const background = palette[spec?.background ?? 'background'];
    const media = scene.asset;
    const bright = luminance(background) > 0.36;
    const ink = bright ? '#101b31' : '#f6f9ff';
    const color = (tone) => tone === 'ink' ? ink : palette[tone];
    root.style.setProperty('--shot-bg', background);
    root.style.setProperty('--shot-ink', ink);
    root.style.setProperty('--shot-accent', palette.accent);
    root.style.setProperty('--shot-secondary', palette.secondary);
    root.style.setProperty('--shot-surface', palette.surface);
    root.style.setProperty('--shot-caption-y', `${spec?.caption_y ?? 77}%`);
    root.style.setProperty('--shot-focus', `${spec?.stock_focus_x ?? 50}%`);
    root.dataset.shotMedia = media?.kind ?? 'none';
    root.dataset.shotFull = String(Boolean(media && scene.visual.framing === 'full_bleed'));
    photo.hidden = media?.kind !== 'image';
    imageReady = Promise.resolve();
    if (!photo.hidden) {
      photo.src = media.path;
      imageReady = photo.decode().catch(() => {
        if (active === scene) {
          photo.hidden = true;
          root.dataset.shotMedia = 'none';
          root.dataset.shotFull = 'false';
          credit.textContent = '';
        }
      });
    }
    credit.textContent = media ? `자료 화면 · ${media.credit}` : '';
    badge.textContent = scene.kind === 'application' ? 'AI 활용 가설' : '';
    layer.replaceChildren();
    if (volumes) {
      volumes.reset();
      volumes.draw();
    }
    if (!spec) {
      const node = html('div', 'shot-source');
      node.append(html('strong', '', '논문 원문'), html('span', '', scene.visual_nodes[0]), html('small', '', story.source));
      layer.append(node);
    }
    const last = story.scenes[story.scenes.indexOf(scene) - 1]?.direction;
    const bars = (spec?.objects ?? []).filter((prop) => prop.shape === 'bar');
    const maxBar = Math.max(0.001, ...bars.map((bar) => scene.metrics[bar.metric].value));
    canvas.hidden = !spec?.objects.some((prop) => ['stack', 'cube'].includes(prop.shape));
    if (!canvas.hidden && !volumes) volumes = volumeStage(canvas);
    objects = (spec?.objects ?? []).map((prop) => {
      const node = html('div', `shot-object shot-${prop.shape}`);
      node.style.setProperty('--prop-tone', paletteTone[prop.tone]);
      node.style.setProperty('--prop-ink', luminance(color(prop.tone)) > 0.36 ? '#101b31' : '#f6f9ff');
      const metric = scene.metrics[prop.metric];
      if (prop.shape === 'bar') {
        const track = html('div', 'shot-bar-track');
        const fill = html('i', 'shot-bar-fill');
        fill.style.width = `${metric.value / maxBar * 100}%`;
        track.append(fill);
        node.append(html('span', '', `${metric.label} · ${metric.value} ${metric.unit}`), track);
      } else if (prop.shape === 'trace') {
        const svg = document.createElementNS(svgNS, 'svg');
        const trace = document.createElementNS(svgNS, 'polyline');
        svg.setAttribute('viewBox', '0 0 100 100');
        svg.setAttribute('preserveAspectRatio', 'none');
        trace.setAttribute('points', prop.points.map((point) => point.join(',')).join(' '));
        svg.append(trace);
        node.append(svg);
        if (prop.label) node.append(html('span', '', prop.label));
      } else if (prop.shape === 'metric') {
        node.append(html('small', '', metric.label), html('strong', '', `${metric.value}`), html('span', '', metric.unit));
      } else if (prop.label) {
        node.append(html('span', '', prop.label));
      }
      layer.append(node);
      const previous = spec.transition === 'carry' ? last?.objects.find(
        (entry) => entry.id === prop.id && entry.shape === prop.shape) : undefined;
      const model = ['stack', 'cube'].includes(prop.shape) ? volumes.add(prop.shape, color(prop.tone)) : undefined;
      return { prop, node, previous, model };
    });
  }

  function draw(time, scene) {
    if (scene !== active) setShot(scene);
    const elapsed = time - scene.start;
    for (const { prop, node, model, previous } of objects) {
      const cue = scene.cues[prop.cue];
      const start = prop.cue === 0 ? scene.start : cue.start;
      const span = Math.min(1.15, Math.max(0.35, (cue.end - cue.start) * 0.72));
      const progress = ease((time - start) / span);
      let pose = blend(prop.from, prop.to, progress);
      if (previous && elapsed < 0.52) pose = blend(previous.to, pose, ease(elapsed / 0.52));
      const [x, y, w, h, alpha] = pose;
      Object.assign(node.style, { left: `${x}%`, top: `${y}%`, width: `${w}%`, height: `${h}%`, opacity: alpha / 100 });
      node.style.setProperty('--prop-height', `${h * 19.2}px`);
      if (prop.shape === 'metric') {
        const digits = String(scene.metrics[prop.metric].value).length;
        node.style.setProperty('--metric-size', `${w * 10.8 / (0.65 * digits)}px`);
      }
      if (prop.shape === 'trace') {
        const drawn = previous || prop.from[-1] === 100 ? 1 : Math.max(0.02, progress);
        node.style.setProperty('--trace-clip', `${(1 - drawn) * 100}%`);
      }
      if (model) volumes.place(model, pose, progress);
    }
    if (!canvas.hidden) volumes.draw();
  }
  return { draw, imageReady: () => imageReady };
}
