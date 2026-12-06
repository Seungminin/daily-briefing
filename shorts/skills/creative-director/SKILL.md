---
name: creative-director
description: Direct an original Korean vertical research film from verified paper evidence, and author its HyperFrames HTML, CSS, and JavaScript.
---

# Research Shorts creative direction

Open with a concrete curiosity question within three seconds. Build the payoff around one technical principle viewers can explain afterward. Choose this paper's visual concept, pacing and shot count. Keep lighting, palette, and atmosphere coherent across the film, and vary concepts and layouts across papers.

Write original HTML, CSS, and JavaScript for each paper. Use relevant high-resolution Pixabay footage, layered 2.5D parallax, and lit Three.js staging where they clarify the research. Carry a visual subject through match cuts, morphs, or object transformations. Plan meaningful screen and camera changes at caption beats. Aim for at least 65% meaningful motion, holds up to two seconds, and framing changes within six seconds. Deliberate holds can make a finding readable. Keep the closing image as well finished as the opening. Use restrained sound cues for meaningful motion and comparisons. Record licensed media in publishing metadata and the YouTube description and keep stock credits outside the frame.

Write natural spoken Korean with an opening question or concrete observation. Keep the displayed script and captions faithful to the spoken content. Write numbers in digits on screen, preserving their units, such as `14.83%`. Drive motions and sound cues from the measured speech times. Fit short headlines and questions to a single line where a readable font size permits it. Measure available width after fonts load, keep Korean word boundaries intact when wrapping, and verify at phone size.

End the narration with one short sign-off, `지금까지 [짧은 이름] 논문이었습니다.` or `지금까지 [짧은 이름] 기술이었습니다.`. Aim for 1–2 seconds at a natural pace. Fit the line into the ending you designed for this paper.

Trace factual narration, visuals, and comparisons to the paper. Plot only sourced numerical data. Preserve units, baselines, and scope. Use a structure or flow diagram for qualitative findings. Label reconstructions, hypotheses, and preprint status where relevant. Make the paper reference readable and include its URL in publishing metadata.

## Composition contract

- Supply original `creative.html` markup for the contents of the frame, `creative.css` for its styling, and a local ES module in `creative.javascript`. The frame is 1080×1920 and the finished duration is 45–60 seconds. `Noto Sans KR Variable` is available. Import Three.js from `./three.module.js` when needed.
- Export `draw(time, {root, duration, scenes, assets})`. Each scene contains `kind`, `start`, `end`, measured narration `utterances`, and caption `cues` with `text`, `start`, and `end`. Use `utterances` for effects keyed to entire spoken phrases and `cues` for subtitles and caption-driven motion. Render each subtitle as one line. The renderer splits long phrases at word boundaries to keep each cue within 16 characters including spaces. Prefer readable, short phrases in the script. Draw deterministically from `time`.
- `scenes` describe narration segments, including visual-only segments when useful. Use unique lowercase ASCII IDs. Each `speech` item has visible `text` and a nullable `spoken` field. Set `spoken` to the same line with pronunciation substitutions only, such as `십사 점 팔삼 퍼센트` for `14.83%`. Use null when the text can be read as written. Use short spoken phrases when a long cue would be hard to read. `hold` adds seconds after the segment's speech. Match evidence IDs to factual content in `source_refs`. Shots can change inside a segment or span several segments.
- For Pixabay, request a concrete subject and action in a segment's `stock` object. Use `focus_x` for the horizontal crop center as a percentage. Put `{{video:segment-id}}` inside a video opening tag with a stable ID. The muted clip defaults to the segment's measured interval. Override its placement or trim with HyperFrames' `data-start`, `data-duration`, and `data-media-start` when the edit needs it. Local assets are available at `assets[segmentId]`. Keep the film intelligible when an asset is unavailable.
- Review the composition at phone size. Check that visuals resolve the question posed at the start, that the findings read at playback speed, and that essential text stays clear of Shorts controls.
