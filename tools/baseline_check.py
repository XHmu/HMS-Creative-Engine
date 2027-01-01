#!/usr/bin/env python3
"""Read-only version and development baseline check (HMS-VERSION-001).

Shows the current workspace, branch/HEAD, uncommitted files, product VERSION,
and BASELINE.json; compares the current task baseline with --expected (or
HMS_EXPECTED_BASELINE). Since HMS-RELEASE-001 task A, the authoritative
baseline is located via the record in the actual authoritative workspace
(e.g. Source), not merely the local BASELINE.json: the three concepts
(authoritative baseline / current workspace / task-specified baseline) are
checked separately. A new task whose HEAD is neither a descendant of the
authoritative baseline nor a registered authorized candidate fails; when the
authoritative record cannot be verified the check does not fake a pass.
Never modifies files, branches or the working tree.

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


def _resolve_authoritative_workspace(root, baseline):
    """Locate the authoritative workspace record (actual Source), read-only."""
    name = baseline.get("authoritative_workspace")
    if not name:
        return None, "BASELINE.json 缺少 authoritative_workspace 字段，无法定位权威记录"
    searched = []
    if root.name == name:
        searched.append(root)
    sibling = root.parent / name
    searched.append(sibling)
    for path in searched:
        if (path / "BASELINE.json").is_file():
            return path, None
    return None, (
        f"权威工作区 {name} 中未找到 BASELINE.json（查找过: "
        + "；".join(str(p) for p in searched)
        + "），无法核实权威基线"
    )


def _candidate_match(baseline, branch, head):
    """Return the registered pending candidate matching branch/HEAD, if any."""
    if not isinstance(baseline, dict):
        return None
    for item in baseline.get("pending_candidates") or []:
        if head and item.get("commit") and head == item.get("commit"):
            return item
        if branch and item.get("branch") == branch:
            return item
    return None


def check(workspace=".", expected=None, authoritative_workspace=""):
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
    expected_matched = False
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
            expected_matched = True
            add("PASS", f"当前任务指定基线已匹配: {expected}")
        else:
            add("FAIL", f"当前任务指定基线不一致: 指定 {expected}，实际 branch={branch} head={head}")
            result["ok"] = False

    # 权威基线核验（HMS-RELEASE-001 任务A）：以实际权威工作区中的记录为准，
    # 区分权威基线 / 当前工作区 / 任务指定基线三者。
    aws_path, aws_record, aws_error = None, None, None
    if authoritative_workspace:
        p = Path(authoritative_workspace)
        if (p / "BASELINE.json").is_file():
            aws_path = p
        else:
            aws_error = f"指定的权威工作区缺少 BASELINE.json: {p}"
    elif isinstance(baseline, dict):
        aws_path, aws_error = _resolve_authoritative_workspace(root, baseline)
    if aws_path is not None:
        aws_record, aws_error = _read_baseline(aws_path)

    if aws_record is not None:
        result["authoritative_workspace"] = str(aws_path)
        confirmed = aws_record.get("confirmed_baseline_commit") or ""
        add("PASS", (
            f"权威记录（实际 {aws_record.get('authoritative_workspace', aws_path.name)}）: "
            f"{aws_record.get('authoritative_branch', '?')} @ {confirmed[:12] or '?'} · "
            f"更新 {aws_record.get('baseline_updated_at', '?')}"
        ))
        rc, aws_branch, _ = _git(aws_path, "rev-parse", "--abbrev-ref", "HEAD")
        _, aws_head, _ = _git(aws_path, "rev-parse", "HEAD")
        if aws_head:
            if confirmed and aws_head.strip() != confirmed:
                add("WARNING", (
                    f"权威工作区实际 HEAD ({aws_head[:12]}) 与记录基线 ({confirmed[:12]}) 不一致，"
                    "需协调侧核实后更新权威记录"
                ))
            else:
                add("INFO", f"权威工作区实际状态: branch={aws_branch} head={aws_head[:12]}")
        if isinstance(baseline, dict):
            cur_triple = (
                baseline.get("authoritative_workspace"),
                baseline.get("authoritative_branch"),
                baseline.get("confirmed_baseline_commit"),
            )
            aws_triple = (
                aws_record.get("authoritative_workspace"),
                aws_record.get("authoritative_branch"),
                aws_record.get("confirmed_baseline_commit"),
            )
            if cur_triple != aws_triple:
                add("WARNING", "当前工作区 BASELINE.json 的权威基线字段与权威记录不一致（可能为过时基线）")
        if head and confirmed:
            if head == confirmed:
                add("PASS", "当前 HEAD 即为权威基线提交")
            else:
                rc, _, _ = _git(root, "merge-base", "--is-ancestor", confirmed, head)
                cand = _candidate_match(aws_record, branch, head) or _candidate_match(baseline, branch, head)
                if rc == 0:
                    add("PASS", "当前 HEAD 包含权威基线")
                elif cand is not None:
                    add("INFO", (
                        f"当前位于已登记专项候选（{cand.get('branch')} · {cand.get('status')}），"
                        "继续使用其指定基线，不强制切换"
                    ))
                else:
                    add("FAIL", (
                        f"当前 HEAD ({head[:12]}) 既未基于权威基线 {confirmed[:12]}，"
                        "也不是已登记的授权候选，不得作为新任务起点"
                    ))
                    result["ok"] = False
        elif head and not confirmed:
            add("WARNING", "权威记录缺少 confirmed_baseline_commit，无法核实继承关系")
    else:
        cand = _candidate_match(baseline, branch, head) if isinstance(baseline, dict) else None
        if expected_matched:
            add("WARNING", (
                "无法核实权威基线（权威工作区缺少可读的权威记录）；任务指定基线已匹配，"
                "按已授权的执行中任务继续使用其指定基线"
            ))
        elif cand is not None:
            add("WARNING", (
                f"无法核实权威基线（{aws_error}）；当前位于已登记专项候选"
                f"（{cand.get('branch')} · {cand.get('status')}），继续使用其指定基线"
            ))
        else:
            add("FAIL", f"无法核实权威基线: {aws_error}")
            result["ok"] = False

    if version:
        add("INFO", "前端显示版本来自 /api/health（读取 VERSION 文件）；源码标识与未提交状态一并返回")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description="只读检查 HMS 产品版本与开发基线")
    parser.add_argument("--workspace", default=".", help="工作区目录，默认当前目录")
    parser.add_argument("--expected", default="", help="任务指定基线（提交 SHA 或分支名）；默认读取 HMS_EXPECTED_BASELINE")
    parser.add_argument(
        "--authoritative-workspace", default="",
        help="权威工作区目录（默认按 BASELINE.json 的 authoritative_workspace 自动定位，如同级 Source）",
    )
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)
    result = check(args.workspace, args.expected, args.authoritative_workspace)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for item in result["checks"]:
            print(f"{item['level']:<7} {item['text']}")
        print("RESULT  " + ("OK" if result["ok"] else "FAIL"))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
