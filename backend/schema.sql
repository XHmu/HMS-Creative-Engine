PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS entities(id TEXT PRIMARY KEY,entity_type TEXT NOT NULL,name TEXT NOT NULL,description TEXT,source_type TEXT NOT NULL DEFAULT 'fanmade',canon_status TEXT NOT NULL DEFAULT 'proposed',status TEXT NOT NULL DEFAULT 'active',current_version INTEGER NOT NULL DEFAULT 1,metadata TEXT NOT NULL DEFAULT '{}',created_at TEXT DEFAULT CURRENT_TIMESTAMP,updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS ix_entities_type ON entities(entity_type);
CREATE INDEX IF NOT EXISTS ix_entities_name ON entities(name);
CREATE TABLE IF NOT EXISTS entity_aliases(id INTEGER PRIMARY KEY,entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,alias TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS source_references(id TEXT PRIMARY KEY,source_type TEXT NOT NULL DEFAULT 'canon',title TEXT NOT NULL,chapter_number INTEGER,chapter_title TEXT,location TEXT,quote TEXT,notes TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS entity_sources(id INTEGER PRIMARY KEY,entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,source_id TEXT NOT NULL REFERENCES source_references(id) ON DELETE CASCADE,evidence_type TEXT DEFAULT 'explicit',confidence REAL,notes TEXT,UNIQUE(entity_id,source_id));
CREATE TABLE IF NOT EXISTS field_provenance(id INTEGER PRIMARY KEY,entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,field_path TEXT NOT NULL,source_id TEXT NOT NULL REFERENCES source_references(id) ON DELETE CASCADE,evidence_type TEXT DEFAULT 'explicit',notes TEXT);
CREATE TABLE IF NOT EXISTS character_profiles(entity_id TEXT PRIMARY KEY REFERENCES entities(id) ON DELETE CASCADE,gender TEXT,race_id TEXT,birth_date TEXT,origin_location_id TEXT,faction_id TEXT,personality_json TEXT DEFAULT '{}',appearance_json TEXT DEFAULT '{}',background TEXT,biography TEXT,extra_data TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS professions(entity_id TEXT PRIMARY KEY REFERENCES entities(id) ON DELETE CASCADE,profession_category TEXT,parent_profession_id TEXT REFERENCES professions(entity_id) DEFERRABLE INITIALLY DEFERRED,base_attributes_json TEXT DEFAULT '{}',growth_rules_json TEXT DEFAULT '{}',special_traits_json TEXT DEFAULT '{}',is_advanced INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS skills(entity_id TEXT PRIMARY KEY REFERENCES entities(id) ON DELETE CASCADE,skill_category TEXT,skill_rank TEXT,max_level INTEGER,profession_id TEXT REFERENCES professions(entity_id) DEFERRABLE INITIALLY DEFERRED,acquisition_methods_json TEXT DEFAULT '[]',prerequisites_json TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS equipment(entity_id TEXT PRIMARY KEY REFERENCES entities(id) ON DELETE CASCADE,equipment_type TEXT,quality TEXT,required_level INTEGER,attribute_effects_json TEXT DEFAULT '[]',special_effects_json TEXT DEFAULT '[]',durability REAL);
CREATE TABLE IF NOT EXISTS attribute_definitions(id TEXT PRIMARY KEY,key TEXT UNIQUE NOT NULL,name TEXT NOT NULL,category TEXT DEFAULT 'basic',data_type TEXT DEFAULT 'number',unit TEXT,default_value TEXT DEFAULT '0',min_value REAL,max_value REAL,display_group TEXT DEFAULT '基础属性',display_order INTEGER DEFAULT 0,is_advanced INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS rule_sets(id TEXT PRIMARY KEY,name TEXT NOT NULL,base_rule_set_id TEXT REFERENCES rule_sets(id) DEFERRABLE INITIALLY DEFERRED,version TEXT DEFAULT '1.0.0',description TEXT,is_default INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS entity_versions(id INTEGER PRIMARY KEY,entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,version_number INTEGER NOT NULL,snapshot_json TEXT NOT NULL,change_note TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP,UNIQUE(entity_id,version_number));
CREATE TABLE IF NOT EXISTS entity_relations(id INTEGER PRIMARY KEY,source_entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,target_entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,relation_type TEXT NOT NULL,direction TEXT DEFAULT 'directed',metadata TEXT DEFAULT '{}');

CREATE INDEX IF NOT EXISTS ix_alias_entity ON entity_aliases(entity_id);
CREATE INDEX IF NOT EXISTS ix_relation_target ON entity_relations(target_entity_id);
CREATE INDEX IF NOT EXISTS ix_relation_source ON entity_relations(source_entity_id);
CREATE INDEX IF NOT EXISTS ix_entity_source ON entity_sources(entity_id);
CREATE INDEX IF NOT EXISTS ix_field_provenance_entity ON field_provenance(entity_id);
CREATE TABLE IF NOT EXISTS profession_stages (
    profession_id TEXT NOT NULL REFERENCES professions(entity_id) ON DELETE CASCADE,
    stage_key TEXT NOT NULL,
    name TEXT NOT NULL,
    max_level INTEGER NOT NULL CHECK (typeof(max_level) = 'integer' AND max_level BETWEEN 1 AND 10000),
    PRIMARY KEY (profession_id, stage_key)
);
CREATE TABLE IF NOT EXISTS profession_stage_growth (
    profession_id TEXT NOT NULL,
    stage_key TEXT NOT NULL,
    level INTEGER NOT NULL CHECK (typeof(level) = 'integer' AND level >= 1),
    attribute_id TEXT NOT NULL REFERENCES attribute_definitions(id),
    amount REAL NOT NULL CHECK (amount BETWEEN -1e12 AND 1e12),
    source_id TEXT REFERENCES source_references(id),
    PRIMARY KEY (profession_id, stage_key, level, attribute_id),
    FOREIGN KEY (profession_id, stage_key) REFERENCES profession_stages(profession_id, stage_key) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS profession_stage_transitions (
    profession_id TEXT NOT NULL,
    from_stage TEXT NOT NULL,
    to_stage TEXT NOT NULL,
    required_level INTEGER NOT NULL CHECK (typeof(required_level) = 'integer' AND required_level >= 1),
    choice_group TEXT,
    PRIMARY KEY (profession_id, from_stage, to_stage),
    FOREIGN KEY (profession_id, from_stage) REFERENCES profession_stages(profession_id, stage_key) ON DELETE CASCADE,
    FOREIGN KEY (profession_id, to_stage) REFERENCES profession_stages(profession_id, stage_key) ON DELETE CASCADE,
    CHECK (from_stage <> to_stage)
);


-- Mechanics configuration concurrency and immutable history (schema v5).
CREATE TABLE IF NOT EXISTS profession_mechanics_state (
    profession_id TEXT PRIMARY KEY REFERENCES professions(entity_id) ON DELETE CASCADE,
    revision INTEGER NOT NULL DEFAULT 0 CHECK (typeof(revision)='integer' AND revision >= 0),
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS profession_mechanics_versions (
    id INTEGER PRIMARY KEY,
    profession_id TEXT NOT NULL REFERENCES professions(entity_id) ON DELETE CASCADE,
    revision INTEGER NOT NULL CHECK (typeof(revision)='integer' AND revision >= 1),
    plan_json TEXT NOT NULL,
    change_note TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(profession_id, revision)
);
CREATE INDEX IF NOT EXISTS ix_profession_mechanics_versions
ON profession_mechanics_versions(profession_id, revision DESC);


-- Schema v6: attribute dictionary metadata and evidence links.
-- Existing attribute_definitions columns remain unchanged for backward compatibility.
CREATE TABLE IF NOT EXISTS attribute_definition_metadata (
    attribute_id TEXT PRIMARY KEY REFERENCES attribute_definitions(id) ON DELETE CASCADE,
    description TEXT,
    original_labels_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(original_labels_json)),
    default_policy TEXT NOT NULL DEFAULT 'no_default'
        CHECK (default_policy IN ('no_default','explicit_zero','configured_default')),
    visibility_group TEXT NOT NULL DEFAULT 'basic'
        CHECK (visibility_group IN ('basic','advanced','hidden','debug')),
    is_resource INTEGER NOT NULL DEFAULT 0 CHECK (is_resource IN (0,1)),
    has_current_max INTEGER NOT NULL DEFAULT 0 CHECK (has_current_max IN (0,1)),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','archived'))
);
CREATE TABLE IF NOT EXISTS attribute_definition_sources (
    id INTEGER PRIMARY KEY,
    attribute_id TEXT NOT NULL REFERENCES attribute_definitions(id) ON DELETE CASCADE,
    source_id TEXT NOT NULL REFERENCES source_references(id) ON DELETE RESTRICT,
    evidence_level TEXT NOT NULL CHECK (evidence_level IN ('A','B','C','D','E')),
    evidence_type TEXT NOT NULL DEFAULT 'explicit'
        CHECK (evidence_type IN ('explicit','inferred','supplement')),
    confidence REAL CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1),
    notes TEXT,
    UNIQUE(attribute_id, source_id)
);
CREATE INDEX IF NOT EXISTS ix_attribute_definition_sources_attribute
ON attribute_definition_sources(attribute_id);
CREATE INDEX IF NOT EXISTS ix_attribute_definition_sources_source
ON attribute_definition_sources(source_id);
CREATE TABLE IF NOT EXISTS character_snapshots (
    id TEXT PRIMARY KEY NOT NULL,
    character_id TEXT NOT NULL REFERENCES character_profiles(entity_id),
    chapter INTEGER NOT NULL CHECK(chapter >= 0),
    name TEXT NOT NULL,
    total_level INTEGER, experience INTEGER, race TEXT, template TEXT,
    energy_level INTEGER, power_rank TEXT, vigor_level INTEGER,
    free_attribute_points INTEGER, potential_points INTEGER,
    source_id TEXT REFERENCES source_references(id),
    evidence TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_character_snapshots_chapter ON character_snapshots(character_id,chapter,id);
CREATE TABLE IF NOT EXISTS snapshot_attribute_values (
    snapshot_id TEXT NOT NULL REFERENCES character_snapshots(id),
    attribute_id TEXT NOT NULL REFERENCES attribute_definitions(id),
    value REAL, current_value REAL, maximum_value REAL,
    status TEXT NOT NULL CHECK(status IN ('known','explicit_zero','unknown','not_provided','derived','temporary_unavailable','not_applicable')),
    unit TEXT,
    source_id TEXT REFERENCES source_references(id),
    evidence_level TEXT, derivation TEXT,
    PRIMARY KEY(snapshot_id,attribute_id)
);

CREATE TABLE IF NOT EXISTS character_professions (
    id TEXT PRIMARY KEY NOT NULL,
    character_id TEXT NOT NULL REFERENCES character_profiles(entity_id),
    profession_id TEXT NOT NULL REFERENCES professions(entity_id),
    rule_revision INTEGER NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('main','secondary')),
    acquired_chapter INTEGER NOT NULL,
    active INTEGER NOT NULL CHECK(active IN (0,1)),
    sort_order INTEGER NOT NULL,
    source_id TEXT REFERENCES source_references(id),
    FOREIGN KEY(profession_id,rule_revision) REFERENCES profession_mechanics_versions(profession_id,revision)
);
CREATE UNIQUE INDEX IF NOT EXISTS ix_character_main_profession ON character_professions(character_id) WHERE role='main' AND active=1;
CREATE TABLE IF NOT EXISTS character_profession_stages (
    instance_id TEXT NOT NULL REFERENCES character_professions(id),
    position INTEGER NOT NULL,
    stage_key TEXT NOT NULL,
    level INTEGER NOT NULL CHECK(level >= 1),
    PRIMARY KEY(instance_id,position),
    UNIQUE(instance_id,stage_key)
);
CREATE TABLE IF NOT EXISTS growth_events (
    id TEXT PRIMARY KEY NOT NULL,
    character_id TEXT NOT NULL REFERENCES character_profiles(entity_id),
    revision INTEGER NOT NULL,
    kind TEXT NOT NULL,
    chapter INTEGER NOT NULL CHECK(chapter >= 0),
    source_id TEXT REFERENCES source_references(id),
    evidence TEXT,
    before_json TEXT NOT NULL,
    after_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(character_id,revision)
);
CREATE TABLE IF NOT EXISTS character_skill_instances (
    id TEXT PRIMARY KEY NOT NULL,
    character_id TEXT NOT NULL REFERENCES character_profiles(entity_id),
    definition_id TEXT NOT NULL REFERENCES skills(entity_id),
    kind TEXT NOT NULL CHECK(kind IN ('skill','perk')),
    level INTEGER CHECK(level >= 1),
    acquired_chapter INTEGER NOT NULL,
    active INTEGER NOT NULL CHECK(active IN (0,1)),
    effect_ref TEXT,
    source_id TEXT REFERENCES source_references(id)
);
CREATE TABLE IF NOT EXISTS character_equipment_instances (
    id TEXT PRIMARY KEY NOT NULL,
    character_id TEXT NOT NULL REFERENCES character_profiles(entity_id),
    definition_id TEXT NOT NULL REFERENCES equipment(entity_id),
    level INTEGER CHECK(level >= 1),
    acquired_chapter INTEGER NOT NULL,
    active INTEGER NOT NULL CHECK(active IN (0,1)),
    effect_ref TEXT,
    source_id TEXT REFERENCES source_references(id)
);
CREATE TABLE IF NOT EXISTS character_snapshot_context (
    snapshot_id TEXT PRIMARY KEY NOT NULL REFERENCES character_snapshots(id),
    growth_revision INTEGER NOT NULL,
    state_json TEXT NOT NULL
);
