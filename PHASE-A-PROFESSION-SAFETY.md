# Mechanics 0.3.0 · Phase A profession data safety fix

## Change

Profession profile edits and historical rollback share `apply()`. Previously this path deleted and reinserted the one-to-one `professions` row. Because `profession_stages.profession_id` uses `ON DELETE CASCADE`, editing only a profession's name or other base fields also deleted its stages, per-level growth, and transitions.

Existing profile rows are now updated in place; insertion is used only when the profile row does not yet exist. This avoids triggering cascading deletes. The same safer write path is used for the other one-to-one profile tables.

## Verification

- `tests/test_mechanics.py`: 2 passed, including profession profile edit and rollback preserving stages and growth records.
- `tests/test_safety.py`: 12 passed.
- All tests used disposable SQLite databases. The production database was not accessed or modified.

## Remaining work

This change fixes the cascade-delete issue only. Growth-plan replacement is still whole-plan replacement; independent growth-plan version history, stale-edit conflict detection, and unsaved-draft protection remain outstanding Phase A work.
