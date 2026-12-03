"""Single-writer workbook storage, local backups and honest sync status."""
import contextlib
import hashlib
import os
import shutil
import tempfile
from pathlib import Path
from .common import ROOT, atomic_json, file_lock, now, workbook_path


def fingerprint(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).exists() else None


def preflight(path):
    path = Path(path)
    if (path.parent / ('~$' + path.name)).exists():
        raise RuntimeError('Workbook is open in Excel; existing data preserved')
    conflicts = [p for p in path.parent.glob(path.stem + '*')
                 if p != path and any(s in p.name.lower() for s in ('conflict', 'conflicted', '충돌'))]
    if conflicts:
        raise RuntimeError('Workbook sync conflict requires reconciliation')


@contextlib.contextmanager
def transaction(path, allow_missing=False):
    path = Path(path)
    # Drive must be mounted and the workbook migrated explicitly. Never silently
    # recreate an empty workbook when a sync drive goes offline.
    if not allow_missing and os.environ.get('BRIEFING_WORKBOOK_PATH') and path == workbook_path() and not path.is_file():
        raise RuntimeError('Configured workbook unavailable; restore/mount it before running')
    path.parent.mkdir(parents=True, exist_ok=True)
    with file_lock(path.parent / ('.' + path.name + '.writer.lock')):
        preflight(path)
        yield


def save(wb, path):
    path = Path(path)
    preflight(path)
    expected = getattr(wb, '_briefing_source_hash', None)
    if fingerprint(path) != expected:
        raise RuntimeError('Workbook changed since read; refusing to overwrite concurrent edits')
    descriptor, temp = tempfile.mkstemp(dir=path.parent, prefix='.tmp-', suffix='.xlsx')
    os.close(descriptor)
    try:
        wb.save(temp)
        import zipfile
        with zipfile.ZipFile(temp) as archive:
            if archive.testzip() or 'xl/workbook.xml' not in archive.namelist():
                raise RuntimeError('Workbook validation failed before commit')
        with open(temp, 'r+b') as stream:
            os.fsync(stream.fileno())
        preflight(path)
        if fingerprint(path) != expected:
            raise RuntimeError('Workbook changed during save; refusing concurrent overwrite')
        if expected:
            backup = ROOT / 'outputs/backups' / (expected + '.xlsx')
            backup.parent.mkdir(parents=True, exist_ok=True)
            if not backup.exists():
                shutil.copy2(path, backup)
            if fingerprint(backup) != expected:
                raise RuntimeError('Backup verification failed; original workbook preserved')
        os.replace(temp, path)
        atomic_json(ROOT / 'state/workbook-sync.json', {
            'time': now().isoformat(), 'path': str(path), 'sha256': fingerprint(path),
            'local_save': 'Success', 'cloud_sync': 'Unverified',
            'note': 'Local sync-folder write is not proof of remote Google Drive sync.'})
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def migrate(source, destination):
    """Byte-for-byte initial copy; never replace an existing destination."""
    source, destination = Path(source), Path(destination)
    if not destination.is_absolute() or not source.is_file():
        raise ValueError('Use an existing source and absolute destination')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with transaction(destination, allow_missing=True):
        if destination.exists():
            if fingerprint(source) != fingerprint(destination):
                raise RuntimeError('Destination already exists with different data; merge manually')
        else:
            with destination.open('xb') as output, source.open('rb') as input_stream:
                shutil.copyfileobj(input_stream, output)
                output.flush(); os.fsync(output.fileno())
        if fingerprint(source) != fingerprint(destination):
            raise RuntimeError('Migration checksum mismatch; retain original')
    return {'source_retained': True, 'sha256': fingerprint(destination), 'path': str(destination)}
