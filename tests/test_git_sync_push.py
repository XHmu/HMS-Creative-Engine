import os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / 'tools' / 'git-sync.ps1'
POWERSHELL = 'powershell.exe'


def _dec(b):
    if not b:
        return ''
    for enc in ('utf-8', 'gbk'):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return b.decode('utf-8', 'replace')


def run_ps(script_repo, *args):
    tool = script_repo / 'tools' / 'git-sync.ps1'
    r = subprocess.run(
        [POWERSHELL, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(tool), *args],
        capture_output=True)
    return subprocess.CompletedProcess(r.args, r.returncode, _dec(r.stdout), _dec(r.stderr))


def git(repo, *args, check=True):
    r = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise AssertionError(f'git {args} failed: {r.stderr}')
    return r


class GitSyncPushTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='hms-gitsync-'))
        self.remote = self.tmp / 'remote.git'
        self.repo = self.tmp / 'work'
        subprocess.run(['git', 'init', '--bare', '-q', str(self.remote)], check=True)
        self.repo.mkdir()
        git(self.repo, 'init', '-q')
        git(self.repo, 'config', 'user.name', 'hms-test')
        git(self.repo, 'config', 'user.email', 'hms@test')
        git(self.repo, 'remote', 'add', 'origin', str(self.remote))
        (self.repo / 'tools').mkdir()
        shutil.copy2(TOOL, self.repo / 'tools' / 'git-sync.ps1')
        (self.repo / 'README.md').write_text('init\n', encoding='utf-8')
        git(self.repo, 'add', 'README.md', 'tools/git-sync.ps1')
        git(self.repo, 'commit', '-q', '-m', 'init')
        git(self.repo, 'branch', '-M', 'main')
        git(self.repo, 'push', '-q', 'origin', 'main')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _feature(self, name='feat'):
        git(self.repo, 'checkout', '-q', '-b', name)
        (self.repo / 'feature.txt').write_text('ok\n', encoding='utf-8')
        git(self.repo, 'add', 'feature.txt')
        git(self.repo, 'commit', '-q', '-m', 'feature')

    def test_clean_push_succeeds(self):
        self._feature()
        r = run_ps(self.repo, 'push')
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        remote_head = git(self.remote, 'rev-parse', 'feat').stdout.strip()
        local_head = git(self.repo, 'rev-parse', 'feat').stdout.strip()
        self.assertEqual(remote_head, local_head)

    def test_forbidden_path_in_push_is_rejected(self):
        self._feature()
        (self.repo / 'data').mkdir()
        (self.repo / 'data' / 'leak.txt').write_text('secret\n', encoding='utf-8')
        git(self.repo, 'add', 'data/leak.txt')
        git(self.repo, 'commit', '-q', '-m', 'add forbidden')
        remote_has = git(self.remote, 'rev-parse', '--verify', '--quiet', 'refs/heads/feat', check=False)
        self.assertNotEqual(remote_has.returncode, 0)
        r = run_ps(self.repo, 'push')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('禁止路径', r.stdout)
        remote_after = git(self.remote, 'rev-parse', '--verify', '--quiet', 'refs/heads/feat', check=False)
        self.assertNotEqual(remote_after.returncode, 0, 'forbidden commit must not reach remote')

    def test_forbidden_path_committed_then_deleted_is_rejected(self):
        self._feature()
        (self.repo / 'data').mkdir()
        (self.repo / 'data' / 'leak.txt').write_text('secret\n', encoding='utf-8')
        git(self.repo, 'add', 'data/leak.txt')
        git(self.repo, 'commit', '-q', '-m', 'add forbidden')
        git(self.repo, 'rm', '-q', 'data/leak.txt')
        git(self.repo, 'commit', '-q', '-m', 'remove forbidden')
        remote_has = git(self.remote, 'rev-parse', '--verify', '--quiet', 'refs/heads/feat', check=False)
        self.assertNotEqual(remote_has.returncode, 0)
        r = run_ps(self.repo, 'push')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('禁止路径', r.stdout)
        remote_after = git(self.remote, 'rev-parse', '--verify', '--quiet', 'refs/heads/feat', check=False)
        self.assertNotEqual(remote_after.returncode, 0, 'forbidden history must not reach remote')

    def test_push_other_branch_rejected_fail_closed(self):
        self._feature('feat-a')
        git(self.repo, 'checkout', '-q', '-b', 'feat-b')
        r = run_ps(self.repo, 'push', '-Branch', 'feat-a')
        self.assertEqual(r.returncode, 5, r.stdout)
        self.assertIn('仅允许推送当前分支', r.stdout)

    def test_dirty_workspace_rejected(self):
        self._feature()
        (self.repo / 'dirty.txt').write_text('uncommitted\n', encoding='utf-8')
        git(self.repo, 'add', 'dirty.txt')
        r = run_ps(self.repo, 'push')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('未提交改动', r.stdout)

    def test_main_push_rejected(self):
        r = run_ps(self.repo, 'push')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('main', r.stdout)


if __name__ == '__main__':
    unittest.main()
