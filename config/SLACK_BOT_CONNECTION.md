# Slack bot connection

Use SLACK_BOT_TOKEN, SLACK_PAPER_ID and SLACK_NEWS_ID from ignored local .env.
Optional SLACK_TEAM_ID pins auth.test to the expected workspace. No token belongs in config.json.

Required bot scopes: chat:write and files:write (see slack-bot-manifest.json).
Invite the installed bot to daily-paper and daily-news. Private-channel history is not needed by the unattended worker.

Verified transport: bot identity authentication, research channel post, market channel PNG share. The upload URL allocation uses form-encoded arguments; sharing uses JSON. No automatic HTTP retry runs after ambiguous writes. Receipts are under state/bot-receipts and in the existing SQLite deliveries table. Never reset that table to migrate senders.

The user has separately confirmed mobile pushes for the bot. An API success alone does not certify delivery to a phone. Do not use reminders or user-authored Plugin messages as a substitute.
