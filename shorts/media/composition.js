import { buildArchitecture } from './architecture.js';
import { createPlannedVisuals } from './planned-visuals.js';
import { createDirectedShots } from './directed-shots.js';

const story = JSON.parse(document.getElementById('story-data').textContent);
const root = document.getElementById('research');
const chapterLabel = document.getElementById('chapter-label');
const heading = document.getElementById('heading');
const summary = document.getElementById('summary');
const caption = document.getElementById('caption');
const progress = document.getElementById('progress');
const source = document.getElementById('source');
const board = document.getElementById('research-board');
const modern = Array.isArray(story.titleLines);

const chapter = {
  hook: ['오늘의 논문', '#9ef6d2'],
  background: ['연구 배경', '#93d9fb'],
  method: ['핵심 구조', '#a4f5d8'],
  data: ['데이터 구성', '#a4f5d8'],
  results: ['실험 결과', '#f9d48b'],
  comparison: ['결과 비교', '#f9d48b'],
  application: ['활용 가능성', '#abdef9'],
  takeaway: ['핵심 정리', '#9ef6d2'],
  source: ['논문 원문', '#9ef6d2'],
};
const canvas = document.getElementById('architecture');
const nodeLabels = document.getElementById('node-labels');
const directed = story.scenes[0].direction ? createDirectedShots(story, root) : null;
const architecture = directed ? null : buildArchitecture(canvas, nodeLabels);
const planned = !directed && story.visual_plan
  ? createPlannedVisuals({ story, root, board, canvas, nodeLabels, architecture }) : null;
if (modern) {
  root.classList.add('research-visual-style');
  const titleStrip = document.getElementById('title-strip');
  titleStrip.hidden = false;
  const longest = Math.max(...story.titleLines.map((line) => line.length));
  titleStrip.style.fontSize = longest === 12 ? '70px' : longest === 11 ? '76px' : '82px';
  document.getElementById('title-first').textContent = story.titleLines[0];
  document.getElementById('title-second').textContent = story.titleLines[1];
}
const fontText = [story.title, story.source, ...story.scenes.flatMap((scene) => [
  scene.heading, scene.caption, ...scene.visual_nodes, ...(scene.metrics ?? []).flatMap((m) => [m.label, m.unit]),
  ...scene.cues.map((cue) => cue.text), chapter[scene.kind][0], scene.visual?.caption, scene.asset?.credit,
  ...(scene.visual?.nodes ?? []).flatMap((node) => [node.label, node.detail]),
  ...(scene.visual?.links ?? []).map((link) => link.label),
  ...(scene.direction?.objects ?? []).map((prop) => prop.label),
])].join(' ');
const fontsReady = document.fonts.load('700 30px "Noto Sans KR Variable"',
  `AI 연구 브리핑 원문 논문 결과 논문 한계 AI 해석 자료 화면 비교 축 범위 낮을수록 높을수록 ${fontText}`);
source.textContent = `원문 · ${story.source}`;

function element(tag, className, value) {
  const node = document.createElement(tag);
  node.className = className;
  if (value !== undefined) node.textContent = value;
  return node;
}

function metricValue(metric) {
  if (metric.unit.toUpperCase().includes('AUC')) return metric.value.toFixed(3);
  return Number(metric.value.toFixed(3)).toString();
}

function chart(scene) {
  const metrics = scene.metrics;
  const unit = metrics[0].unit;
  const values = metrics.map((metric) => metric.value);
  const bounded = values.every((value) => value >= 0 && value <= 1) && unit.toUpperCase().includes('AUC');
  const min = bounded ? Math.max(0, Math.floor(Math.min(...values) * 20) / 20) : Math.min(0, ...values);
  const max = bounded ? Math.min(1, Math.ceil(Math.max(...values) * 20 + 0.0001) / 20) : Math.max(0, ...values);
  const span = max - min || 1;
  const chart = element('div', 'chart');
  chart.append(element('div', 'chart-axis', `${unit} · 축 범위 ${min}–${max || 1}`));
  const highest = values.indexOf(Math.max(...values));
  metrics.forEach((metric, index) => {
    const row = element('div', `bar-row reveal ${index === highest ? 'highlight' : index === 0 ? 'baseline' : ''}`);
    const track = element('div', 'bar-track');
    const bar = element('div', 'bar');
    bar.style.width = `${Math.max(0, (metric.value - min) / span) * 100}%`;
    track.append(bar);
    row.append(element('div', 'bar-label', metric.label), track, element('strong', 'bar-value', metricValue(metric)));
    chart.append(row);
  });
  return chart;
}

function buildBoard(scene) {
  const kind = scene.kind;
  const architectureScene = kind === 'method' || kind === 'application';
  const nodes = scene.visual_nodes.filter((label) => !['논문 결과', 'AI 해석', '논문 한계', '논문 원문'].includes(label.trim()));
  canvas.hidden = nodeLabels.hidden = !architectureScene;
  board.hidden = false;
  board.dataset.kind = kind;
  const badge = {
    application: 'AI 해석', takeaway: '논문 한계', source: '논문 원문',
  }[kind] ?? '논문 결과';
  const body = element('div', 'board-body');
  board.replaceChildren(element('span', 'evidence-badge', badge), body);
  if (architectureScene) {
    architecture.replace(nodes.length ? nodes : [scene.heading], kind === 'application' ? '#85dfef' : '#69eaa9', kind);
    return;
  }
  if ((kind === 'results' || kind === 'comparison') && scene.metrics.length >= 2
      && scene.metrics.every((metric) => metric.unit === scene.metrics[0].unit)) {
    body.append(chart(scene));
    return;
  }
  if (scene.metrics.length && ['hook', 'results', 'comparison', 'background'].includes(kind)) {
    const values = element('div', 'metric-grid');
    const highest = scene.metrics.length === 1 || !scene.metrics.every((metric) => metric.unit === scene.metrics[0].unit)
      ? 0 : scene.metrics.map((metric) => metric.value).indexOf(Math.max(...scene.metrics.map((metric) => metric.value)));
    scene.metrics.forEach((metric, index) => {
      const card = element('div', `metric-card reveal ${index === highest ? 'highlight' : ''}`);
      card.append(element('div', 'metric-label', metric.label),
        element('strong', 'metric-value', metricValue(metric)), element('span', 'metric-unit', metric.unit));
      values.append(card);
    });
    body.append(values);
  }
  const labels = element('div', 'scene-labels');
  const prefix = { background: '×', takeaway: '!', data: '✓' }[kind] ?? '';
  for (const value of nodes.slice(0, scene.metrics.length ? 2 : 7)) {
    labels.append(element('div', 'visual-label reveal', prefix ? `${prefix}  ${value}` : value));
  }
  body.append(labels);
}

let activeScene;
let activeCue;
function draw(time) {
  const scene = story.scenes.find((entry) => time < entry.end) ?? story.scenes.at(-1);
  const moment = Math.max(0, time - scene.start);
  if (scene !== activeScene) {
    activeScene = scene;
    const [label, accent] = chapter[scene.kind];
    if (!planned) root.style.setProperty('--accent', accent);
    chapterLabel.textContent = planned && scene.kind === 'application' ? 'AI 활용 가설' : label;
    const title = scene.kind === 'hook' && !modern ? story.title : scene.heading;
    heading.textContent = title;
    heading.style.fontSize = title.length > 34 ? '60px' : title.length > 25 ? '67px' : '76px';
    if (planned) {
      planned.buildScene(scene);
    } else if (modern && !directed) {
      buildBoard(scene);
    } else if (!directed) {
      summary.textContent = scene.caption;
      architecture.replace(scene.visual_nodes, accent, scene.kind);
    }
  }

  const cueIndex = scene.cues.findLastIndex((entry) => time >= entry.start);
  const currentCue = scene.cues[cueIndex];
  const cue = modern ? (currentCue && time < currentCue.end ? currentCue : undefined)
    : (currentCue ?? scene.cues[0]);
  if (cue !== activeCue) {
    activeCue = cue;
    caption.textContent = cue?.text ?? '';
  }
  const reveal = planned && root.dataset.sceneMotion === 'hold' ? 1 : Math.min(1, moment / 0.35);
  heading.style.transform = `translateY(${Math.round(15 * (1 - reveal) ** 3)}px)`;
  progress.style.transform = `scaleX(${Math.min(1, time / story.duration)})`;
  if (directed) {
    directed.draw(time, scene);
  } else if (planned) {
    planned.seek(time, scene, cueIndex);
  } else if (!modern || !canvas.hidden) {
    architecture.draw(moment, modern ? Math.max(0, cueIndex) : undefined);
  }
  if (modern && !planned && !directed) {
    const items = board.querySelectorAll('.reveal');
    items.forEach((item, index) => {
      const step = Math.min(scene.cues.length - 1, Math.floor(index * scene.cues.length / items.length));
      const start = scene.cues[step]?.start ?? scene.start;
      const reveal = scene.kind === 'hook' || scene.kind === 'source' ? 1 : Math.max(0, Math.min(1, (time - start + 0.15) / 0.40));
      item.style.opacity = String(reveal);
      item.style.transform = `translateY(${Math.round((1 - reveal) * 18)}px)`;
    });
  }
}

window.addEventListener('hf-seek', (event) => {
  draw(event.detail.time);
  event.detail.waitUntil(fontsReady);
  if (planned) event.detail.waitUntil(planned.imageReady());
  if (directed) event.detail.waitUntil(directed.imageReady());
});
draw(0);
