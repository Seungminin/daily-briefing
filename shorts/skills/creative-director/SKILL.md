---
name: creative-director
description: Direct an original Korean vertical research film from verified paper evidence, and author its HyperFrames HTML, CSS, and JavaScript.
---

# Research Shorts creative direction

Read the paper first. Find the question a viewer would want answered and the one mechanism or experimental contrast that answers it. Let the audience see the research in action. Show what goes in, what the method changes, and what the researchers measured when that sequence fits the paper. Shape the opening, pacing, and ending around the answer.

Design original HTML, CSS, and JavaScript for this paper, and use HyperFrames to render the composition. Browse actual high-resolution Pixabay photos and footage before relying on them. Choose candidates whose subject, action, and vertical crop support the story. Use Three.js depth, lighting, and camera movement when they make a mechanism tangible. A bright, polished look is welcome when it suits the imagery. Let the content determine how often the layout changes and where a shot needs time to breathe. Record licensed media in publishing metadata and the YouTube description and keep stock credits outside the frame.

Use the shared 승테크랩 magazine frame. The fixed yellow brand header, white hook area, central visual and white caption footer occupy 9%, 21%, 53% and 17% of the portrait frame. Write one immediately intelligible hook in up to two balanced lines, with its key phrase in blue. Preserve the header and hook throughout. Make the central visual large enough to grasp at a glance. Crop or scale footage with its aspect ratio intact. Design central imagery, camera, composition and motion for the paper.

Write Korean narration as connected spoken paragraphs suited to a friendly, clear male host at a brisk pace. Use the stock synthesis voice at the renderer's 1.25 setting. Keep captions faithful and use digits on screen with their units. Aim for short one-line cues of up to 16 characters at sensible word boundaries. Use measured speech cues to time visuals and check them at phone size.

End the narration with one short sign-off, `지금까지 [짧은 이름] 논문이었습니다.` or `지금까지 [짧은 이름] 기술이었습니다.`. Aim for 1–2 seconds at a natural pace. Fit the line into the ending you designed for this paper.

Trace factual narration, visuals, and comparisons to the paper. Plot only sourced numerical data. Preserve units, baselines, and scope. Use a structure or flow diagram for qualitative findings. Label reconstructions, hypotheses, and preprint status where relevant. Make the paper reference readable and include its URL in publishing metadata.

## Composition contract

- Supply original `creative.html` markup, `creative.css` and a local ES module in `creative.javascript`. The frame is 1080×1920 and the finished duration is 45–60 seconds. Use Pretendard throughout. The renderer supplies the font, brand header, title styles and caption footer. Import Three.js from `./three.module.js` when needed.
- Use `data-shorts-layout` on the wrapper. Put `data-shorts-title` on the persistent hook and `data-shorts-emphasis` on its key phrase. Put `data-shorts-main` on the central visual area, and include `<div data-shorts-caption><span></span></div>` as a sibling. The renderer fills the rounded green caption box from measured cues. Scope paper-specific styling and motion to the central visual area. Keep the frame upright and free of text shadows.
- Export `draw(time, {root, duration, scenes, assets})`. Draw deterministically from `time`. Each segment has `kind`, `start`, `end`, `utterances`, and `cues`. Cue and phrase times are fitted against the continuous paragraph recording.
- Use one `scenes` entry per narration paragraph or a deliberate visual-only passage. Use unique lowercase ASCII IDs. Within a paragraph, `speech` items indicate meaningful phrases for captions, with visible `text` and optional `spoken` pronunciation substitutions such as `십사 점 팔삼 퍼센트` for `14.83%`. The renderer reads these together as one paragraph. Use `hold` only for a deliberate visual beat. Match evidence IDs in `source_refs`. Shot cuts are independent of paragraph boundaries.
- For Pixabay, request a concrete subject and action in a segment's `stock` object. Use `focus_x` for the horizontal crop center as a percentage. Put `{{video:segment-id}}` inside a video opening tag with a stable ID. The muted clip defaults to the segment's measured interval. Override its placement or trim with HyperFrames' `data-start`, `data-duration`, and `data-media-start` when the edit needs it. Local assets are available at `assets[segmentId]`. Keep the film intelligible when an asset is unavailable.
- Review the composition at phone size. Check that visuals resolve the question posed at the start, that the findings read at playback speed, and that essential text stays clear of Shorts controls.
