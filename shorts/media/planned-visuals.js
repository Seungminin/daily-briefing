const CANDIDATE_LIGHT = '#f9f8ff';
const CANDIDATE_DARK = '#10121d';
const PANEL_WIDTH = 794;
const PANEL_HEIGHT = 466;

function element(tag, className, text) {
  const result = document.createElement(tag);
  result.className = className;
  if (text) result.textContent = text;
  return result;
}

function luminance(hex) {
  const channels = hex.match(/[a-f\d]{2}/gi).map((value) => Number.parseInt(value, 16) / 255);
  return channels.map((value) => value < 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4)
    .reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0);
}

function contrast(first, second) {
  const a = luminance(first);
  const b = luminance(second);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

function ink(background) {
  return contrast(background, CANDIDATE_LIGHT) > contrast(background, CANDIDATE_DARK) ? CANDIDATE_LIGHT : CANDIDATE_DARK;
}

function applyDirection(root, plan) {
  const { background, surface, accent, secondary } = plan.palette;
  root.classList.add('planned-style');
  root.dataset.titleLayout = plan.title_layout;
  const properties = {
    '--paper-bg': background, '--paper-surface': surface, '--paper-accent': accent, '--paper-secondary': secondary,
    '--paper-ink': ink(background), '--surface-ink': ink(surface), '--accent-ink': ink(accent),
    '--accent-text': contrast(accent, background) >= 4.5 ? accent : ink(background),
    '--surface-accent': contrast(accent, surface) >= 4.5 ? accent : ink(surface),
  };
  for (const [name, value] of Object.entries(properties)) root.style.setProperty(name, value);
}

function step(node, index) {
  node.dataset.visualStep = String(index);
  return node;
}

function makeNode(data, index, className = '') {
  const node = step(element('div', `planned-node ${className}`), index);
  node.append(element('strong', 'planned-node-label', data.label));
  if (data.detail) node.append(element('div', 'planned-node-detail', data.detail));
  return node;
}

function nodePositions(count) {
  if (count === 1) return [[0.5, 0.5]];
  if (count < 4) return Array.from({ length: count }, (_, index) => [(index + 0.5) / count, 0.5]);
  const perRow = Math.ceil(count / 2);
  return Array.from({ length: count }, (_, index) => {
    if (index < perRow) return [(index + 0.5) / perRow, 0.24];
    const bottom = count - perRow;
    return [(bottom - (index - perRow) - 0.5) / bottom, 0.76];
  });
}

function flow(nodes, links) {
  const surface = element('div', 'planned-network');
  const positions = nodePositions(nodes.length);
  const nodeHalfWidth = nodes.length > 2 ? 100 : 117;
  const nodeHalfHeight = 53;
  for (const link of links) {
    const [ax, ay] = positions[link.from];
    const [bx, by] = positions[link.to];
    const dx = (bx - ax) * PANEL_WIDTH;
    const dy = (by - ay) * PANEL_HEIGHT;
    const fraction = Math.min(nodeHalfWidth / Math.abs(dx), nodeHalfHeight / Math.abs(dy));
    const span = Math.hypot(dx, dy) * (1 - 2 * fraction);
    if (span <= 0) continue;
    const edge = step(element('div', 'network-edge'), link.to);
    edge.style.left = `${ax * PANEL_WIDTH + dx * fraction}px`;
    edge.style.top = `${ay * PANEL_HEIGHT + dy * fraction}px`;
    edge.style.width = `${span}px`;
    edge.style.transform = `rotate(${Math.atan2(dy, dx)}rad)`;
    surface.append(edge);
    if (link.label) {
      const tag = step(element('span', 'network-edge-label', link.label), link.to);
      tag.style.left = `${(ax + bx) / 2 * 100}%`;
      tag.style.top = `${(ay + by) / 2 * 100}%`;
      surface.append(tag);
    }
  }
  nodes.forEach((data, index) => {
    const node = makeNode(data, index, 'network-node');
    const [x, y] = positions[index];
    node.style.left = `${x * 100}%`;
    node.style.top = `${y * 100}%`;
    node.style.width = `${nodeHalfWidth * 2}px`;
    surface.append(node);
  });
  return surface;
}

function nodeGroup(nodes, kind) {
  const surface = element('div', `planned-node-group planned-${kind}`);
  surface.dataset.count = String(nodes.length);
  nodes.forEach((data, index) => surface.append(makeNode(data, index)));
  return surface;
}

function metricValue(metric) {
  if (metric.unit.toUpperCase().includes('AUC')) return metric.value.toFixed(3);
  return Number(metric.value.toFixed(3)).toString();
}

function metricCards(metrics) {
  const cards = element('div', 'planned-metric-cards');
  cards.dataset.count = String(metrics.length);
  metrics.forEach((metric, index) => {
    const card = step(element('div', 'planned-metric-card'), index);
    card.append(element('span', 'planned-metric-label', metric.label),
      element('strong', 'planned-metric-value', metricValue(metric)), element('span', 'planned-metric-unit', metric.unit));
    cards.append(card);
  });
  return cards;
}

function comparison(metrics, direction) {
  const graph = element('div', 'planned-comparison');
  const values = metrics.map((metric) => metric.value);
  const min = Math.min(0, ...values);
  const max = Math.max(0, ...values);
  const span = max - min || 1;
  const zero = -min / span * 100;
  const preferred = direction === 'higher' ? Math.max(...values) : Math.min(...values);
  const description = { higher: ' · 높을수록 우수', lower: ' · 낮을수록 우수' }[direction] ?? '';
  graph.append(element('div', 'planned-chart-axis', `${metrics[0].unit} · 축 범위 ${min}–${min === max ? 1 : max}${description}`));
  metrics.forEach((metric, index) => {
    const row = step(element('div', 'planned-bar-row'), index);
    if (direction !== 'neutral' && metric.value === preferred) row.classList.add('preferred');
    const label = element('div', 'planned-metric-label', metric.label);
    const track = element('div', 'planned-bar-track');
    const bar = element('span', 'planned-bar');
    const value = element('strong', 'planned-bar-value', metricValue(metric));
    bar.style.left = `${Math.min(zero, (metric.value - min) / span * 100)}%`;
    bar.style.width = `${Math.abs(metric.value / span) * 100}%`;
    bar.style.transformOrigin = metric.value < 0 ? 'right' : 'left';
    track.style.setProperty('--axis-zero', `${zero}%`);
    track.append(bar);
    row.append(label, track, value);
    graph.append(row);
  });
  return graph;
}

function diagram(scene, source) {
  const visual = scene.visual;
  const metrics = scene.metrics ?? [];
  const content = element('div', 'planned-content');
  if (visual.kind === 'mechanism') {
    return content;
  } else if (visual.kind === 'hero' && metrics.length) {
    content.append(metricCards(metrics));
  } else if (visual.kind === 'flow' && visual.links.length) {
    content.append(flow(visual.nodes, visual.links));
  } else if (visual.kind === 'comparison' && metrics.length >= 2 && metrics.every((metric) => metric.unit === metrics[0].unit)) {
    content.append(comparison(metrics, visual.metric_direction));
  } else if (visual.kind === 'comparison' && metrics.length) {
    content.append(metricCards(metrics));
  } else if (visual.kind === 'source') {
    content.append(element('div', 'planned-source-link', source));
    if (visual.nodes.length) content.append(nodeGroup(visual.nodes, 'source-facts'));
  } else if (visual.nodes.length) {
    content.append(nodeGroup(visual.nodes, visual.kind));
  }
  return content;
}

export function createPlannedVisuals({ story, root, board, canvas, nodeLabels, architecture }) {
  applyDirection(root, story.visual_plan);
  const picture = document.getElementById('planned-image');
  const loaded = new Map();
  for (const scene of story.scenes) {
    if (scene.asset?.kind === 'image' && !loaded.has(scene.asset.path)) {
      const image = new Image();
      image.src = scene.asset.path;
      loaded.set(scene.asset.path, image.decode().catch(() => null));
    }
  }
  let currentImage = Promise.resolve();
  let motionItems = [];
  let activeMechanism = false;

  function buildScene(scene) {
    const visual = scene.visual ?? (scene.kind === 'source' ? {
      kind: 'source', nodes: scene.visual_nodes.map((label) => ({ label })),
    } : null);
    const visualKind = visual?.kind ?? 'takeaways';
    root.dataset.plannedScene = scene.kind;
    root.dataset.mediaKind = scene.asset?.kind ?? 'none';
    picture.hidden = scene.asset?.kind !== 'image';
    if (!picture.hidden) {
      picture.src = scene.asset.path;
      currentImage = loaded.get(scene.asset.path);
    } else {
      currentImage = Promise.resolve();
    }
    board.hidden = false;
    board.dataset.visualKind = visualKind;
    activeMechanism = visualKind === 'mechanism';
    canvas.hidden = nodeLabels.hidden = !activeMechanism;
    if (activeMechanism) {
      architecture.replace(visual.nodes.map((node) => node.label), story.visual_plan.palette.accent, scene.kind,
        { nodes: visual.nodes, links: visual.links, palette: story.visual_plan.palette });
    }
    const content = visual ? diagram({ ...scene, visual }, story.source)
      : nodeGroup(scene.visual_nodes.map((label) => ({ label })), 'takeaways');
    board.replaceChildren(content);
    if (visual?.caption && visual.caption !== scene.heading) board.append(element('div', 'planned-annotation', visual.caption));
    if (scene.asset?.credit) {
      board.append(element('div', 'planned-media-credit', `자료 화면 · ${scene.asset.credit}`));
    }
    motionItems = [...board.querySelectorAll('[data-visual-step]')];
  }

  function seek(time, scene, cueIndex) {
    const count = Math.max(1, ...motionItems.map((item) => Number(item.dataset.visualStep) + 1));
    for (const item of motionItems) {
      const index = Number(item.dataset.visualStep);
      const cue = Math.floor(index * scene.cues.length / count);
      const start = cue === 0 ? scene.start : scene.cues[cue]?.start ?? scene.start;
      const reveal = Math.max(0, Math.min(1, (time - start + 0.08) / 0.36));
      item.style.setProperty('--reveal', String(reveal));
      item.classList.toggle('cue-current', cue === Math.max(0, cueIndex));
    }
    if (activeMechanism) {
      const focus = Math.floor(Math.max(0, cueIndex) * scene.visual.nodes.length / Math.max(1, scene.cues.length));
      architecture.draw(Math.max(0, time - scene.start), focus);
    }
  }

  return { buildScene, seek, imageReady: () => currentImage };
}
