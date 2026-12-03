"""Explicit offline migration of operating data. NEVER includes .env/auth/git."""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from briefing.common import ROOT, file_lock, project_lock, workbook_path
from briefing.storage import fingerprint


def export(target):
    target=Path(target)
    if target.exists(): raise RuntimeError('Refusing to overwrite an existing bundle')
    with file_lock(ROOT/'state/runner.lock'),project_lock(),tempfile.TemporaryDirectory() as temp:
        entries={}
        for folder in ('data','state','outbox','logs','outputs/infographics'):
            for p in (ROOT/folder).rglob('*'):
                if p.is_file() and not any(s in p.name for s in ('.lock','sqlite3','-journal','-wal','-shm')):
                    entries[p.relative_to(ROOT).as_posix()]=p.read_bytes()
        db=ROOT/'state/deliveries.sqlite3'
        if db.exists():
            copy=Path(temp)/'deliveries.sqlite3'
            with closing(sqlite3.connect(db)) as source, closing(sqlite3.connect(copy)) as dest:
                source.backup(dest)
            entries['state/deliveries.sqlite3']=copy.read_bytes()
        path=workbook_path()
        if not path.exists():raise RuntimeError('Accumulated workbook is missing')
        entries['workbook/daily_briefing.xlsx']=path.read_bytes()
        secrets=[v.encode() for k,v in os.environ.items() if v and any(x in k.upper() for x in ('TOKEN','SECRET','PASSWORD','WEBHOOK','API_KEY'))]
        for data in entries.values():
            if any(secret in data for secret in secrets) or re.search(rb'xox[baprs]-[A-Za-z0-9-]{12,}|https://files\.slack\.com/upload/|https://hooks\.slack\.com/services/',data):
                raise RuntimeError('Credential-like data detected; bundle was not created')
        manifest={name:hashlib.sha256(data).hexdigest() for name,data in entries.items()}
        target.parent.mkdir(parents=True,exist_ok=True)
        try:
            with zipfile.ZipFile(target,'x',zipfile.ZIP_DEFLATED) as archive:
                for name,data in entries.items():archive.writestr(name,data)
                archive.writestr('manifest.json',json.dumps(manifest,indent=2))
            target.chmod(0o600)
        except Exception:
            if target.exists():target.unlink()
            raise
        return {'bundle':str(target),'files':len(entries),'sha256':fingerprint(target),'secrets_included':False}


def restore(bundle):
    with file_lock(ROOT/'state/runner.lock'),project_lock(),zipfile.ZipFile(bundle) as archive:
        manifest=json.loads(archive.read('manifest.json'))
        pending=[]
        allowed=('data/','state/','outbox/','logs/','outputs/infographics/','workbook/')
        # Validate the whole package BEFORE making any writes. Existing operating
        # state may only be identical; never replace a server's active ledger.
        for name,digest in manifest.items():
            p=Path(name)
            if p.is_absolute() or '..' in p.parts or '\\' in name or not name.startswith(allowed):
                raise RuntimeError('Unsafe bundle path')
            data=archive.read(name)
            if hashlib.sha256(data).hexdigest()!=digest:raise RuntimeError('Bundle checksum mismatch')
            destination=workbook_path() if name=='workbook/daily_briefing.xlsx' else ROOT/name
            if destination.exists() and fingerprint(destination)!=digest:
                raise RuntimeError('Existing destination differs; restore into a clean deployment')
            pending.append((destination,data))
        for dest,data in pending:
            if not dest.exists():
                dest.parent.mkdir(parents=True,exist_ok=True)
                fd,temporary=tempfile.mkstemp(dir=dest.parent,prefix='.restore-')
                try:
                    with os.fdopen(fd,'wb') as stream:
                        stream.write(data);stream.flush();os.fsync(stream.fileno())
                    if dest.exists():
                        if fingerprint(dest)!=hashlib.sha256(data).hexdigest():
                            raise RuntimeError('Destination changed during restore; preserved concurrent data')
                    else:os.replace(temporary,dest)
                finally:
                    if os.path.exists(temporary):os.unlink(temporary)
        return {'restored':len(pending),'workbook':str(workbook_path())}

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('mode',choices=['export','restore']);parser.add_argument('path',type=Path);args=parser.parse_args()
    print(json.dumps(export(args.path) if args.mode=='export' else restore(args.path),ensure_ascii=False,indent=2))
