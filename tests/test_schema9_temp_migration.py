import sqlite3, tempfile, unittest, uuid
from contextlib import closing
from unittest.mock import patch
from pathlib import Path
from tools import migrate_schema9_temp
from tools.migrate_schema9_temp import copy_and_migrate
from backend.app.core.config import shared_data_dir
from backend.app.services import storage
from backend.app import main

class Schema9MigrationTests(unittest.TestCase):
    def test_schema9_contract_counts(self):
        base = tuple(f"base_{index}" for index in range(28))
        self.assertEqual(storage.SCHEMA9_COMMON_TABLE_COUNT, 54)
        self.assertEqual(storage.SCHEMA9_TEMP_TABLE_COUNT, 62)
        self.assertEqual(len(storage.schema9_tables(base)), 54)
        self.assertEqual(len(storage.schema9_tables(base, include_staging=True)), 62)

    def test_schema8_copy_migrates_without_touching_source(self):
        source = Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
        destination = source.parents[2] / "schema9-test-unittest" / ("hms-" + uuid.uuid4().hex + ".db")
        destination.parent.mkdir(parents=True, exist_ok=True)
        result = copy_and_migrate(source, destination)
        self.assertEqual(result["schema_version"], 9)
        self.assertEqual(result["tables"], 62)
        self.assertEqual(result["integrity_check"], "ok")
        self.assertEqual(result["foreign_key_violations"], 0)
        with sqlite3.connect(destination) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 9)
            self.assertEqual(db.execute("SELECT count(*) FROM entities").fetchone()[0], db.execute("SELECT count(*) FROM entity_context").fetchone()[0])

    def test_formal_compatible_copy_excludes_staging_tables(self):
        source = Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
        destination = source.parents[2] / "schema9-test-unittest" / ("formal-" + uuid.uuid4().hex + ".db")
        result = copy_and_migrate(source, destination, include_staging=False)
        self.assertEqual(result["environment"], "formal-compatible")
        self.assertEqual(result["tables"], 54)
        with sqlite3.connect(destination) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name LIKE 'staging_%'").fetchone()[0], 0)

    def test_storage_accepts_schema9_without_downgrading(self):
        source = Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "schema9.db"
            copy_and_migrate(source, destination)
            before = destination.read_bytes()
            result = storage.initialize(destination, Path(directory) / "backups", main.SCHEMA, main.TABLES, repair=lambda connection: None, validate=lambda connection: None)
            self.assertIsNone(result)
            self.assertEqual(before, destination.read_bytes())
            with closing(sqlite3.connect(destination)) as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 9)

    def test_v2_schema_and_entity_queries_work_on_migrated_copy(self):
        source = Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "schema9.db"
            copy_and_migrate(source, destination)
            with patch.multiple(main, DATA=Path(directory), DB=destination, DATA_MODE="custom", connect=lambda path=destination: storage.connect(path)):
                schema = main.schema_v2()
                self.assertEqual(schema["schema_version"], 9)
                self.assertEqual(schema["mode"], "temp")
                self.assertTrue(schema["staging_enabled"])
                entities = main.list_entities_v2(limit=10)
                self.assertEqual(len(entities["items"]), min(entities["total"], 10))
                if entities["items"]:
                    detail = main.get_entity_v2(entities["items"][0]["id"])
                    self.assertIn("continuity_id", detail)
                    self.assertIn("identity_status", detail)
                with closing(storage.connect(destination)) as db:
                    source_id=db.execute("SELECT id FROM source_references LIMIT 1").fetchone()
                if source_id:
                    source_detail=main.get_source_v2(source_id[0])
                    self.assertEqual(source_detail["source"]["id"],source_id[0])

    def test_legacy_entity_create_adds_schema9_context(self):
        source = Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "schema9.db"
            copy_and_migrate(source, destination)
            with patch.multiple(main, DATA=Path(directory), DB=destination, DATA_MODE="custom", connect=lambda path=destination: storage.connect(path)):
                main.create_continuity(main.ContinuityCreate(id="cont_original", name="原创测试", kind="original"))
                saved=main.create(main.Entry(entity_type="character",name="新人物",source_type="fanmade",canon_status="proposed",continuity_id="cont_original",identity_status="candidate"))
                context=main.get_entity_v2(saved["id"])
                self.assertEqual(context["continuity_id"],"cont_original")
                self.assertEqual(context["identity_status"],"candidate")
                generic=main.create(main.Entry(entity_type="organization",name="测试组织",source_type="fanmade",canon_status="proposed",continuity_id="cont_original",identity_status="candidate"))
                self.assertEqual(main.get_entity_v2(generic["id"])["entity_type"],"organization")

    def test_v2_observation_unknown_and_known_values_are_separate(self):
        source = Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "schema9.db"
            copy_and_migrate(source, destination)
            with closing(storage.connect(destination)) as db:
                subject = db.execute("SELECT id FROM entities ORDER BY id LIMIT 1").fetchone()[0]
            with patch.multiple(main, DATA=Path(directory), DB=destination, DATA_MODE="custom", connect=lambda path=destination: storage.connect(path)):
                unknown = main.create_observation(main.ObservationCreate(id="obs_unknown", subject_entity_id=subject, predicate_key="character.level", value_kind="unknown", value_status="unknown", assertion_kind="legacy_unknown", review_status="unreviewed"))
                known = main.create_observation(main.ObservationCreate(id="obs_known", subject_entity_id=subject, predicate_key="character.level", value_kind="number", value_status="known", value=3, assertion_kind="inference", review_status="unreviewed"))
                self.assertFalse(unknown["idempotent"])
                self.assertFalse(known["idempotent"])
                listing = main.list_observations_v2(subject)
                values = {item["id"]: item["value"] for item in listing["items"] if item["id"] in {"obs_unknown", "obs_known"}}
                self.assertIsNone(values["obs_unknown"])
                self.assertEqual(values["obs_known"], 3)
                with self.assertRaises(Exception):
                    main.create_observation(main.ObservationCreate(id="obs_verified_without_source", subject_entity_id=subject, predicate_key="character.level", value_kind="number", value_status="known", value=4, assertion_kind="canon_explicit", review_status="verified"))

    def test_v2_staging_asset_cas_preserves_original_payload(self):
        source = Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "schema9.db"
            copy_and_migrate(source, destination)
            package_hash = "a" * 64
            with closing(storage.connect(destination)) as db:
                db.execute("INSERT INTO staging_packages(sha256,package_name,asset_schema,source_book_sha256,row_count,imported_at) VALUES(?,?,?,?,?,?)", (package_hash, "fixture", "test", None, 1, "2026-12-30T00:00:00+00:00"))
                db.execute("INSERT INTO staging_assets(asset_id,package_sha256,unit,kind,local_id,chapters_json,source_refs_json,reference_candidates_json,locator_json,original_payload_json,row_sha256) VALUES(?,?,?,?,?,?,?,?,?,?,?)", ("asset-1", package_hash, "001", "ability_candidate", "skill-1", "[1]", "[]", "[]", "{}", '{"name":"原始"}', "b" * 64))
                db.execute("INSERT INTO staging_asset_revisions(asset_id,revision,candidate_json,disposition,reason,edited_by,edited_at) VALUES(?,?,?,?,?,?,?)", ("asset-1", 1, '{"name":"候选"}', "unreviewed", None, "fixture", "2026-12-30T00:00:00+00:00"))
                db.commit()
            with patch.multiple(main, DATA=Path(directory), DB=destination, DATA_MODE="custom", connect=lambda path=destination: storage.connect(path)):
                listing = main.list_staging_assets_v2(kind="ability_candidate")
                self.assertEqual(listing["total"], 1)
                detail = main.get_staging_asset_v2("asset-1")
                self.assertEqual(detail["asset"]["original_payload"], {"name":"原始"})
                updated = main.patch_staging_asset_v2("asset-1", main.StagingAssetPatch(expected_revision=1, candidate={"name":"修订"}, disposition="needs_review", reason="需要人工确认"))
                self.assertEqual(updated["revision"], 2)
                with self.assertRaises(Exception):
                    main.patch_staging_asset_v2("asset-1", main.StagingAssetPatch(expected_revision=1, candidate={"name":"冲突"}, disposition="accepted", reason="通过"))

    def test_formal_environment_blocks_schema9_writes(self):
        source = Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "schema9.db"
            copy_and_migrate(source, destination)
            with closing(storage.connect(destination)) as db:
                character = db.execute("SELECT id FROM entities WHERE entity_type='character' LIMIT 1").fetchone()[0]
            with patch.dict("os.environ", {"HMS_ENVIRONMENT":"formal"}), patch.multiple(main, DATA=Path(directory), DB=destination, DATA_MODE="custom", connect=lambda path=destination: storage.connect(path)):
                with self.assertRaises(Exception):
                    main.create_observation(main.ObservationCreate(id="blocked-observation", subject_entity_id=character, predicate_key="character.level", value_kind="unknown", value_status="unknown", assertion_kind="legacy_unknown", review_status="unreviewed"))

    def test_v2_narrative_events_and_possessions_are_read_separately(self):
        source = Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "schema9.db"
            copy_and_migrate(source, destination)
            with closing(storage.connect(destination)) as db:
                character = db.execute("SELECT e.id FROM entities e JOIN character_profiles p ON p.entity_id=e.id WHERE e.entity_type='character' LIMIT 1").fetchone()[0]
                definition = db.execute("SELECT id FROM entities WHERE id<>? LIMIT 1", (character,)).fetchone()[0]
                db.execute("INSERT INTO narrative_events(id,continuity_id,event_kind,description,assertion_kind,review_status,created_at) VALUES(?,?,?,?,?,?,?)", ("event-1", "cont_canon", "test", "测试事件", "legacy_unknown", "unreviewed", "2026-12-30T00:00:00+00:00"))
                db.execute("INSERT INTO narrative_event_participants(event_id,entity_id,role) VALUES(?,?,?)", ("event-1", character, "subject"))
                db.commit()
            with patch.multiple(main, DATA=Path(directory), DB=destination, DATA_MODE="custom", connect=lambda path=destination: storage.connect(path)):
                observation=main.create_observation(main.ObservationCreate(id="possession-state",subject_entity_id=character,predicate_key="possession.state",value_kind="entity",value_status="known",object_entity_id=definition,assertion_kind="legacy_unknown",review_status="unreviewed"))
                with closing(storage.connect(destination)) as db:
                    db.execute("INSERT INTO narrative_possessions(id,character_id,definition_id,possession_kind,identity_status,created_at) VALUES(?,?,?,?,?,?)", ("pos-1",character,definition,"item","candidate","2026-12-30T00:00:00+00:00"))
                    db.execute("INSERT INTO possession_observations(id,observation_id,possession_id,character_id,definition_id,possession_kind,state,lifecycle) VALUES(?,?,?,?,?,?,?,?)", ("po-1",observation["id"],"pos-1",character,definition,"item","owned","unknown"))
                    db.commit()
                events=main.list_narrative_events_v2(character)
                possessions=main.list_narrative_possessions_v2(character)
                self.assertEqual(events["total"],1)
                self.assertEqual(events["items"][0]["participants"][0]["role"],"subject")
                self.assertEqual(len(possessions["instances"]),1)
                self.assertEqual(possessions["observations"][0]["state"],"owned")

    def test_migration_rejects_destination_inside_formal_dir(self):
        source = Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
        forbidden = shared_data_dir() / f"trae-forbidden-{uuid.uuid4().hex}.db"
        try:
            with self.assertRaises(ValueError):
                copy_and_migrate(source, forbidden)
            self.assertFalse(forbidden.exists())
        finally:
            if forbidden.exists():
                forbidden.unlink()

    def test_migration_failure_removes_partial_and_preserves_source(self):
        source = Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
        before = source.read_bytes()
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "schema9.db"
            partial = destination.with_name(destination.name + ".partial")
            def broken_contract_sql(name):
                if name == "schema_extension.sql":
                    return "THIS IS NOT VALID SQL;"
                return migrate_schema9_temp.contract_sql(name)
            with patch.object(migrate_schema9_temp, "contract_sql", broken_contract_sql):
                with self.assertRaises(Exception):
                    copy_and_migrate(source, destination)
            self.assertFalse(destination.exists())
            self.assertFalse(partial.exists())
            self.assertEqual(source.read_bytes(), before)
            with sqlite3.connect(source) as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 8)

if __name__ == "__main__": unittest.main()
