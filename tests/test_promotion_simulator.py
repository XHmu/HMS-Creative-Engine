"""Protected execution simulator tests (受保护执行模拟器-合同 §5).

Builds a throwaway Schema 9 staging DB + a formal-compatible sandbox from the
pilot fixture, inserts representative staging assets, and drives
``tools.promote_staging_to_formal.run_simulation`` to verify: single-candidate
single-transaction promotion+audit write, already_applied no-op, revision/content
conflict 409, ROLLBACK with no half-state on injected failure, blocked candidate
not written, protected-path rejection (pre-connect), missing-auth rejection, and
production/staging databases untouched. The production DB is only ever opened
read-only to assert it is unchanged.
"""
import hashlib
import json
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from backend.app.core.config import PROJECT_ROOT, shared_data_dir
from backend.app.services import storage
from tools import promote_staging_to_formal as psf
from tools.migrate_schema9_temp import copy_and_migrate

SOURCE = Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
PROD_DB = shared_data_dir(PROJECT_ROOT) / "hms.db"

AUTH = dict(principal_id="u123", role="promotion_approver", auth_source="feishu",
            authenticated_at="2026-12-31T00:00:00+00:00", approval_reference="APP-1")


def _snapshot(path: Path) -> dict:
    return {"size": path.stat().st_size, "mtime": path.stat().st_mtime,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def _insert_asset(db, pkg, aid, unit, kind, lid, orig, srefs, rcands):
    db.execute(
        "INSERT INTO staging_assets(asset_id,package_sha256,unit,kind,local_id,chapters_json,"
        "source_refs_json,reference_candidates_json,locator_json,original_payload_json,row_sha256) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (aid, pkg, unit, kind, lid, "[]", json.dumps(srefs, ensure_ascii=False),
         json.dumps(rcands, ensure_ascii=False), "{}", json.dumps(orig, ensure_ascii=False), "c" * 64))


def _insert_rev(db, aid, rev, cand, disp, reason):
    db.execute(
        "INSERT INTO staging_asset_revisions(asset_id,revision,candidate_json,disposition,reason,edited_by,edited_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (aid, rev, json.dumps(cand, ensure_ascii=False), disp, reason, "fixture", "2026-12-31T00:00:00+00:00"))


class PromotionSimulatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name)
        cls.staging_db = cls.root / "staging.db"
        cls.base_sandbox = cls.root / "base_sandbox.db"
        copy_and_migrate(SOURCE, cls.staging_db, include_staging=True)
        copy_and_migrate(SOURCE, cls.base_sandbox, include_staging=False)
        with closing(sqlite3.connect(cls.staging_db)) as db:
            cls.entity_id = db.execute("SELECT id FROM entities ORDER BY id LIMIT 1").fetchone()[0]
            cls.other_entity_id = db.execute(
                "SELECT id FROM entities WHERE id != ? ORDER BY id LIMIT 1", (cls.entity_id,)).fetchone()[0]
            cls.source_id = db.execute("SELECT id FROM source_references ORDER BY id LIMIT 1").fetchone()[0]
            pkg = "e" * 64
            db.execute("INSERT INTO staging_packages(sha256,package_name,asset_schema,source_book_sha256,row_count,imported_at) VALUES(?,?,?,?,?,?)",
                       (pkg, "sim-fixture", "test", None, 3, "2026-12-31T00:00:00+00:00"))
            _insert_asset(db, pkg, "char-ready", "batch-s", "character", "lcr", {"name": "甲"}, [{"source_id": cls.source_id}], [])
            _insert_rev(db, "char-ready", 1, {"name": "甲", "gender": "女"}, "accepted", "ok")
            db.execute("INSERT INTO staging_entity_resolutions(asset_id,revision,role,position,original_label,target_entity_id,status,reason) VALUES(?,?,?,?,?,?,?,?)",
                       ("char-ready", 1, "primary", 0, "甲", cls.entity_id, "confirmed", "match"))
            _insert_asset(db, pkg, "char-unmapped", "batch-s", "character", "lu", {"name": "乙"}, [{"source_id": cls.source_id}], [])
            _insert_rev(db, "char-unmapped", 1, {"name": "乙", "weird_field": 1}, "accepted", "ok")
            db.execute("INSERT INTO staging_entity_resolutions(asset_id,revision,role,position,original_label,target_entity_id,status,reason) VALUES(?,?,?,?,?,?,?,?)",
                       ("char-unmapped", 1, "primary", 0, "乙", cls.entity_id, "confirmed", "match"))
            db.commit()
        cls.prod_snap = _snapshot(PROD_DB) if PROD_DB.is_file() else None
        cls.staging_snap = _snapshot(cls.staging_db)

    @classmethod
    def tearDownClass(cls):
        if cls.prod_snap is not None:
            assert _snapshot(PROD_DB) == cls.prod_snap, "正式库被修改！"
        cls._tmp.cleanup()

    def _fresh_sandbox(self, name: str) -> Path:
        target = self.root / name
        shutil.copyfile(self.base_sandbox, target)
        return target

    def _staging_copy(self, name: str) -> Path:
        # throwaway copy of the shared staging fixture so test-local INSERT/UPDATE
        # never mutates staging_snap (other tests assert staging is byte-identical)
        target = self.root / name
        shutil.copyfile(self.staging_db, target)
        return target

    def _entity_name(self, path: Path) -> str:
        with closing(storage.connect(path, readonly=True)) as c:
            return c.execute("SELECT name FROM entities WHERE id=?", (self.entity_id,)).fetchone()[0]

    def _audit_count(self, path: Path) -> int:
        with closing(storage.connect(path, readonly=True)) as c:
            if not psf._table_exists(c, "promotion_audits"):
                return 0
            return c.execute("SELECT count(*) FROM promotion_audits").fetchone()[0]

    def test_simulation_applies_promotion_and_audit_in_one_transaction(self):
        sandbox = self._fresh_sandbox("apply.db")
        before_name = self._entity_name(sandbox)
        report, code = psf.run_simulation(
            staging_db=self.staging_db, sandbox_db=sandbox,
            selection_spec="asset_id=char-ready", manifest_path=None, expected_revisions=None,
            environment="sandbox", operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code, psf.EXIT_OK)
        cand = report["candidates"][0]
        self.assertEqual(cand["result"], "applied")
        self.assertEqual(cand["decision"], "ready")
        self.assertGreaterEqual(cand["rows_written"], 1)
        # promotion write landed: entity name changed to candidate value
        self.assertEqual(self._entity_name(sandbox), "甲")
        self.assertNotEqual(before_name, "甲")  # fixture sanity: actually changed something
        # audit row written with dry_run=0 / applied
        with closing(storage.connect(sandbox, readonly=True)) as c:
            row = c.execute("SELECT dry_run, result, decision, principal_id, operator, asset_id "
                            "FROM promotion_audits WHERE asset_id='char-ready'").fetchone()
        self.assertEqual(row["dry_run"], 0)
        self.assertEqual(row["result"], "applied")
        self.assertEqual(row["decision"], "ready")
        self.assertEqual(row["principal_id"], "u123")
        self.assertEqual(row["operator"], "dsh")
        self.assertEqual(self._audit_count(sandbox), 1)
        # staging untouched
        self.assertEqual(_snapshot(self.staging_db), self.staging_snap)

    def test_already_applied_is_no_op(self):
        sandbox = self._fresh_sandbox("noop.db")
        r1, c1 = psf.run_simulation(staging_db=self.staging_db, sandbox_db=sandbox,
                                    selection_spec="asset_id=char-ready", manifest_path=None,
                                    expected_revisions=None, environment="sandbox",
                                    operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(c1, psf.EXIT_OK)
        self.assertEqual(r1["candidates"][0]["result"], "applied")
        self.assertEqual(self._audit_count(sandbox), 1)
        # second run with identical content → no-op, no new row, entity unchanged
        name_after_first = self._entity_name(sandbox)
        sha_after_first = hashlib.sha256(sandbox.read_bytes()).hexdigest()
        r2, c2 = psf.run_simulation(staging_db=self.staging_db, sandbox_db=sandbox,
                                    selection_spec="asset_id=char-ready", manifest_path=None,
                                    expected_revisions=None, environment="sandbox",
                                    operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(c2, psf.EXIT_OK)
        self.assertEqual(r2["candidates"][0]["result"], "no_op")
        self.assertEqual(r2["candidates"][0]["decision"], "already_applied")
        self.assertEqual(self._audit_count(sandbox), 1)
        self.assertEqual(self._entity_name(sandbox), name_after_first)
        self.assertEqual(hashlib.sha256(sandbox.read_bytes()).hexdigest(), sha_after_first)

    def test_content_conflict_returns_409(self):
        sandbox = self._fresh_sandbox("conflict.db")
        psf.run_simulation(staging_db=self.staging_db, sandbox_db=sandbox,
                           selection_spec="asset_id=char-ready", manifest_path=None,
                           expected_revisions=None, environment="sandbox",
                           operator="dsh", reason="r", require_schema9=True, **AUTH)
        # tamper: same (env, asset_id, source_revision) but different content_hash
        with closing(storage.connect(sandbox)) as c:
            c.execute("UPDATE promotion_audits SET content_hash=? WHERE asset_id=?",
                      ("deadbeef" * 8, "char-ready"))
            c.commit()
        name_before = self._entity_name(sandbox)
        count_before = self._audit_count(sandbox)
        r, code = psf.run_simulation(staging_db=self.staging_db, sandbox_db=sandbox,
                                     selection_spec="asset_id=char-ready", manifest_path=None,
                                     expected_revisions=None, environment="sandbox",
                                     operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code, psf.EXIT_OK)
        cand = r["candidates"][0]
        self.assertEqual(cand["result"], "conflict_409")
        self.assertEqual(cand["decision"], "revision_conflict")
        # no write: no new audit row, entity unchanged
        self.assertEqual(self._audit_count(sandbox), count_before)
        self.assertEqual(self._entity_name(sandbox), name_before)

    def test_failure_injection_rolls_back_no_half(self):
        sandbox = self._fresh_sandbox("rollback.db")
        name_before = self._entity_name(sandbox)
        with closing(storage.connect(sandbox, readonly=True)) as c:
            prof_before = c.execute(
                "SELECT count(*) FROM character_profiles WHERE entity_id=?", (self.entity_id,)).fetchone()[0]
        with self.assertRaises(RuntimeError):
            psf.run_simulation(staging_db=self.staging_db, sandbox_db=sandbox,
                               selection_spec="asset_id=char-ready", manifest_path=None,
                               expected_revisions=None, environment="sandbox",
                               operator="dsh", reason="r", require_schema9=True,
                               _inject_failure=True, **AUTH)
        # no half-state: transaction ROLLBACK (+ backup restore) leaves no audit
        # rows and the promotion write undone; entity + dedicated row unchanged.
        self.assertEqual(self._audit_count(sandbox), 0)
        self.assertEqual(self._entity_name(sandbox), name_before)
        with closing(storage.connect(sandbox, readonly=True)) as c:
            prof_after = c.execute(
                "SELECT count(*) FROM character_profiles WHERE entity_id=?", (self.entity_id,)).fetchone()[0]
        self.assertEqual(prof_after, prof_before)
        # staging untouched
        self.assertEqual(_snapshot(self.staging_db), self.staging_snap)

    def test_blocked_candidate_not_written(self):
        sandbox = self._fresh_sandbox("blocked.db")
        name_before = self._entity_name(sandbox)
        r, code = psf.run_simulation(staging_db=self.staging_db, sandbox_db=sandbox,
                                     selection_spec="asset_id=char-unmapped", manifest_path=None,
                                     expected_revisions=None, environment="sandbox",
                                     operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code, psf.EXIT_OK)
        cand = r["candidates"][0]
        self.assertEqual(cand["result"], "not_applied")
        self.assertEqual(cand["decision"], "blocked")
        # no promotion data written: zero audit rows and the entity is unchanged
        self.assertEqual(self._audit_count(sandbox), 0)
        self.assertEqual(self._entity_name(sandbox), name_before)
        # staging untouched
        self.assertEqual(_snapshot(self.staging_db), self.staging_snap)

    def test_sandbox_protected_path_rejected_before_connect(self):
        for bad in (PROD_DB, shared_data_dir(PROJECT_ROOT) / "does_not_exist.db", self.staging_db):
            sandbox = self._fresh_sandbox("protective.db")
            report, code = psf.run_simulation(
                staging_db=self.staging_db, sandbox_db=bad,
                selection_spec="asset_id=char-ready", manifest_path=None,
                expected_revisions=None, environment="sandbox", operator="dsh", reason="r",
                require_schema9=True, **AUTH)
            self.assertEqual(code, psf.EXIT_FORMAL_SAFETY, f"path {bad} should be rejected")
            self.assertIsNone(report)
        # fresh sandbox used for the prod attempt is untouched
        with closing(storage.connect(PROD_DB, readonly=True)) as c:
            names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='promotion_audits'")}
        self.assertEqual(names, set())

    def test_auth_missing_rejected_before_connect(self):
        for missing in AUTH:
            partial = dict(AUTH)
            partial[missing] = None
            sandbox = self._fresh_sandbox(f"auth_{missing}.db")
            before = _snapshot(sandbox)
            report, code = psf.run_simulation(
                staging_db=self.staging_db, sandbox_db=sandbox,
                selection_spec="asset_id=char-ready", manifest_path=None,
                expected_revisions=None, environment="sandbox", operator="dsh", reason="r",
                require_schema9=True, **partial)
            self.assertEqual(code, psf.EXIT_AUTH_REJECTED, f"missing {missing} should reject")
            self.assertIn("errors", report)
            self.assertTrue(any(missing in e for e in report["errors"]))
            # zero side effects: sandbox untouched, no table created
            self.assertEqual(_snapshot(sandbox), before)
            with closing(storage.connect(sandbox, readonly=True)) as c:
                self.assertFalse(psf._table_exists(c, "promotion_audits"))

    def test_auth_format_invalid_rejected(self):
        sandbox = self._fresh_sandbox("authfmt.db")
        bad_auth = dict(AUTH); bad_auth["authenticated_at"] = "not-a-date"
        report, code = psf.run_simulation(
            staging_db=self.staging_db, sandbox_db=sandbox,
            selection_spec="asset_id=char-ready", manifest_path=None,
            expected_revisions=None, environment="sandbox", operator="dsh", reason="r",
            require_schema9=True, **bad_auth)
        self.assertEqual(code, psf.EXIT_AUTH_REJECTED)
        self.assertTrue(any("authenticated_at" in e for e in report["errors"]))
        with closing(storage.connect(sandbox, readonly=True)) as c:
            self.assertFalse(psf._table_exists(c, "promotion_audits"))

    def test_snapshot_pre_post_and_staging_unchanged(self):
        sandbox = self._fresh_sandbox("snap.db")
        report, code = psf.run_simulation(staging_db=self.staging_db, sandbox_db=sandbox,
                                          selection_spec="asset_id=char-ready", manifest_path=None,
                                          expected_revisions=None, environment="sandbox",
                                          operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code, psf.EXIT_OK)
        snap = report["snapshot"]
        self.assertIn("promotion_audits", snap["post"]["tables"])
        self.assertEqual(snap["post"]["counts"]["promotion_audits"], 1)
        self.assertEqual(snap["pre"]["counts"].get("promotion_audits"), 0)
        self.assertTrue(snap["staging_unchanged"])
        self.assertEqual(_snapshot(self.staging_db), self.staging_snap)

    def test_non_dry_run_non_sandbox_rejected_exit3(self):
        # no --dry-run and no --sandbox-db → exit 3, formal write path stays closed
        code = psf.main(["--staging-db", str(self.staging_db), "--selection", "asset_id=char-ready"])
        self.assertEqual(code, psf.EXIT_WRITE_REJECTED)

    def test_operator_optional_passes_auth_gate(self):
        # 补充锁定：operator 仅显示/兼容，缺省不应拒绝；认证字段必填才门禁。
        sandbox = self._fresh_sandbox("op_optional.db")
        report, code = psf.run_simulation(
            staging_db=self.staging_db, sandbox_db=sandbox,
            selection_spec="asset_id=char-ready", manifest_path=None, expected_revisions=None,
            environment="sandbox", operator=None, reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code, psf.EXIT_OK)
        self.assertEqual(report["candidates"][0]["result"], "applied")
        with closing(storage.connect(sandbox, readonly=True)) as c:
            row = c.execute("SELECT operator, principal_id FROM promotion_audits "
                            "WHERE asset_id='char-ready'").fetchone()
        self.assertEqual(row["operator"], "")   # None → 空串，不构成批准身份
        self.assertEqual(row["principal_id"], "u123")

    def test_no_force_overwrite_cli_option_exists(self):
        # 补充锁定：不存在 --force / --overwrite 等绕过 409 冲突的强制覆盖选项。
        for flag in ("--force", "--overwrite", "--force-conflict", "--ignore-conflict"):
            with self.assertRaises(SystemExit) as cm:
                psf.main(["--staging-db", str(self.staging_db), "--selection",
                          "asset_id=char-ready", flag])
            self.assertEqual(cm.exception.code, 2, f"{flag} should be an unknown option")

    def test_conflict_resolved_only_by_bumping_revision_not_force(self):
        # 补充锁定：同 (env, asset_id, source_revision) 不同 content → 409 且不写入；
        # 仅当 bump source_revision（重新预演）后才可继续，不存在强制覆盖路径。
        staging = self._staging_copy("staging_bump.db")
        with closing(sqlite3.connect(staging)) as db:
            pkg = "f" * 64
            _insert_asset(db, pkg, "char-bump", "batch-s", "character", "lb",
                          {"name": "旧"}, [{"source_id": self.source_id}], [])
            _insert_rev(db, "char-bump", 1, {"name": "旧", "gender": "男"}, "accepted", "ok")
            db.execute("INSERT INTO staging_entity_resolutions(asset_id,revision,role,position,original_label,target_entity_id,status,reason) VALUES(?,?,?,?,?,?,?,?)",
                       ("char-bump", 1, "primary", 0, "旧", self.entity_id, "confirmed", "match"))
            db.commit()
        sandbox = self._fresh_sandbox("bump.db")
        r1, c1 = psf.run_simulation(staging_db=staging, sandbox_db=sandbox,
                                    selection_spec="asset_id=char-bump", manifest_path=None,
                                    expected_revisions=None, environment="sandbox",
                                    operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(c1, psf.EXIT_OK)
        self.assertEqual(r1["candidates"][0]["result"], "applied")
        # 篡改 staging 候选内容（同 source_revision=1）→ content_hash 与已存审计行不一致 → 409
        with closing(sqlite3.connect(staging)) as db:
            db.execute("UPDATE staging_asset_revisions SET candidate_json=? WHERE asset_id=? AND revision=1",
                       (json.dumps({"name": "新", "gender": "女"}, ensure_ascii=False), "char-bump"))
            db.commit()
        name_before = self._entity_name(sandbox)
        count_before = self._audit_count(sandbox)
        r2, c2 = psf.run_simulation(staging_db=staging, sandbox_db=sandbox,
                                    selection_spec="asset_id=char-bump", manifest_path=None,
                                    expected_revisions=None, environment="sandbox",
                                    operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(c2, psf.EXIT_OK)
        self.assertEqual(r2["candidates"][0]["result"], "conflict_409")
        self.assertEqual(self._audit_count(sandbox), count_before)
        self.assertEqual(self._entity_name(sandbox), name_before)
        # 唯一合法恢复：bump 到新 revision（重新预演）→ source_revision 变化，无冲突 → applied
        # （staging_entity_resolutions 为资产级确认，不随 revision 重复插入）
        with closing(sqlite3.connect(staging)) as db:
            _insert_rev(db, "char-bump", 2, {"name": "新", "gender": "女"}, "accepted", "ok")
            db.commit()
        r3, c3 = psf.run_simulation(staging_db=staging, sandbox_db=sandbox,
                                    selection_spec="asset_id=char-bump", manifest_path=None,
                                    expected_revisions=None, environment="sandbox",
                                    operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(c3, psf.EXIT_OK)
        self.assertEqual(r3["candidates"][0]["result"], "applied")
        self.assertEqual(r3["candidates"][0]["source_revision"], 2)
        self.assertEqual(self._entity_name(sandbox), "新")

    def test_invalid_structures_blocked_not_dropped(self):
        # U-01 v1 (registry 1.3.0): aliases/sources/provenance/relations are now
        # mapped (no longer unmapped_field). Illegal structures → structure_invalid
        # blocker; not dropped, not JSON-stuffed, not guessed; zero audit rows,
        # entity unchanged.
        staging = self._staging_copy("staging_struct.db")
        with closing(sqlite3.connect(staging)) as db:
            pkg = "g" * 64
            _insert_asset(db, pkg, "char-struct", "batch-s", "character", "ls",
                          {"name": "丁"}, [{"source_id": self.source_id}], [])
            _insert_rev(db, "char-struct", 1,
                        {"name": "丁", "gender": "男",
                         "aliases": ["别名"], "sources": [{"x": 1}],
                         "provenance": [{"field_path": "name"}], "relations": [{"target": "t"}]},
                        "accepted", "ok")
            db.execute("INSERT INTO staging_entity_resolutions(asset_id,revision,role,position,original_label,target_entity_id,status,reason) VALUES(?,?,?,?,?,?,?,?)",
                       ("char-struct", 1, "primary", 0, "丁", self.entity_id, "confirmed", "match"))
            db.commit()
        sandbox = self._fresh_sandbox("struct.db")
        name_before = self._entity_name(sandbox)
        r, code = psf.run_simulation(staging_db=staging, sandbox_db=sandbox,
                                     selection_spec="asset_id=char-struct", manifest_path=None,
                                     expected_revisions=None, environment="sandbox",
                                     operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code, psf.EXIT_OK)
        cand = r["candidates"][0]
        self.assertEqual(cand["decision"], "blocked")
        # structures are mapped now → no unmapped_field blocker for them
        unmapped = next((b for b in cand["blockers"] if b["code"] == "unmapped_field"), None)
        self.assertIsNone(unmapped, "structures must not be reported as unmapped_field")
        struct_blockers = [b for b in cand["blockers"] if b["code"] == "structure_invalid"]
        self.assertTrue(struct_blockers, "structure_invalid blockers required")
        # 不写入：零审计行、实体不变
        self.assertEqual(self._audit_count(sandbox), 0)
        self.assertEqual(self._entity_name(sandbox), name_before)

    def test_valid_structures_project_to_sandbox_subtables(self):
        # U-01 v1: legal aliases/sources/provenance/relations project (replace) into
        # the four relation subtables of the explicit --sandbox-db; formal untouched.
        staging = self._staging_copy("staging_struct_ok.db")
        with closing(sqlite3.connect(staging)) as db:
            pkg = "h" * 64
            _insert_asset(db, pkg, "char-struct-ok", "batch-s", "character", "lso",
                          {"name": "戊"}, [{"source_id": self.source_id}], [])
            _insert_rev(db, "char-struct-ok", 1,
                        {"name": "戊", "gender": "男",
                         "aliases": ["别名1", " 别名2 ", "别名1"],
                         "sources": [{"source_id": self.source_id, "confidence": 0.5, "notes": "n"}],
                         "provenance": [{"field_path": " name ", "source_id": self.source_id}],
                         "relations": [{"target_entity_id": self.other_entity_id,
                                        "relation_type": "朋友", "metadata": {"k": 1}}]},
                        "accepted", "ok")
            db.execute("INSERT INTO staging_entity_resolutions(asset_id,revision,role,position,original_label,target_entity_id,status,reason) VALUES(?,?,?,?,?,?,?,?)",
                       ("char-struct-ok", 1, "primary", 0, "戊", self.entity_id, "confirmed", "match"))
            db.commit()
        sandbox = self._fresh_sandbox("struct_ok.db")
        r, code = psf.run_simulation(staging_db=staging, sandbox_db=sandbox,
                                     selection_spec="asset_id=char-struct-ok", manifest_path=None,
                                     expected_revisions=None, environment="sandbox",
                                     operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code, psf.EXIT_OK)
        cand = r["candidates"][0]
        self.assertEqual(cand["decision"], "ready")
        self.assertEqual(cand["result"], "applied")
        self.assertGreaterEqual(cand["rows_written"], 1)
        with closing(storage.connect(sandbox, readonly=True)) as c:
            aliases = [row["alias"] for row in c.execute(
                "SELECT alias FROM entity_aliases WHERE entity_id=? ORDER BY id", (self.entity_id,))]
            self.assertEqual(aliases, ["别名1", "别名2"])  # stripped + deduped, blank-filtered
            srcs = list(c.execute(
                "SELECT source_id,evidence_type,confidence,notes FROM entity_sources WHERE entity_id=?",
                (self.entity_id,)))
            self.assertEqual(len(srcs), 1)
            self.assertEqual(srcs[0]["source_id"], self.source_id)
            self.assertEqual(srcs[0]["evidence_type"], "explicit")
            self.assertEqual(srcs[0]["confidence"], 0.5)
            provs = list(c.execute(
                "SELECT field_path,source_id FROM field_provenance WHERE entity_id=?", (self.entity_id,)))
            self.assertEqual(len(provs), 1)
            self.assertEqual(provs[0]["field_path"], "name")  # stripped
            rels = list(c.execute(
                "SELECT target_entity_id,relation_type,direction,metadata FROM entity_relations "
                "WHERE source_entity_id=?", (self.entity_id,)))
            self.assertEqual(len(rels), 1)
            self.assertEqual(rels[0]["target_entity_id"], self.other_entity_id)
            self.assertEqual(rels[0]["direction"], "directed")
            import json as _json
            self.assertEqual(_json.loads(rels[0]["metadata"]), {"k": 1})
        # a second apply of identical content is a no_op (idempotency includes structures)
        r2, code2 = psf.run_simulation(staging_db=staging, sandbox_db=sandbox,
                                       selection_spec="asset_id=char-struct-ok", manifest_path=None,
                                       expected_revisions=None, environment="sandbox",
                                       operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code2, psf.EXIT_OK)
        self.assertEqual(r2["candidates"][0]["result"], "no_op")

    def test_absent_structure_keys_preserve_existing_rows(self):
        # Phase-13 structure projection contract: present key → replace by stable
        # key; absent key → no-op (must NOT implicitly clear existing rows).
        # Seed existing rows in all four relation subtables, then promote a
        # candidate that provides ONLY aliases (present → replace) and omits
        # sources/provenance/relations (absent → no-op). Assert aliases are
        # replaced while the other three subtable rows are byte-identical.
        sandbox = self._fresh_sandbox("struct_keep.db")
        with closing(sqlite3.connect(sandbox)) as db:
            # deterministic seed: clear then insert known rows for the target entity
            for t in ("entity_aliases", "entity_sources", "field_provenance", "entity_relations"):
                col = "source_entity_id" if t == "entity_relations" else "entity_id"
                db.execute(f"DELETE FROM {t} WHERE {col}=?", (self.entity_id,))
            db.execute("INSERT INTO entity_aliases(entity_id,alias) VALUES(?,?)",
                       (self.entity_id, "旧别名"))
            db.execute("INSERT INTO entity_sources(entity_id,source_id,evidence_type,confidence,notes) "
                       "VALUES(?,?,?,?,?)", (self.entity_id, self.source_id, "explicit", 0.9, "seed"))
            db.execute("INSERT INTO field_provenance(entity_id,field_path,source_id) VALUES(?,?,?)",
                       (self.entity_id, "background", self.source_id))
            db.execute("INSERT INTO entity_relations(source_entity_id,target_entity_id,relation_type,direction,metadata) "
                       "VALUES(?,?,?,?,?)", (self.entity_id, self.other_entity_id, "宿敌", "directed", "{}"))
            db.commit()

        def snap():
            with closing(storage.connect(sandbox, readonly=True)) as c:
                aliases = [r["alias"] for r in c.execute(
                    "SELECT alias FROM entity_aliases WHERE entity_id=? ORDER BY id", (self.entity_id,))]
                srcs = [(r["source_id"], r["evidence_type"], r["confidence"], r["notes"]) for r in c.execute(
                    "SELECT source_id,evidence_type,confidence,notes FROM entity_sources "
                    "WHERE entity_id=? ORDER BY id", (self.entity_id,))]
                provs = [(r["field_path"], r["source_id"]) for r in c.execute(
                    "SELECT field_path,source_id FROM field_provenance WHERE entity_id=? ORDER BY id",
                    (self.entity_id,))]
                rels = [(r["target_entity_id"], r["relation_type"], r["direction"]) for r in c.execute(
                    "SELECT target_entity_id,relation_type,direction FROM entity_relations "
                    "WHERE source_entity_id=? ORDER BY id", (self.entity_id,))]
                return aliases, srcs, provs, rels

        aliases_before, srcs_before, provs_before, rels_before = snap()
        self.assertEqual(aliases_before, ["旧别名"])
        self.assertTrue(srcs_before and provs_before and rels_before, "seed rows must exist")

        staging = self._staging_copy("staging_keep.db")
        with closing(sqlite3.connect(staging)) as db:
            pkg = "j" * 64
            # asset carries source evidence (source_refs), so the evidence gate passes
            _insert_asset(db, pkg, "char-keep", "batch-s", "character", "lk",
                          {"name": "壬"}, [{"source_id": self.source_id}], [])
            # candidate provides ONLY aliases (present); sources/provenance/relations absent
            _insert_rev(db, "char-keep", 1,
                        {"name": "壬", "gender": "男", "aliases": ["新别名A", "新别名B"]},
                        "accepted", "ok")
            db.execute("INSERT INTO staging_entity_resolutions(asset_id,revision,role,position,original_label,target_entity_id,status,reason) VALUES(?,?,?,?,?,?,?,?)",
                       ("char-keep", 1, "primary", 0, "壬", self.entity_id, "confirmed", "match"))
            db.commit()
        r, code = psf.run_simulation(staging_db=staging, sandbox_db=sandbox,
                                     selection_spec="asset_id=char-keep", manifest_path=None,
                                     expected_revisions=None, environment="sandbox",
                                     operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code, psf.EXIT_OK)
        cand = r["candidates"][0]
        self.assertEqual(cand["decision"], "ready")
        self.assertEqual(cand["result"], "applied")

        aliases_after, srcs_after, provs_after, rels_after = snap()
        # present key (aliases) → replaced: old alias gone, new aliases present
        self.assertEqual(aliases_after, ["新别名A", "新别名B"])
        # absent keys → no-op: existing rows preserved, not implicitly cleared
        self.assertEqual(srcs_after, srcs_before)
        self.assertEqual(provs_after, provs_before)
        self.assertEqual(rels_after, rels_before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
