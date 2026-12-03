---
name: slack-notification
description: Send the two authorized daily briefings with Slack Bot API, including the landscape PNG, preserving the claim/ack/uncertain ledger and stopping ambiguous or duplicate delivery.
---

Locate the project from the working directory containing config.json and briefing/. Read README.md. Use the Python virtual environment. Research goes to SLACK_PAPER_ID (daily-paper); market PNG and financial news go to SLACK_NEWS_ID (daily-news). Load .env literally; never print or transmit credentials to AI, chat, Git or logs.

Use `python -m briefing bot-auth` to verify a real bot identity. Use `python -m briefing bot-send --date YYYY-MM-DD --kind research`, then market, then news. Prefer `python -m briefing.runner --deliver` for the complete scheduled invocation. Bot API replaces Plugin/user-token posting. Do not fall back to user-authored Plugin posts or reminders. The connected Plugin may be used for human-authorized history reconciliation only; it is not required on the server.

Retain state/deliveries.sqlite3 and outbox. The transport claims only ready items, durably records confirmed API receipts and acknowledges sent. It skips sent/inflight/uncertain items. Never reset or delete a production ledger to retry. API timeouts or interruptions require reconciliation; a possibly shared image must not be followed by text fallback. Original permalink ack remains available for manual reconciliation. Minimal upload responses can retain a confirmed Slack API file-ID receipt instead of a fabricated permalink.

Keep PNG, summary, news and Excel on the frozen data/briefings/YYYY-MM-DD.json. PNG audit digest must match the snapshot. Share through files.getUploadURLExternal, binary POST, files.completeUploadExternal. Treat upload URLs as secrets. Send news in the actual market thread only when its ts is returned; otherwise post once in the same news channel and report threading unavailable. Never derive a timestamp from a file permalink.

Keep the oldest successful combined market date intact: do not generate historical news after layout upgrades. Test only when explicitly authorized using `python -m briefing bot-test --id UNIQUE_TEST_KEY`; repeating that key must skip successful sends. This does not rearm production days. Channel publication and actual phone push receipt are distinct; only the user can confirm the latter.
