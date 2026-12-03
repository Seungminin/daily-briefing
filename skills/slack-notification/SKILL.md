---
name: slack-notification
description: Deliver the authorized daily research and financial briefings to their two configured Slack channels using a persistent outbox that prevents duplicate sends and stops on ambiguous delivery.
---

# Slack Notification

Project: `/Users/seungmin/Documents/ChatGPT/연구실 과제/ai-daily-briefing`.
Read `README.md` and `config.json` for the verified destinations. The user authorized daily delivery and test delivery: Research Briefing goes to private `#daily-paper`; Market Briefing goes to private `#daily-news`. This skill does not authorize unrelated messages, recipients or access changes.

Prefer the connected Slack plugin's send-message tool. First verify the exact channel ID and write capability; do not assume a channel of the same name in another workspace is the target. Read that channel's recent messages for today's `DB-YYYY-MM-DD-research` or `DB-YYYY-MM-DD-market` marker before sending, especially after a tool interruption.

1. Ingestion prepares an immutable message for each date/kind.
2. Run `python -m briefing claim --date YYYY-MM-DD --kind research` (or `market`). Send only if `send` is true, using exactly its `channel_id` and `message`. No extra test message is needed; the real first briefing is the end-to-end test.
3. On confirmed success, run `python -m briefing ack --date YYYY-MM-DD --kind <kind> --receipt <returned message permalink>` immediately. Save the real receipt, never a constructed success.
4. If the tool fails or the response is ambiguous, run `uncertain` for that date/kind. Never automatically resend an `inflight`, `uncertain` or `sent` item. Read channel history and acknowledge an already-posted marker. If no message is found, a human must reconcile before explicitly rearming that delivery.
5. Send the other kind independently; do not repeat the first successful one when the second fails. Verify both messages and receipts, then report `status`.

Messages are Korean, mobile-readable, source-linked and under 4,900 characters. Prepare/claim may be retried safely. The ledger is at `state/deliveries.sqlite3`; deleting it breaks delivery history.

If the plugin cannot send, two optional Incoming Webhooks can be used because each is bound to its destination. Use only `SLACK_RESEARCH_WEBHOOK_URL` and `SLACK_MARKET_WEBHOOK_URL` environment variables and `python -m briefing webhook --date ... --kind ...`. Do not paste secrets into chat, code, Git, config or logs. A webhook timeout is ambiguous: block automatic retry and reconcile the visible marker first. Webhook fallback does not provide an exactly-once server guarantee.

## Image and threaded news layout (UI v2)
New dates prepare three kinds: research, market, news. Existing sent combined messages are retained; upgrades never add another historical news message. Research remains in daily-paper. Market and news remain in daily-news, as reconfirmed by the user.

For market send:true with a verified image_path:
1. Get slack_get_file_upload_url for the PNG's exact byte length. The connected plugin supports this flow; no token is needed.
2. Set the exact returned signed URL temporarily as BRIEFING_UPLOAD_URL and run scripts/upload_slack_bytes.py with image_path. Never persist or log the signed URL. Do not reconstruct/decode it.
3. After confirmed HTTP 200, call slack_complete_file_upload with the returned file_id, the exact claimed channel_id and the claimed message as initial_comment. The user authorized daily delivery to this exact destination. A successful shared-file link is the receipt for market ack.
4. If image creation failed, send fallback_message with slack_send_message and ack its real permalink. If upload/share is ambiguous, stop in uncertain and reconcile; do not send a second fallback after a possibly successful share.
5. For news, resolve the market parent message timestamp from the actual upload response or read the channel after file sharing. A file permalink is not a message timestamp. Send the news claim in that thread with reply_broadcast=false; if no timestamp is obtainable, send it once in the same channel and report that threading was unavailable. Ack the news permalink.

Keep the market image, three-line summary, research, news, dates and rates on the same frozen daily snapshot. Plugin send-message accepts structured Markdown, not raw Block Kit. Webhook fallback may send the prepared structured text, using the same claim and uncertain rules; never auto-post a local file path as an image URL.
