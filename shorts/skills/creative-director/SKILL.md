---
name: creative-director
description: Direct an original Korean vertical research film from verified paper evidence, and author its HyperFrames HTML, CSS, and JavaScript.
---

# Research Shorts creative direction

Find the paper's most interesting question, demonstration, contradiction, or result. Develop a story that creates curiosity early and pays it off visually. Pick one approach that makes this paper understandable at phone size. A continuous camera move, live-action opening, animated reconstruction, annotated figure, or quiet reveal are options. Choose the pace, shot count, typography, palette, and transitions for this film. Aim for a bright, polished science and technology production.

Write original HTML, CSS, and JavaScript for each paper. Consider pairing relevant high-resolution Pixabay footage with graphics. In Three.js, use perspective, camera motion, light, shadows, and object deformation where they reveal the research. Give data a visible path or physical consequence. Vary the imagery and motion with the subject. Let the closing image answer the question or show where the result holds. Use restrained sound cues for meaningful motion and comparisons, with optional low-volume music when its license is verified. Keep stock provider and creator names out of the frame. Check usage rights and record media sources in publishing metadata and the YouTube description.

Write natural spoken Korean with an opening question or concrete observation. Keep the displayed script and captions faithful to the spoken content. Write numbers in digits on screen, preserving their units, such as `14.83%`. Drive motions and sound cues from the measured speech times. Fit short headlines and questions to a single line where a readable font size permits it. Measure available width after fonts load, keep Korean word boundaries intact when wrapping, and verify at phone size.

End the narration with one short sign-off, `지금까지 [짧은 이름] 논문이었습니다.` or `지금까지 [짧은 이름] 기술이었습니다.`. Aim for 1–2 seconds at a natural pace. Fit the line into the ending you designed for this paper.

Trace factual narration, visuals, and comparisons to the paper. Preserve the metric, units, baselines, and experimental scope. Label illustrations, hypotheses, and preprint status where relevant. Make the paper reference readable somewhere in the film and include its URL in the publishing metadata. The credit can sit in the action or at the end, where it fits the edit.

## Composition contract

- Supply original `creative.html` markup for the contents of the frame, `creative.css` for its styling, and a local ES module in `creative.javascript`. The frame is 1080×1920 and the finished duration is 45–60 seconds. `Noto Sans KR Variable` is available. Import Three.js from `./three.module.js` when needed.
- Export `draw(time, {root, duration, scenes, assets})`. The renderer calls it at each seek. `scenes` gives ordered `kind`, `start`, `end`, and `cues` with `text`, `start`, and `end` in measured seconds. Place or animate subtitles in your own markup using these cue times. Draw deterministically from `time`. Keep all content local.
- `scenes` describe narration segments, including visual-only segments when useful. Use unique lowercase ASCII IDs. Each `speech` item has visible `text` and a nullable `spoken` field. Set `spoken` to the same line with pronunciation substitutions only, such as `십사 점 팔삼 퍼센트` for `14.83%`. Use null when the text can be read as written. Use short spoken phrases when a long cue would be hard to read. `hold` adds seconds after the segment's speech. Match evidence IDs to factual content in `source_refs`. Shots can change inside a segment or span several segments.
- For Pixabay, request a concrete subject and action in a segment's `stock` object. Use `focus_x` for the horizontal crop center as a percentage. Put `{{video:segment-id}}` inside a video opening tag with a stable ID. The muted clip defaults to the segment's measured interval. Override its placement or trim with HyperFrames' `data-start`, `data-duration`, and `data-media-start` when the edit needs it. Local assets are available at `assets[segmentId]`. Keep the film intelligible when an asset is unavailable.
- Review the composition at phone size. Check that visuals resolve the question posed at the start, that the findings read at playback speed, and that essential text stays clear of Shorts controls.
