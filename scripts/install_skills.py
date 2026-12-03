"""Make the four project skills discoverable without overwriting existing skills."""
from pathlib import Path
import os

root = Path(__file__).resolve().parents[1]
destination = Path(os.environ.get("CODEX_HOME", str(Path.home()/".codex"))) / "skills"
names = ("research-briefing", "market-briefing", "excel-reporting", "slack-notification", "market-infographic")
for name in names:
    target = destination/name
    source = root/"skills"/name
    if (target.exists() or target.is_symlink()) and target.resolve() != source.resolve():
        raise SystemExit("Existing skill preserved; resolve name conflict before installing: " + str(target))
destination.mkdir(parents=True, exist_ok=True)
for name in names:
    target = destination/name
    if not target.is_symlink():
        target.symlink_to(root/"skills"/name, target_is_directory=True)
    print(str(target))
