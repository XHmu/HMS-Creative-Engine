from datetime import datetime, timezone
from sqlalchemy import String, Text, Integer, Float, Boolean, ForeignKey, DateTime, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from backend.app.db import Base

def now():
    return datetime.now(timezone.utc)

class Entity(Base):
    __tablename__ = "entities"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(40), index=True)
    name: Mapped[str] = mapped_column(String(200), index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_type: Mapped[str] = mapped_column(String(20), default="fanmade", index=True)
    canon_status: Mapped[str] = mapped_column(String(20), default="proposed")
    status: Mapped[str] = mapped_column(String(20), default="active")
    current_version: Mapped[int] = mapped_column(Integer, default=1)
    metadata_json: Mapped[str] = mapped_column("metadata", Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

class EntityAlias(Base):
    __tablename__ = "entity_aliases"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"), index=True)
    alias: Mapped[str] = mapped_column(String(200), index=True)

class SourceReference(Base):
    __tablename__ = "source_references"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    source_type: Mapped[str] = mapped_column(String(30), default="canon")
    title: Mapped[str] = mapped_column(String(300))
    chapter_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chapter_title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    location: Mapped[str | None] = mapped_column(String(500), nullable=True)
    quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class EntitySource(Base):
    __tablename__ = "entity_sources"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"), index=True)
    source_id: Mapped[str] = mapped_column(ForeignKey("source_references.id", ondelete="CASCADE"), index=True)
    evidence_type: Mapped[str] = mapped_column(String(30), default="explicit")
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    __table_args__ = (UniqueConstraint("entity_id", "source_id"),)

class FieldProvenance(Base):
    __tablename__ = "field_provenance"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"), index=True)
    field_path: Mapped[str] = mapped_column(String(200))
    source_id: Mapped[str] = mapped_column(ForeignKey("source_references.id", ondelete="CASCADE"))
    evidence_type: Mapped[str] = mapped_column(String(30), default="explicit")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

class CharacterProfile(Base):
    __tablename__ = "character_profiles"
    entity_id: Mapped[str] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"), primary_key=True)
    gender: Mapped[str | None] = mapped_column(String(30), nullable=True)
    race_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    birth_date: Mapped[str | None] = mapped_column(String(100), nullable=True)
    origin_location_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    faction_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    personality_json: Mapped[str] = mapped_column(Text, default="{}")
    appearance_json: Mapped[str] = mapped_column(Text, default="{}")
    background: Mapped[str | None] = mapped_column(Text, nullable=True)
    biography: Mapped[str | None] = mapped_column(Text, nullable=True)
    extra_data: Mapped[str] = mapped_column(Text, default="{}")

class Profession(Base):
    __tablename__ = "professions"
    entity_id: Mapped[str] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"), primary_key=True)
    profession_category: Mapped[str | None] = mapped_column(String(80), nullable=True)
    parent_profession_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    base_attributes_json: Mapped[str] = mapped_column(Text, default="{}")
    growth_rules_json: Mapped[str] = mapped_column(Text, default="{}")
    special_traits_json: Mapped[str] = mapped_column(Text, default="{}")
    is_advanced: Mapped[bool] = mapped_column(Boolean, default=False)

class Skill(Base):
    __tablename__ = "skills"
    entity_id: Mapped[str] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"), primary_key=True)
    skill_category: Mapped[str | None] = mapped_column(String(80), nullable=True)
    skill_rank: Mapped[str | None] = mapped_column(String(80), nullable=True)
    max_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    profession_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    acquisition_methods_json: Mapped[str] = mapped_column(Text, default="[]")
    prerequisites_json: Mapped[str] = mapped_column(Text, default="{}")

class Equipment(Base):
    __tablename__ = "equipment"
    entity_id: Mapped[str] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"), primary_key=True)
    equipment_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    quality: Mapped[str | None] = mapped_column(String(80), nullable=True)
    required_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    attribute_effects_json: Mapped[str] = mapped_column(Text, default="[]")
    special_effects_json: Mapped[str] = mapped_column(Text, default="[]")
    durability: Mapped[float | None] = mapped_column(Float, nullable=True)

class AttributeDefinition(Base):
    __tablename__ = "attribute_definitions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    key: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(100))
    category: Mapped[str] = mapped_column(String(80), default="basic")
    data_type: Mapped[str] = mapped_column(String(20), default="number")
    unit: Mapped[str | None] = mapped_column(String(40), nullable=True)
    default_value: Mapped[str] = mapped_column(Text, default="0")
    min_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    display_group: Mapped[str] = mapped_column(String(80), default="基础属性")
    display_order: Mapped[int] = mapped_column(Integer, default=0)
    is_advanced: Mapped[bool] = mapped_column(Boolean, default=False)

class RuleSet(Base):
    __tablename__ = "rule_sets"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    base_rule_set_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    version: Mapped[str] = mapped_column(String(30), default="1.0.0")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)

class EntityVersion(Base):
    __tablename__ = "entity_versions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"), index=True)
    version_number: Mapped[int] = mapped_column(Integer)
    snapshot_json: Mapped[str] = mapped_column(Text)
    change_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint("entity_id", "version_number"),)

class EntityRelation(Base):
    __tablename__ = "entity_relations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_entity_id: Mapped[str] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"), index=True)
    target_entity_id: Mapped[str] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"), index=True)
    relation_type: Mapped[str] = mapped_column(String(60), index=True)
    direction: Mapped[str] = mapped_column(String(20), default="directed")
    metadata_json: Mapped[str] = mapped_column("metadata", Text, default="{}")
