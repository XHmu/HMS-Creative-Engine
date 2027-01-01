#!/usr/bin/env python3
"""Read-only version and development baseline check (HMS-VERSION-001).

Shows the current workspace, branch/HEAD, uncommitted files, product VERSION,
and BASELINE.json; compares the current task baseline with --expected (or
HMS_EXPECTED_BASELINE). Never modifies files, branches or the working tree.

Exit codes: 0 = consistent (warnings allowed), 2 = mismatch / missing data.
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


def _git(root, *args):
    try:
        done = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10,
        )
        return done.returncode, done.stdout.strip(), done.stderr.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, "", str(exc)


def _read_version(root):
    path = root / "VERSION"
    if not path.is_file():
        return None, f"缺少 VERSION 文件: {path}"
    value = path.read_text(encoding="utf-8").strip()
    if not value:
        return None, "VERSION 文件为空"
    return value, None


def _read_baseline(root):
    path = root / "BASELINE.json"
    if not path.is_file():
        return None, f"缺少 BASELINE.json: {path}"
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except (ValueError, json.JSONDecodeError) as exc:
        return None, f"BASELINE.json 无法解析: {exc}"


def check(workspace=".", expected=None):
    root = Path(workspace).resolve()
    messages = []
    result = {
        "workspace": str(root), "ok": True, "expected_baseline": expected or None,
        "version": None, "branch": None, "head": None, "dirty_files": [],
        "baseline": None, "checks": messages,
    }

    def add(level, text):
        messages.append({"level": level, "text": text})

    version, error = _read_version(root)
    result["version"] = version
    if error:
        add("FAIL", error)
        result["ok"] = False
    else:
        add("PASS", f"产品版本 (VERSION): {version}")

    baseline, error = _read_baseline(root)
    result["baseline"] = baseline
    if error:
        add("FAIL", error)
        result["ok"] = False
    else:
        add("PASS", (
            f"权威基线: {baseline.get('authoritative_workspace', '?')} / "
            f"{baseline.get('authoritative_branch', '?')} @ "
            f"{baseline.get('confirmed_baseline_commit', '?')} · 更新 {baseline.get('baseline_updated_at', '?')}"
        ))
        add("INFO", (
            f"版本基线: 最新已验收 {baseline.get('latest_accepted_product_version', '未知')} · "
            f"当前开发 {baseline.get('development_version', '未知')}"
        ))
        schema = baseline.get("schema_requirements") or {}
        add("INFO", f"Schema 要求: 正式 {schema.get('formal', '未知')} / 临时 {schema.get('temp', '未知')}")
        if version and baseline.get("development_version") and version != baseline.get("development_version"):
            add("WARNING", f"VERSION ({version}) 与 BASELINE.json development_version ({baseline.get('development_version')}) 不一致")

    branch, head, dirty = None, None, []
    rc, out, _ = _git(root, "rev-parse", "--is-inside-work-tree")
    if rc == 0 and out.strip() == "true":
        rc, branch, _ = _git(root, "rev-parse", "--abbrev-ref", "HEAD")
        rc, head, _ = _git(root, "rev-parse", "HEAD")
        rc, status, _ = _git(root, "status", "--porcelain")
        if rc == 0:
            dirty = [line for line in status.splitlines() if line.strip()]
        result["branch"], result["head"], result["dirty_files"] = branch, head, dirty
        if head:
            add("INFO", f"当前工作区: branch={branch} head={head}")
        else:
            add("WARNING", "当前工作区没有可读取的 Git HEAD")
        if dirty:
            preview = "；".join(line.strip() for line in dirty[:8])
            more = f" 等共 {len(dirty)} 项" if len(dirty) > 8 else ""
            add("WARNING", f"存在未提交文件（运行产物可能与已提交源码不一致）: {preview}{more}")
        else:
            add("PASS", "工作区干净（无未提交文件）")
    else:
        add("WARNING", "当前目录不是 Git 工作区，无法核对分支/HEAD")

    expected = (expected or os.environ.get("HMS_EXPECTED_BASELINE", "")).strip()
    if expected:
        result["expected_baseline"] = expected
        matched = False
        if head and (expected == head or (len(expected) >= 7 and head.startswith(expected)) or expected == branch):
            matched = True
        elif head:
            rc, resolved, _ = _git(root, "rev-parse", "--verify", "--quiet", f"{expected}^{{commit}}")
            if rc == 0 and resolved.strip() == head:
                matched = True
        if matched:
            add("PASS", f"当前任务指定基线已匹配: {expected}")
        else:
            add("FAIL", f"当前任务指定基线不一致: 指定 {expected}，实际 branch={branch} head={head}")
            result["ok"] = False
    elif baseline and head:
        confirmed = baseline.get("confirmed_baseline_commit") or ""
        if confirmed:
            rc, _, _ = _git(root, "cat-file", "-e", f"{confirmed}^{{commit}}")
            if rc != 0:
                add("WARNING", f"当前仓库不包含权威基线提交 {confirmed}（可能为独立浅历史或尚未获取）")
            elif head == confirmed:
                add("PASS", f"当前 HEAD 即为权威基线提交 {confirmed}")
            else:
                rc, _, _ = _git(root, "merge-base", "--is-ancestor", confirmed, head)
                if rc == 0:
                    add("PASS", f"当前 HEAD 包含权威基线 {confirmed}")
                else:
                    add("WARNING", f"当前 HEAD 不是权威基线 {confirmed} 的后代，可能缺少最新集成成果")
        for item in baseline.get("pending_candidates") or []:
            candidate_commit = item.get("commit")
            if head and candidate_commit and head == candidate_commit:
                add("INFO", f"当前 HEAD 匹配待集成候选: {item.get('branch')} ({item.get('status')})")
            elif branch and item.get("branch") == branch:
                add("INFO", f"当前位于待集成候选分支: {branch} ({item.get('status')})")

    if version:
        add("INFO", "前端显示版本来自 /api/health（读取 VERSION 文件）；源码标识与未提交状态一并返回")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description="只读检查 HMS 产品版本与开发基线")
    parser.add_argument("--workspace", default=".", help="工作区目录，默认当前目录")
    parser.add_argument("--expected", default="", help="任务指定基线（提交 SHA 或分支名）；默认读取 HMS_EXPECTED_BASELINE")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)
    result = check(args.workspace, args.expected)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for item in result["checks"]:
            print(f"{item['level']:<7} {item['text']}")
        print("RESULT  " + ("OK" if result["ok"] else "FAIL"))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
