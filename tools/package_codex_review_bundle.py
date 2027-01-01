"""Create a safe, reproducible HMS review bundle. Default mode is manifest-only.

Excludes Git metadata, virtual environments, dependencies, databases (including
WAL/SHM), credentials, full original works / raw extractions, historical review
reports and runtime caches. The bundle keeps the changed code and necessary
sources, Git commit list and diff, concise test results, delivery notes,
SHA256 integrity manifest and optional token statistics.
"""
import argparse, hashlib, json, shlex, subprocess, zipfile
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


def _is_excluded(rel, name):
    """True if a path (given by its rel parts + basename) hits sensitive rules."""
    if any(part in EXCLUDE_PARTS for part in rel.parts):
        return True
    if rel.as_posix().startswith(EXCLUDE_REL_PREFIXES) or name in EXCLUDE_NAMES:
        return True
    low = name.lower()
    if low.startswith('.env') and low not in ('.env.example', '.env.sample'):
        return True
    return Path(name).suffix.lower() in EXCLUDE_SUFFIXES


def allowed(path):
    rel = path.relative_to(ROOT)
    return not _is_excluded(rel, path.name)


# Suffixes explicitly permitted for --include artifacts (review logs/summaries).
INCLUDE_ALLOWED_SUFFIXES = {'.json', '.txt', '.log', '.sha256', '.png'}
# Directory parts that are never acceptable even for an explicit include.
_INCLUDE_FORBIDDEN_PARTS = EXCLUDE_PARTS


def resolve_include(item, temp_root):
    """Resolve an explicit --include to a real path inside the allowed root.

    Fails closed (non-zero exit + clear reason) when the file is missing,
    resolves outside the allowed root (e.g. via symlink escape), lands in a
    sensitive directory, or has a disallowed suffix. Never silently skips or
    downgrades. Returns (resolved_path, relative_path_within_temp_root).
    """
    p = Path(item).resolve()
    if not p.is_file():
        raise SystemExit(f'include rejected: not an existing file: {item}')
    try:
        rel = p.relative_to(temp_root)
    except ValueError:
        raise SystemExit(
            f'include rejected: resolves outside allowed root {temp_root}: {item}')
    if any(part in _INCLUDE_FORBIDDEN_PARTS for part in rel.parts):
        raise SystemExit(
            f'include rejected: path contains a sensitive directory: {item}')
    low = p.name.lower()
    if (low.startswith('.env') and low not in ('.env.example', '.env.sample')) \
            or p.name in EXCLUDE_NAMES:
        raise SystemExit(
            f'include rejected: hits sensitive exclusion rules: {item}')
    if p.suffix.lower() not in INCLUDE_ALLOWED_SUFFIXES:
        raise SystemExit(
            f'include rejected: suffix not allowed {p.suffix!r} for: {item}')
    return p, rel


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


def _git_text(*args):
    """Run git with literal (unquoted) paths; raises on failure so safety scans fail closed."""
    return subprocess.check_output(
        ['git', '-c', 'core.quotepath=false', '-C', str(ROOT), *args],
        text=True, encoding='utf-8', errors='replace')


def _paths_from_diff(text):
    """Extract repo-relative paths touched by a git diff (headers only, not body content)."""
    paths = set()
    for line in text.splitlines():
        if line.startswith('diff --git '):
            try:
                parts = shlex.split(line, posix=True)
            except ValueError:
                parts = line.split()
            for p in parts[2:4]:
                if p.startswith('a/') or p.startswith('b/'):
                    paths.add(p[2:])
        elif line[:4] in ('--- ', '+++ '):
            p = line[4:].strip()
            if p == '/dev/null':
                continue
            if p.startswith('a/') or p.startswith('b/'):
                p = p[2:]
            paths.add(p)
    return paths


def _paths_from_status(text):
    """Extract repo-relative paths from `git status --short` (handles renames + quotes)."""
    paths = set()
    for line in text.splitlines():
        if len(line) < 4:
            continue
        rest = line[3:]
        for seg in rest.split(' -> '):
            seg = seg.strip()
            if not seg:
                continue
            try:
                toks = shlex.split(seg, posix=True)
            except ValueError:
                toks = [seg]
            paths.update(toks)
    return paths


def _forbidden_paths(paths):
    """Return paths that hit the same exclusion rules applied to explicit includes."""
    bad = []
    for raw in paths:
        if not raw:
            continue
        rel = raw.replace('\\', '/')
        while rel.startswith('./'):
            rel = rel[2:]
        name = rel.rsplit('/', 1)[-1]
        if _is_excluded(Path(rel), name):
            bad.append(rel)
    return sorted(set(bad))


def assert_git_material_safe(base):
    """Fail closed when any git-sourced delivery material references a forbidden path.

    Scans the full base..HEAD commit history (catches a sensitive file committed and
    later deleted), the working-tree diff, and status. Paths are evaluated with the
    same exclusion rules as explicit --include entries; a git failure is treated as
    'cannot safely determine' and also rejects the bundle.
    """
    try:
        history = _git_text('log', '--name-only', '--pretty=format:',
                            f'{base}..HEAD') if base else ''
        status = _git_text('status', '--short')
        diff_commit = _git_text('diff', f'{base}..HEAD') if base else ''
        diff_work = _git_text('diff')
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        raise SystemExit(f'bundle rejected: cannot safely scan git material: {e}')
    touched = set(p.strip() for p in history.splitlines() if p.strip())
    touched.update(_paths_from_status(status))
    touched.update(_paths_from_diff(diff_commit))
    touched.update(_paths_from_diff(diff_work))
    bad = _forbidden_paths(touched)
    if bad:
        raise SystemExit(
            'bundle rejected: git material references forbidden/sensitive path(s): '
            + ', '.join(bad))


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
    assert_git_material_safe(a.base)
    data = manifest(a.base)
    temp_root = (ROOT.parent / 'HMS-Temp-Data').resolve()
    allowed_extra = []
    for item in a.include:
        p, rel = resolve_include(item, temp_root)
        allowed_extra.append((p, rel))
    for p, rel in allowed_extra:
        data['files'].append({'path': 'HMS-Temp-Data/' + rel.as_posix(),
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
            if item.get('explicit_temp_artifact'):
                rel = item['path'][len('HMS-Temp-Data/'):]
                src = temp_root / rel
            else:
                src = ROOT / item['path']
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
