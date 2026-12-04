---
name: paper-to-shorts
description: Use when turning a Daily Briefing research record into a Korean Research Shorts script grounded in the original paper.
---

# Paper to Shorts

Search the web using the briefing title and its DOI or source URL. Identify the original paper on the publisher, conference, institutional repository, or preprint server. Check the title and authors, then read the sections supporting the method, results, and limitations. Treat the briefing summary and application idea as editorial leads.

Use the primary paper URL for `source_url` and each evidence item. A URL with an anchor can point to the exact passage. Give each evidence item a unique `id`, a `locator` such as a named section, figure, table, or page, and a Korean `claim` that paraphrases the finding. When a result includes a number, retain its unit, metric, comparator, dataset, and experimental scope where the paper reports them. Include a qualitative result when that is what the paper establishes.

Use the full original paper when its abstract omits details needed for the proposed claim. If search cannot establish the original paper or the stated result, return empty `evidence` and `scenes` to block production.
