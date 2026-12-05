import { BoxGeometry, Group, Matrix4, OrthographicCamera, Vector3 } from './three.module.js';

const platforms = new BoxGeometry(1.32, 0.17, 1.18);
const blocks = new BoxGeometry(0.82, 0.87, 0.82);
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

  function screen(x, y, z) {
    return canvasPoint(projection.set(x, y, z), width, height);
  }

  function replace(names, color, kind) {
    labels.replaceChildren();
    accent = color;
    const nodes = names.slice(0, 5);
    const gap = nodes.length > 3 ? 1.55 : 2.25;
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
      const [left, top] = screen(x, -0.13, z + 0.65);
      label.style.left = `${Math.max(98, Math.min(width - 98, left))}px`;
      label.style.top = `${top + 10}px`;
      labels.append(label);
      return { x, z, group };
    });
  }

  function draw(time, cue) {
    context.clearRect(0, 0, width, height);
    context.lineJoin = 'round';
    context.lineCap = 'round';
    const surfaces = [];
    const active = cue === undefined ? Math.floor(time / 0.75) % stations.length : Math.min(stations.length - 1, cue);

    for (let index = 1; index < stations.length; index += 1) {
      const start = stations[index - 1];
      const end = stations[index];
      const p0 = screen(start.x, 0, start.z);
      const p1 = screen(end.x, 0, end.z);
      context.beginPath();
      context.moveTo(p0[0], p0[1]);
      context.lineTo(p1[0], p1[1]);
      context.lineWidth = 4;
      context.strokeStyle = '#6c9fae';
      context.stroke();
      const phase = (time * 0.65 + index * 0.23) % 1;
      const x = p0[0] + (p1[0] - p0[0]) * phase;
      const y = p0[1] + (p1[1] - p0[1]) * phase;
      context.beginPath();
      context.arc(x, y, 6, 0, Math.PI * 2);
      context.fillStyle = accent;
      context.fill();
    }

    stations.forEach(({ group, x, z }, index) => {
      const emphasis = index === active;
      const bob = Math.sin(time * 2.6 + index * 0.8) * 0.1;
      group.rotation.y = 0.34 + Math.sin(time * 1.15 + index * 0.55) * 0.15;
      group.position.set(x, 0, z);
      group.updateMatrixWorld();
      for (const [geometry, offset] of [[platforms, 0.01], [blocks, 0.72 + bob]]) {
        matrix.makeTranslation(0, offset, 0).premultiply(group.matrixWorld);
        const coordinates = geometry.getAttribute('position');
        const vertices = Array.from({ length: coordinates.count }, (_, vertex) => {
          projection.fromBufferAttribute(coordinates, vertex).applyMatrix4(matrix);
          return canvasPoint(projection, width, height);
        });
        for (const [a, b, c, d, tone] of faces) {
          const points = [vertices[a], vertices[b], vertices[d], vertices[c]];
          const depth = points.reduce((sum, point) => sum + point[2], 0) / 4;
          const fill = emphasis && geometry === blocks && a === 8 ? accent : tone;
          surfaces.push({ points, depth, fill, stroke: emphasis ? accent : '#73a2af' });
        }
      }
    });

    context.lineWidth = 2;
    surfaces.sort((a, b) => b.depth - a.depth);
    for (const { points, fill, stroke } of surfaces) polygon(context, points, fill, stroke);
  }

  return { replace, draw };
}
