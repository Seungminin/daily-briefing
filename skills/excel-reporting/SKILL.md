---
name: excel-reporting
description: Append verified briefing data to the daily_briefing.xlsx source tables and refresh the date-selected Research and Market dashboard while retaining history and measured performance inputs.
---

# Excel Reporting

Locate the project from the current working directory containing config.json and briefing/.
Read `README.md`; use the bundled Python with openpyxl or an environment satisfying `requirements.txt`.

Validate and ingest the completed, verified JSON using `python -m briefing ingest <path>`. The workbook opens on Dashboard. D5 is the KST Briefing Date selector; AA6 contains its sorted unique date list. All source tables have an independent Briefing Date, with publication/observation dates in other columns. Research/Market/News/Economic Calendar/Automation Log retain accumulated records. Do not manually delete old rows, replace the workbook with an empty template or remove the delivery database.

Duplicate research/news identities are global; market records use Briefing Date plus indicator; calendar records use date, event, region and time. Each retry appends an execution record but not duplicate source data. The first verified JSON for each date is retained as the day's editorial snapshot, so a retry resumes that snapshot rather than silently changing already delivered content. Corrections require an explicit versioned correction workflow, not bypassing keys.

Close the workbook before an automated write. If it is open or unwritable, log the failure and preserve the existing file. Atomic saves prevent partially written workbooks. Source text is escaped to prevent formula injection. Fixed URLs remain native hyperlinks; Dashboard links are calculated from the chosen date.

Never guess Manual Minutes, Review Minutes or Time Use. These yellow cells in Automation Log are user-entered. Saved Minutes computes only when both minute values exist; missing inputs display 미측정. Preserve user entries on subsequent runs.

After structural changes, run the project tests and the spreadsheet saved-file checks. Open a disposable copy in actual Excel to verify date selection, calculation, date-list growth and hyperlinks. Report a blocked native check honestly; exporting or rendering alone does not prove Excel behavior. Update the latest execution's Slack status only after a confirmed delivery receipt.

Use BRIEFING_WORKBOOK_PATH for the existing Google Drive synchronized .xlsx, with a native absolute path on each OS. Never convert to Google Sheets or create a new dashboard. If the configured file is missing/offline/open/changed since read, preserve it and fail. Keep local checksum backups; cloud_sync=Unverified is not a confirmed Google Drive upload. Use one server as writer; a local file lock is not a distributed Drive lock. Keep workbook, ledger, outbox and frozen snapshots together during offline migration.
