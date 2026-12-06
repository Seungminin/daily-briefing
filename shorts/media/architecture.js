import { BoxGeometry, Color, Group, Matrix4, OrthographicCamera, Vector3 } from './three.module.js';

const platforms = new BoxGeometry(1.32, 0.17, 1.18);
const blocks = new BoxGeometry(0.82, 0.87, 0.82);
const trays = new BoxGeometry(0.94, 0.16, 0.76);
const prism = new BoxGeometry(0.60, 1.16, 0.66);
const screenPanel = new BoxGeometry(0.92, 0.74, 0.24);
const faces = [
  [0, 1, 2, 3, '#326177'], [4, 5, 6, 7, '#315268'],
  [8, 9, 10, 11, '#619a9d'], [12, 13, 14, 15, '#24485e'],
  [16, 17, 18, 19, '#437887'], [20, 21, 22, 23, '#2d5b71'],
];
const camera = new OrthographicCamera(-4.45, 4.45, 3.17, -3.17, 0.01, 100);
camera.position.set(0, 6.1, 9.6);
camera.lookAt(0, 0, 0);
camera.updateMatrixWorld();

function canvasPoint(vector, width, height) {
  vector.project(camera);
  return [(vector.x + 1) * width / 2, (1 - vector.y) * height / 2, vector.z];
}

function polygon(context, points, fill, stroke) {
  context.beginPath();
  context.moveTo(points[0][0], points[0][1]);
  for (const [x, y] of points.slice(1)) context.lineTo(x, y);
  context.closePath();
  context.fillStyle = fill;
  context.fill();
  context.strokeStyle = stroke;
  context.stroke();
}

export function buildArchitecture(canvas, labels) {
  const { width, height } = canvas;
  const context = canvas.getContext('2d');
  const projection = new Vector3();
  const matrix = new Matrix4();
  let stations = [];
  let accent = '#9ef6d2';
  let plan;
  let links = [];
  let surfaceTones = [];
  let edgeTags = [];
  let positionedTags = false;

  function screen(x, y, z) {
    return canvasPoint(projection.set(x, y, z), width, height);
  }

  function edgeCurve(from, to) {
    const start = stations[from];
    const end = stations[to];
    const a = screen(start.x, 0, start.z);
    const b = screen(end.x, 0, end.z);
    const dx = b[0] - a[0];
    const dy = b[1] - a[1];
    const bend = plan && links.some((link) => link.from === to && link.to === from) ? 95 / Math.hypot(dx, dy) : 0;
    return [a, [(a[0] + b[0]) / 2 - dy * bend, (a[1] + b[1]) / 2 + dx * bend], b];
  }

  function curvePoint([start, middle, end], phase) {
    const remainder = 1 - phase;
    return [0, 1].map((axis) => remainder ** 2 * start[axis] + 2 * remainder * phase * middle[axis] + phase ** 2 * end[axis]);
  }

  function placeEdgeTags() {
    const origin = labels.getBoundingClientRect();
    const occupied = stations.map(({ label }) => {
      const box = label.getBoundingClientRect();
      return [box.left - origin.left, box.top - origin.top, box.right - origin.left, box.bottom - origin.top];
    });
    const offsets = [0, -32, 32, -64, 64, -96, 96].flatMap((dy) =>
      [0, -30, 30, -60, 60, -90, 90].map((dx) => [dx, dy]));
    offsets.sort(([ax, ay], [bx, by]) => Math.hypot(ax, ay) - Math.hypot(bx, by));
    for (const { tag, x, y } of edgeTags) {
      const half = tag.offsetWidth / 2;
      const tagHeight = tag.offsetHeight;
      for (const [dx, dy] of offsets) {
        const xCenter = x + dx;
        const yBottom = y + dy;
        const candidate = [xCenter - half, yBottom - tagHeight, xCenter + half, yBottom];
        const [left, top, right, bottom] = candidate;
        if (left < 8 || right > width - 8 || top < 8 || bottom > height - 8) continue;
        if (occupied.some(([l, t, r, b]) => left < r + 8 && right > l - 8 && top < b + 8 && bottom > t - 8)) continue;
        tag.style.left = `${xCenter}px`;
        tag.style.top = `${yBottom}px`;
        occupied.push(candidate);
        break;
      }
    }
    positionedTags = true;
  }

  function replace(names, color, kind, visualPlan) {
    labels.replaceChildren();
    accent = color;
    plan = visualPlan;
    edgeTags = [];
    positionedTags = false;
    const nodes = names.slice(0, plan ? 6 : 5);
    const gap = plan && nodes.length === 6 ? 1.24 : nodes.length > 3 ? 1.55 : 2.25;
    links = plan ? plan.links : nodes.slice(1).map((_, index) => ({ from: index, to: index + 1 }));
    if (plan) {
      const working = new Color(plan.palette.secondary);
      const accentTone = new Color(plan.palette.accent);
      surfaceTones = [0.28, 0.13, 0.62, 0.10, 0.43, 0.23].map((amount) =>
        `#${working.clone().lerp(accentTone, amount).getHexString()}`);
    }
    stations = nodes.map((name, index) => {
      const x = (index - (nodes.length - 1) / 2) * gap;
      const backRow = (index + Number(kind === 'results')) % 2;
      const z = nodes.length === 1 ? 0 : backRow ? -1.45 : 1.03;
      const group = new Group();
      group.position.set(x, 0, z);
      const label = document.createElement('span');
      label.className = 'node-label';
      if (nodes.length > 3) label.classList.add('node-label-compact');
      label.textContent = name;
      if (plan) {
        label.classList.add('mechanism-node');
        const detail = plan.nodes[index].detail;
        if (detail) {
          const annotation = document.createElement('small');
          annotation.textContent = detail;
          label.append(annotation);
        }
      }
      const [left, top] = screen(x, -0.13, z + 0.65);
      label.style.left = `${Math.max(98, Math.min(width - 98, left))}px`;
      label.style.top = `${top + 10}px`;
      labels.append(label);
      const hasOutput = plan && links.some((link) => link.from === index);
      const hasInput = plan && links.some((link) => link.to === index);
      const pieces = !plan ? null : hasInput && hasOutput ? [[prism, 0.73]]
        : hasOutput ? [[trays, 0.35], [trays, 0.59], [trays, 0.83]] : [[screenPanel, 0.68]];
      return { x, z, group, label, pieces };
    });
    if (plan) {
      for (const link of links) {
        if (!link.label || !stations[link.from] || !stations[link.to]) continue;
        const [left, top] = curvePoint(edgeCurve(link.from, link.to), 0.5);
        const tag = document.createElement('span');
        tag.className = 'mechanism-edge-label';
        tag.textContent = link.label;
        tag.style.left = `${left}px`;
        tag.style.top = `${top - 10}px`;
        labels.append(tag);
        edgeTags.push({ tag, x: left, y: top - 10 });
      }
    }
  }

  function draw(time, cue, states) {
    if (edgeTags.length && !positionedTags && document.fonts.status === 'loaded') placeEdgeTags();
    context.clearRect(0, 0, width, height);
    context.lineJoin = 'round';
    context.lineCap = 'round';
    const surfaces = [];
    const active = cue === undefined ? Math.floor(time / 0.75) % stations.length : Math.min(stations.length - 1, cue);

    for (const { from, to } of links) {
      const start = stations[from];
      const end = stations[to];
      if (!start || !end) continue;
      const curve = edgeCurve(from, to);
      const [p0, middle, p1] = curve;
      const currentLink = plan ? Boolean(states?.[from]?.focus || states?.[to]?.focus) : true;
      context.beginPath();
      context.moveTo(p0[0], p0[1]);
      if (plan) context.quadraticCurveTo(middle[0], middle[1], p1[0], p1[1]);
      else context.lineTo(p1[0], p1[1]);
      context.lineWidth = 4;
      context.strokeStyle = plan ? surfaceTones[2] : '#6c9fae';
      context.stroke();
      const trace = Math.max(states?.[from]?.trace ?? 0, states?.[to]?.trace ?? 0);
      if (plan && trace > 0) {
        const [x, y] = curvePoint(curve, trace);
        context.beginPath();
        context.moveTo(p0[0], p0[1]);
        context.quadraticCurveTo(p0[0] + (middle[0] - p0[0]) * trace,
          p0[1] + (middle[1] - p0[1]) * trace, x, y);
        context.strokeStyle = accent;
        context.stroke();
      }
      if (plan) {
        const [tipX, tipY] = curvePoint(curve, 0.71);
        const [tailX, tailY] = curvePoint(curve, 0.68);
        const angle = Math.atan2(tipY - tailY, tipX - tailX);
        context.beginPath();
        context.moveTo(tipX - 14 * Math.cos(angle - 0.48), tipY - 14 * Math.sin(angle - 0.48));
        context.lineTo(tipX, tipY);
        context.lineTo(tipX - 14 * Math.cos(angle + 0.48), tipY - 14 * Math.sin(angle + 0.48));
        context.strokeStyle = currentLink && trace >= 0.71 ? accent : surfaceTones[2];
        context.stroke();
        continue;
      }
      const phase = (time * 0.65 + to * 0.23) % 1;
      const x = p0[0] + (p1[0] - p0[0]) * phase;
      const y = p0[1] + (p1[1] - p0[1]) * phase;
      context.beginPath();
      context.arc(x, y, 6, 0, Math.PI * 2);
      context.fillStyle = accent;
      context.fill();
    }

    stations.forEach(({ group, x, z, label, pieces }, index) => {
      const emphasis = plan ? Boolean(states?.[index]?.focus) : index === active;
      const entry = states?.[index]?.entry ?? 1;
      const bob = plan ? -(1 - entry) * 0.16 : Math.sin(time * 2.6 + index * 0.8) * 0.1;
      if (plan) {
        label.classList.toggle('mechanism-active', emphasis);
        label.style.opacity = String(0.28 + 0.72 * entry);
      }
      group.rotation.y = plan ? 0.34 + (1 - entry) * 0.17 : 0.34 + Math.sin(time * 1.15 + index * 0.55) * 0.15;
      group.position.set(x, 0, z);
      group.updateMatrixWorld();
      const layers = pieces ? [[platforms, 0.01], ...pieces.map(([geometry, height]) => [geometry, height + bob])]
        : [[platforms, 0.01], [blocks, 0.72 + bob]];
      for (const [geometry, offset] of layers) {
        matrix.makeTranslation(0, offset, 0).premultiply(group.matrixWorld);
        const coordinates = geometry.getAttribute('position');
        const vertices = Array.from({ length: coordinates.count }, (_, vertex) => {
          projection.fromBufferAttribute(coordinates, vertex).applyMatrix4(matrix);
          return canvasPoint(projection, width, height);
        });
        for (const [a, b, c, d, tone] of faces) {
          const points = [vertices[a], vertices[b], vertices[d], vertices[c]];
          const depth = points.reduce((sum, point) => sum + point[2], 0) / 4;
          const faceTone = plan ? surfaceTones[a / 4] : tone;
          const fill = emphasis && geometry !== platforms && a === 8 ? accent : faceTone;
          surfaces.push({ points, depth, fill, stroke: emphasis ? accent : plan ? surfaceTones[2] : '#73a2af', entry });
        }
      }
    });

    context.lineWidth = 2;
    surfaces.sort((a, b) => b.depth - a.depth);
    for (const { points, fill, stroke, entry } of surfaces) {
      context.globalAlpha = 0.28 + 0.72 * entry;
      polygon(context, points, fill, stroke);
    }
    context.globalAlpha = 1;
  }

  return { replace, draw };
}
