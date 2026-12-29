"""Structured profession route design stored in versioned mechanics plans."""
from collections import deque
from typing import Annotated, Literal

from pydantic import Field, model_validator

from pydantic import BaseModel, ConfigDict, StringConstraints

Key = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
Level = Annotated[int, Field(strict=True, ge=1, le=10000)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


Text = Annotated[str, Field(min_length=1, max_length=160)]
Note = Annotated[str, Field(max_length=4000)]
Coordinate = Annotated[int, Field(ge=0, le=10000)]


class Direction(Model):
    id: Key
    name: Text


class Marker(Model):
    id: Key
    label: Text
    x: Coordinate


class RouteNode(Model):
    id: Key
    name: Text | None = None
    direction_id: Key | None = None
    marker_id: Key | None = None
    max_level: Level | None = None
    x: Coordinate
    y: Coordinate
    placeholder: bool = False
    description: Note = ""
    prerequisites: Note = ""
    effects: Note = ""
    source_type: Literal["unknown", "canon", "fanmade", "original"] = "original"
    source_id: str | None = Field(default=None, min_length=1, max_length=200)
    evidence_grade: Literal["A", "B", "C", "D", "E"] = "D"
    verification_status: Literal["unverified", "transcribed", "verified", "disputed", "rejected"] = "unverified"
    created_at: str | None = None
    updated_at: str | None = None

    @model_validator(mode="after")
    def validate_node(self):
        if not self.placeholder and not self.name:
            raise ValueError("正式职阶必须有名称")
        if self.verification_status == "verified" and not self.source_id:
            raise ValueError("已核验职阶须关联来源")
        return self


class RouteLink(Model):
    id: Key
    source: Key
    target: Key
    kind: Literal["prerequisite", "progression", "branch", "merge", "conversion", "exclusive", "unlock"]
    condition: Note = ""


class RouteGraph(Model):
    system: Text
    directions: list[Direction] = Field(default_factory=list, max_length=100)
    markers: list[Marker] = Field(default_factory=list, max_length=100)
    nodes: list[RouteNode] = Field(default_factory=list, max_length=200)
    links: list[RouteLink] = Field(default_factory=list, max_length=600)

    @model_validator(mode="after")
    def validate_graph(self):
        directions = {item.id for item in self.directions}
        markers = {item.id for item in self.markers}
        nodes = {item.id for item in self.nodes}
        links = {item.id for item in self.links}
        collections = (directions, markers, nodes, links)
        if any(len(ids) != len(items) for ids, items in
               zip(collections, (self.directions, self.markers, self.nodes, self.links))):
            raise ValueError("路线标识重复")
        for node in self.nodes:
            if ((node.direction_id and node.direction_id not in directions)
                    or (node.marker_id and node.marker_id not in markers)):
                raise ValueError("职阶引用了不存在的方向或阶段")
        seen = set()
        outgoing = {key: [] for key in nodes}
        indegree = dict.fromkeys(nodes, 0)
        for link in self.links:
            if link.source == link.target or not {link.source, link.target} <= nodes:
                raise ValueError("关系必须连接两个不同的现有职阶")
            pair = (link.kind, *sorted((link.source, link.target))) if link.kind == "exclusive" else (
                link.kind, link.source, link.target
            )
            if pair in seen:
                raise ValueError("路线关系重复")
            seen.add(pair)
            if link.kind in ("prerequisite", "progression", "branch", "merge", "unlock"):
                outgoing[link.source].append(link.target)
                indegree[link.target] += 1
        ready = deque(key for key, degree in indegree.items() if not degree)
        visited = 0
        while ready:
            visited += 1
            for target in outgoing[ready.popleft()]:
                indegree[target] -= 1
                if indegree[target] == 0:
                    ready.append(target)
        if visited != len(nodes):
            raise ValueError("进阶和前置关系不能形成循环")
        return self


class RouteDocument(Model):
    revision: int = Field(ge=0)
    graph: RouteGraph
