import csv,io,json
from typing import Literal
from pydantic import Field
from .mechanics import Model
from .character_growth import EventKind
from .lossless_json import loads as strict_json_loads
class EventRecord(Model):
 character_id:str=Field(min_length=2,max_length=64);kind:EventKind;chapter:int=Field(ge=0,strict=True);source_id:str|None=None;evidence:str|None=None;instance_id:str|None=None;definition_id:str|None=None;role:Literal['main','secondary']|None=None;stage_key:str|None=None;level:int|None=Field(default=None,ge=1,strict=True);skill_kind:Literal['skill','perk']='skill';effect_ref:str|None=None;before:dict|None=None;after:dict|None=None
class Batch(Model):
 format:Literal['json','csv'];content:str=Field(min_length=1,max_length=1000000);commit:bool=False
def parse(batch):
 try:
  if batch.format=='json': raw=strict_json_loads(batch.content);raw=raw.get('records') if isinstance(raw,dict) else raw
  else:
   reader=csv.DictReader(io.StringIO(batch.content.lstrip('\ufeff'),newline=''),strict=True);raw=[{k:v.strip() for k,v in row.items() if v.strip()} for row in reader]
  if not isinstance(raw,list): raise ValueError('JSON 必须为记录数组')
 except (ValueError,csv.Error) as exc:return [],[{'index':0,'status':'invalid','message':str(exc)}]
 valid=[];errors=[]
 for i,item in enumerate(raw,1):
  try:valid.append((i,EventRecord.model_validate(item)))
  except Exception as exc:errors.append({'index':i,'status':'invalid','message':str(exc)})
 return valid,errors
