"""Unified skill, perk, equipment definition and acquisition batch model."""
import csv, io, json
from typing import Literal
from pydantic import Field, model_validator
from .mechanics import Model
from .lossless_json import loads as strict_json_loads
Kind = Literal["skill","perk","equipment"]
class Acquisition(Model):
    lifecycle: Literal["permanent","equipment_dependent","temporary","expired"] = "permanent"
    expires_chapter: int|None = Field(default=None,ge=0,strict=True)
    character_id:str=Field(min_length=2,max_length=64)
    chapter:int=Field(ge=0,strict=True)
    method:str=Field(min_length=1,max_length=120)
    source_id:str|None=None
    evidence:str|None=None
    level:int|None=Field(default=1,ge=1,strict=True)
    effect_ref:str|None=None
class AbilityRecord(Model):
    id:str=Field(min_length=2,max_length=64,pattern=r"^[a-zA-Z0-9_-]+$")
    name:str=Field(min_length=1,max_length=200)
    kind:Kind
    source_type:str="fanmade"
    canon_status:str="proposed"
    detail:dict={}
    acquisition:Acquisition|None=None
class Batch(Model):
    format:Literal["json","csv"]
    content:str=Field(min_length=1,max_length=1_000_000)
    commit:bool=False
def decode(batch):
    if batch.format=="json":
        raw=strict_json_loads(batch.content)
        if isinstance(raw,dict): raw=raw.get("records")
        if not isinstance(raw,list): raise ValueError("JSON 必须是能力记录数组或 records 对象")
        return raw
    reader=csv.DictReader(io.StringIO(batch.content.lstrip("﻿"),newline=""),strict=True)
    if not reader.fieldnames or len(set(reader.fieldnames))!=len(reader.fieldnames) or not {"id","name","kind"}<=set(reader.fieldnames):
        raise ValueError("CSV 必须包含唯一的 id、name、kind 列")
    result=[]
    for row in reader:
        if None in row or any(value is None for value in row.values()): raise ValueError("CSV 列数与标题不一致")
        values={key:value.strip() for key,value in row.items() if value.strip()}
        if "detail" in values: values["detail"]=strict_json_loads(values["detail"])
        result.append(values)
    return result
def parse(batch):
    try: raw=decode(batch)
    except (ValueError,csv.Error) as exc:return [],[{"index":0,"status":"invalid","message":str(exc)}]
    valid=[]; errors=[]
    for index,value in enumerate(raw,1):
        try:valid.append((index,AbilityRecord.model_validate(value)))
        except Exception as exc:errors.append({"index":index,"status":"invalid","message":str(exc)})
    return valid,errors
