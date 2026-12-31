"""Create a safe, reproducible HMS review bundle. Default mode is manifest-only.

Excludes Git metadata, virtual environments, dependencies, databases (including
WAL/SHM), credentials, full original works / raw extractions, historical review
reports and runtime caches. The bundle keeps the changed code and necessary
sources, Git commit list and diff, concise test results, delivery notes,
SHA256 integrity manifest and optional token statistics.
"""
import argparse, hashlib, json, subprocess, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
EXCLUDE_PARTS = {
    '.git', '.venv', 'node_modules', 'data', 'HMS-Temp-Data', 'canon-index',
    'Raw', 'Assets', 'Archive', 'Staging', 'Runtime', 'Automation', '.aws',
    '__pycache__', '.pytest_cache', '.mypy_cache', '.ruff_cache', 'coverage',
    'htmlcov', 'secrets', 'credentials', 'HMS-Creative-Engine-0.6.0',
    'Historical Version', 'Orca-Test', 'int-verify',
}
EXCLUDE_SUFFIXES = {
    '.db', '.sqlite', '.sqlite3', '.db-wal', '.db-shm', '.sqlite-wal', '.sqlite-shm',
    '.sqlite-journal', '.pem', '.key', '.env', '.bak', '.backup', '.log', '.zip',
    '.pyc', '.pyo', '.tsbuildinfo',
}
EXCLUDE_REL_PREFIXES = ('docs/review/',)
EXCLUDE_NAMES = {'HMS-GIT-NETWORK-DEV-001-report.md', 'HMS-SCHEMA-002-progress.md'}


def allowed(path):
    rel = path.relative_to(ROOT)
    posix = rel.as_posix()
    if any(part in EXCLUDE_PARTS for part in rel.parts):
        return False
    if posix.startswith(EXCLUDE_REL_PREFIXES) or path.name in EXCLUDE_NAMES:
        return False
    name = path.name.lower()
    if name.startswith('.env') and name not in ('.env.example', '.env.sample'):
        return False
    return path.suffix.lower() not in EXCLUDE_SUFFIXES


def files():
    selected = []
    for p in ROOT.rglob('*'):
        if p.is_file() and allowed(p):
            selected.append(p)
    return sorted(selected)


def _git(*args):
    try:
        return subprocess.check_output(['git', '-C', str(ROOT), *args],
                                       text=True, encoding='utf-8', errors='replace')
    except (subprocess.CalledProcessError, FileNotFoundError):
        return ''


def git_artifacts(base):
    """Commit list, code diff and status for this round."""
    commits = _git('log', '--oneline', '--decorate', '-20')
    diff = _git('diff', f'{base}..HEAD') if base else ''
    if not diff:
        diff = _git('diff', 'HEAD')
    uncommitted = _git('diff')
    status = _git('status', '--short')
    return {
        'git/commits.txt': commits,
        'git/diff.patch': diff,
        'git/uncommitted.patch': uncommitted,
        'git/status.txt': status,
    }


def manifest(base=None):
    result = []
    for p in files():
        result.append({'path': str(p.relative_to(ROOT)).replace('\\', '/'),
                       'sha256': hashlib.sha256(p.read_bytes()).hexdigest(),
                       'size': p.stat().st_size})
    return {
        'root': str(ROOT),
        'files': result,
        'git': {
            'branch': _git('branch', '--show-current').strip(),
            'head': _git('rev-parse', 'HEAD').strip(),
            'status': _git('status', '--short').splitlines(),
        },
        'artifacts': [],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--output', type=Path)
    ap.add_argument('--manifest', type=Path)
    ap.add_argument('--include', action='append', default=[])
    ap.add_argument('--base', default='', help='Git base commit for commit list and diff')
    ap.add_argument('--test-summary', type=Path)
    ap.add_argument('--notes', type=Path)
    ap.add_argument('--tokens', type=Path)
    a = ap.parse_args()
    data = manifest(a.base)
    temp_root = (ROOT.parent / 'HMS-Temp-Data').resolve()
    allowed_extra = []
    for item in a.include:
        p = Path(item).resolve()
        if not p.is_file() or temp_root not in p.parents or p.suffix.lower() not in ('.json', '.txt', '.log', '.sha256', '.png') or p.suffix.lower() in ('.db', '.sqlite', '.sqlite3'):
            raise SystemExit('include must be one explicit JSON/log/SHA256 file under HMS-Temp-Data')
        allowed_extra.append(p)
    for p in allowed_extra:
        data['files'].append({'path': 'HMS-Temp-Data/' + p.name,
                              'sha256': hashlib.sha256(p.read_bytes()).hexdigest(),
                              'size': p.stat().st_size, 'explicit_temp_artifact': True})
    artifacts = git_artifacts(a.base)
    for path, value in (('tests/summary.txt', a.test_summary),
                        ('DELIVERY.md', a.notes), ('tokens.json', a.tokens)):
        if value:
            artifacts[path] = value.read_text(encoding='utf-8')
    for path, content in artifacts.items():
        encoded = content.encode('utf-8')
        data['artifacts'].append({'path': path, 'sha256': hashlib.sha256(encoded).hexdigest(),
                                  'size': len(encoded)})
    if a.manifest:
        a.manifest.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf8')
    if not a.output:
        print(json.dumps(data, ensure_ascii=True, indent=2))
        return 0
    out = a.output.resolve()
    allowed_root = temp_root
    if allowed_root not in out.parents:
        raise SystemExit('output must be under HMS-Temp-Data')
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for item in data['files']:
            src = ROOT / item['path'] if not item.get('explicit_temp_artifact') else temp_root / Path(item['path']).name
            z.write(src, 'HMS-review/' + item['path'])
        for path, content in artifacts.items():
            z.writestr('HMS-review/' + path, content)
        z.writestr('HMS-review/manifest.json', json.dumps(data, ensure_ascii=False, indent=2))
    print(json.dumps({'output': str(out), 'sha256': hashlib.sha256(out.read_bytes()).hexdigest(),
                      'files': len(data['files']) + len(artifacts) + 1,
                      'git_files': sum('.git/' in x['path'] for x in data['files'])}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
