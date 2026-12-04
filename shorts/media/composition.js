import { buildArchitecture } from './architecture.js';

const story = JSON.parse(document.getElementById('story-data').textContent);
const root = document.getElementById('research');
const chapterLabel = document.getElementById('chapter-label');
const heading = document.getElementById('heading');
const summary = document.getElementById('summary');
const caption = document.getElementById('caption');
const progress = document.getElementById('progress');
const source = document.getElementById('source');

const chapter = {
  hook: ['오늘의 논문', '#9ef6d2'],
  background: ['연구 배경', '#93d9fb'],
  method: ['핵심 구조', '#a4f5d8'],
  results: ['실험 결과', '#f9d48b'],
  application: ['활용 가능성', '#abdef9'],
  takeaway: ['핵심 정리', '#9ef6d2'],
};
const architecture = buildArchitecture(document.getElementById('architecture'), document.getElementById('node-labels'));
const fontText = [story.title, story.source, ...story.scenes.flatMap((scene) => [
  scene.heading, scene.caption, ...scene.visual_nodes, ...scene.cues.map((cue) => cue.text), chapter[scene.kind][0],
])].join(' ');
const fontsReady = document.fonts.load('700 30px "Noto Sans KR Variable"', `AI 연구 브리핑 원문 ${fontText}`);
source.textContent = `원문 · ${story.source}`;

let activeScene;
let activeCue;
function draw(time) {
  const scene = story.scenes.find((entry) => time < entry.end) ?? story.scenes.at(-1);
  const moment = Math.max(0, time - scene.start);
  if (scene !== activeScene) {
    activeScene = scene;
    const [label, accent] = chapter[scene.kind];
    root.style.setProperty('--accent', accent);
    chapterLabel.textContent = label;
    const title = scene.kind === 'hook' ? story.title : scene.heading;
    heading.textContent = title;
    heading.style.fontSize = title.length > 34 ? '60px' : title.length > 25 ? '67px' : '76px';
    summary.textContent = scene.caption;
    architecture.replace(scene.visual_nodes, accent, scene.kind);
  }

  const cue = scene.cues.findLast((entry) => time >= entry.start) ?? scene.cues[0];
  if (cue !== activeCue) {
    activeCue = cue;
    caption.textContent = cue.text;
  }
  const reveal = Math.min(1, moment / 0.35);
  heading.style.transform = `translateY(${Math.round(15 * (1 - reveal) ** 3)}px)`;
  progress.style.transform = `scaleX(${Math.min(1, time / story.duration)})`;
  architecture.draw(moment);
}

window.addEventListener('hf-seek', (event) => {
  draw(event.detail.time);
  event.detail.waitUntil(fontsReady);
});
draw(0);
