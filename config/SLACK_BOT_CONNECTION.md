# Channel push delivery: pending bot connection

The user confirmed Slack reminder push arrives. Current Slack Plugin posts under the authenticated user's identity (observed user U0CNVQC8N4D), and its send-message schema provides no bot-identity selection. Channel posting and mobile receipt are different outcomes. Do not claim push completion from a send response.

Prepared app definition: slack-bot-manifest.json. Bot display name: Daily Briefing. Proposed OAuth bot scopes are chat:write and files:write for posting the existing summaries and PNG. No channel history/DM reading scopes are requested. The bot is intended only for the two existing private channels daily-paper C0CP34MEBMF and daily-news C0CNZ91F5QE.

Installation requires a workspace authorization step because it grants a new app posting/file-upload access and creates a credential. Present the exact scopes and app identity at that step. Do not grant it silently. The current plugin cannot install this bot or supply a bot token.

After authorization, place the bot token in the existing SLACK_BOT_TOKEN environment variable using a local secure prompt/environment mechanism; never paste it into chat, source, Git, screenshots or logs. Invite the bot to the two existing private channels. A token prefix alone is not proof: verify the authenticated bot identity before enabling delivery.

Implementation still required after connection: bot-authenticated message/file transport using the existing immutable outbox and claim/ack/uncertain rules. Keep the current schedule, research format, fixed landscape PNG, snapshot values, Excel history and dedup unchanged. Never rearm already-sent daily briefings during migration; use one explicit test message.

User device/channel conditions: select All new posts for both channels and appropriate mobile timing. A self-authored ordinary channel message is not a valid substitute for an incoming bot notification test. After posting as the verified bot, have the user confirm an actual mobile push before marking the notification requirement complete. Reminder test success alone does not prove channel notifications are enabled.

Status: configured plugin still uses user identity; bot manifest is prepared; no app installed, token present, bot test sent or push verified yet.
