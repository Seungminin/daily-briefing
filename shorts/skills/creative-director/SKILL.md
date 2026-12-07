---
name: creative-director
description: Direct an original Korean vertical research film from verified paper evidence, and author its HyperFrames HTML, CSS, and JavaScript.
---

# Research Shorts creative direction

Read the paper first and choose a question the viewer would want answered. Give each visual beat one main job. Show a concrete input, what the method does to it, and how the researchers tested the result. In a comparison, establish the shared input and conditions before showing the changed factor and its effect. Check that a viewer can explain the link from the visuals with the sound and narration captions hidden.

Anchor the story in recognizable materials such as an actual interface, document, instrument, or relevant high-resolution Pixabay footage. Open candidates and judge subject, composition, lighting, and crop in the actual frame. Label reconstructions at the point of use. Preserve units, scope, and baselines for findings. Use motion to follow the same meaningful subject between states and reveal results on the relevant narration cue. Compose depth and graphics around that action, and reserve visual emphasis for what matters. Keep paper attribution readable and stock credits in publishing metadata.

Use the shared 승테크랩 magazine frame. The fixed yellow brand header, white hook area, central visual and white caption footer occupy 9%, 21%, 53% and 17% of the portrait frame. Write one immediately intelligible hook in up to two balanced lines, with its key phrase in blue. Preserve the header and hook throughout. Make the central visual large enough to grasp at a glance. Crop or scale footage with its aspect ratio intact. Design central imagery, camera, composition and motion for the paper.

Write Korean narration as connected spoken paragraphs suited to a friendly, clear male host at a brisk pace. Use the stock synthesis voice at the renderer's 1.25 setting. Keep captions faithful and use digits on screen with their units. Aim for short one-line cues of up to 16 characters at sensible word boundaries. Use measured speech cues to time visuals and check them at phone size.

End the narration with one short sign-off, `지금까지 [짧은 이름] 논문이었습니다.` or `지금까지 [짧은 이름] 기술이었습니다.`. Aim for 1–2 seconds at a natural pace. Fit the line into the ending you designed for this paper.

Trace factual narration, visuals, and comparisons to the primary paper. Use sourced numbers for quantitative claims and labelled explanatory examples for qualitative mechanisms. Record the paper URL and preprint status where applicable.

## Composition contract

- Supply original `creative.html` markup, `creative.css` and a local ES module in `creative.javascript`. The frame is 1080×1920 and the finished duration is 45–60 seconds. Use Pretendard throughout. The renderer supplies the font, brand header, title styles and caption footer. Import Three.js from `./three.module.js` when needed.
- Use `data-shorts-layout` on the wrapper. Put `data-shorts-title` on the persistent hook and `data-shorts-emphasis` on its key phrase. Put `data-shorts-main` on the central visual area, and include `<div data-shorts-caption><span></span></div>` as a sibling. The renderer fills the rounded green caption box from measured cues. Scope paper-specific styling and motion to the central visual area. Keep the frame upright and free of text shadows.
- Export `draw(time, {root, duration, scenes, assets, soundEvents})`. Draw deterministically from `time`. Each segment has `kind`, `start`, `end`, `utterances`, and `cues`. Cue and phrase times are fitted against the continuous paragraph recording.
- Use one `scenes` entry per narration paragraph or a deliberate visual-only passage. Use unique lowercase ASCII IDs. Within a paragraph, `speech` items indicate meaningful phrases for captions, with visible `text` and optional `spoken` pronunciation substitutions such as `십사 점 팔삼 퍼센트` for `14.83%`. The renderer reads these together as one paragraph. Use `hold` only for a deliberate visual beat. Match evidence IDs in `source_refs`. Shot cuts are independent of paragraph boundaries.
- For Pixabay, request a concrete subject and action in a segment's `stock` object. Use `focus_x` for the horizontal crop center as a percentage. Put `{{video:segment-id}}` inside a video opening tag with a stable ID. The muted clip defaults to the segment's measured interval. Override its placement or trim with HyperFrames' `data-start`, `data-duration`, and `data-media-start` when the edit needs it. Local assets are available at `assets[segmentId]`. Keep the film intelligible when an asset is unavailable.
- Plan sound around visible actions that benefit from an accent. In `creative.sound`, give each selected action a unique `id`, the segment's `scene` ID, a `phrase` occurring in exactly one narration line (use `null` for segment entry), an `offset` of 0–2 seconds, and an appropriate `kind` (`whoosh`, `pop`, `click`, `impact`, or `digital`). Use its resolved `soundEvents` time in `draw` to start the corresponding motion or reveal on the same frame. Leave speech-heavy passages room to breathe and use an empty list if there is no justified accent.
