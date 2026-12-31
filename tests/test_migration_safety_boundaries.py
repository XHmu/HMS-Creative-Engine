import json,sqlite3,tempfile,unittest
from contextlib import closing
from pathlib import Path
from tools.migrate_schema9_temp import copy_and_migrate
from backend.app.services import storage
class MigrationSafetyBoundaryTests(unittest.TestCase):
 def test_copy_migrates_temp_and_preserves_source(self):
  with tempfile.TemporaryDirectory() as d:
   source=Path(__file__).resolve().parents[1].parent/'Staging'/'batches'/'pilot-001-100'/'data'/'hms.db';dest=Path(d)/'nested'/'dest.db'
   before=source.read_bytes(); result=copy_and_migrate(source,dest)
   self.assertEqual(result['schema_version'],9);self.assertEqual(result['integrity_check'],'ok');self.assertEqual(result['foreign_key_violations'],0);self.assertEqual(before,source.read_bytes())
 def test_invalid_version_does_not_overwrite_destination(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);source=root/'source.db';dest=root/'dest.db';dest.write_bytes(b'keep')
   with closing(sqlite3.connect(source)) as c:c.execute('CREATE TABLE x(id INTEGER)');c.execute('PRAGMA user_version=7');c.commit()
   with self.assertRaises(ValueError):copy_and_migrate(source,dest)
   self.assertEqual(dest.read_bytes(),b'keep')
 def test_backup_is_readable_and_source_remains(self):
  with tempfile.TemporaryDirectory() as d:
   db=Path(d)/'hms.db';backup_dir=Path(d)/'backups'
   with closing(storage.connect(db)) as c:
    c.execute('CREATE TABLE x(id INTEGER PRIMARY KEY)');c.execute('INSERT INTO x VALUES(1)');c.commit()
   before=db.read_bytes();backup=storage.make_backup(db,backup_dir,'boundary')
   with closing(storage.connect(backup,readonly=True)) as c:
    self.assertEqual(c.execute('SELECT count(*) FROM x').fetchone()[0],1);self.assertEqual(c.execute('PRAGMA integrity_check').fetchone()[0],'ok')
   self.assertEqual(before,db.read_bytes())
