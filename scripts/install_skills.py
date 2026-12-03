"""Install the five repository skills; preserve other or locally edited skills."""
import hashlib
import json
import os
import shutil
from pathlib import Path

root=Path(__file__).resolve().parents[1]
destination=Path(os.environ.get('CODEX_HOME',str(Path.home()/'.codex')))/'skills'
names=('research-briefing','market-briefing','excel-reporting','slack-notification','market-infographic')
for name in names:
    target=destination/name;source=root/'skills'/name
    if (target.exists() or target.is_symlink()) and target.resolve()!=source.resolve():
        current=target/'SKILL.md';marker=target/'.daily-briefing-install.json'
        metadata=json.loads(marker.read_text(encoding='utf-8')) if marker.is_file() else {}
        digest=hashlib.sha256(current.read_bytes()).hexdigest() if current.is_file() else None
        owned=metadata.get('source')==str(source) and metadata.get('digest')==digest
        identical=current.is_file() and current.read_bytes()==(source/'SKILL.md').read_bytes()
        if not (os.name=='nt' and target.is_dir() and (owned or identical)):
            raise SystemExit('Existing skill preserved; resolve name conflict: '+str(target))
destination.mkdir(parents=True,exist_ok=True)
for name in names:
    target=destination/name;source=root/'skills'/name
    if os.name=='nt':
        shutil.copytree(source,target,dirs_exist_ok=True)
        (target/'.daily-briefing-install.json').write_text(json.dumps({'source':str(source),'digest':hashlib.sha256((source/'SKILL.md').read_bytes()).hexdigest()}),encoding='utf-8')
    elif not target.exists() and not target.is_symlink():
        target.symlink_to(source,target_is_directory=True)
    print(str(target))
