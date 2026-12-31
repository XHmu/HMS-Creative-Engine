import {useEffect, useRef, useState, type DragEvent, type PointerEvent} from 'react';
import {Upload} from 'lucide-react';
import './profession-routes.css';
import {parseLossless,stringifyLossless} from './losslessJson';

type Api = (path:string, method?:string, body?:unknown)=>Promise<any>;
type Direction = {id:string; name:string};
type Marker = {id:string; label:string; x:number};
type Stage = {
  id:string; name:string|null; direction_id:string|null; marker_id:string|null; max_level:number|null;
  x:number; y:number; placeholder:boolean; description:string; prerequisites:string; effects:string;
  source_type:string; evidence_grade:string; verification_status:string; source_id:string|null;
  created_at?:string|null; updated_at?:string|null;
};
type Link = {id:string; source:string; target:string; kind:string; condition:string};
type Graph = {system:string; directions:Direction[]; markers:Marker[]; nodes:Stage[]; links:Link[]};
type Document = {revision:number; graph:Graph};
const kinds:Record<string,string> = {
  prerequisite:'前置', progression:'进阶', branch:'分支', merge:'汇合', conversion:'转职', exclusive:'互斥', unlock:'特殊解锁',
};
const sourceTypes = {unknown:'待核实',canon:'原著',fanmade:'同人',original:'原创'};
const verification = {unverified:'未核验',transcribed:'已转录',verified:'已核验',disputed:'有争议',rejected:'已否决'};
const id = (prefix:string)=>prefix+'_'+crypto.randomUUID().replace(/-/g,'');
const clamp = (value:number)=>Math.max(0,Math.min(10000,Math.round(value)));

function stage(x:number,y:number,placeholder:boolean):Stage {
  return {id:id('stage'), name:placeholder?null:'新职阶',x,y,placeholder,direction_id:null,marker_id:null,
    max_level:null,description:'',prerequisites:'',effects:'',source_type:placeholder?'unknown':'original',
    evidence_grade:'D',verification_status:'unverified',source_id:null};
}

function template(system:string):Graph {
  const directions=[{id:'a',name:'机械师方向'},{id:'b',name:'枪炮师方向'},{id:'c',name:'械武者方向'}];
  const markers=[{id:'first',label:'一转',x:230},{id:'second',label:'二转',x:675}];
  const start=stage(45,200,true);
  const end=stage(915,200,true);
  const nodes=[start,end];
  const links:Link[]=[];
  directions.forEach((direction,index)=>{
    const first={...stage(280,90+index*115,true),direction_id:direction.id,marker_id:'first'};
    const later={...stage(730,90+index*115,true),direction_id:direction.id,marker_id:'second'};
    nodes.push(first,later);
    for(const [source,target,kind] of [[start.id,first.id,'branch'],[first.id,later.id,'progression'],[later.id,end.id,'merge']]){
      links.push({id:id('link'),source,target,kind,condition:''});
    }
  });
  return {system,directions,markers,nodes,links};
}

function options(values:Record<string,string>){
  return Object.entries(values).map(([key,label])=><option key={key} value={key}>{label}</option>);
}

type DragState = {startX:number;startY:number;original:Graph; ids:Set<string>};
type Wire = {source:string; x:number; y:number};

export default function ProfessionRoutes({professionId,api,sources,readOnly=false}:{
  professionId:string;api:Api;sources:{id:string;title:string}[];readOnly?:boolean;
}){
  const url='/professions/'+encodeURIComponent(professionId)+'/route';
  const [record,setRecord]=useState<Document>();
  const [graph,setGraph]=useState<Graph>();
  const [undo,setUndo]=useState<Graph[]>([]);
  const [redo,setRedo]=useState<Graph[]>([]);
  const [selected,setSelected]=useState<string[]>([]);
  const [edge,setEdge]=useState('');
  const [kind,setKind]=useState('progression');
  const [zoom,setZoom]=useState(1);
  const [pan,setPan]=useState(false);
  const [wire,setWire]=useState<Wire>();
  const [message,setMessage]=useState('');
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const surface=useRef<HTMLDivElement>(null);
  const viewport=useRef<HTMLDivElement>(null);
  const drag=useRef<DragState|null>(null);
  const panStart=useRef<{x:number;y:number;left:number;top:number}|null>(null);
  const wireStart=useRef<string|null>(null);
  const dirty=Boolean(record&&graph&&stringifyLossless(record.graph)!==stringifyLossless(graph));

  async function execute(action:()=>Promise<void>){
    setBusy(true);setError('');setMessage('');
    try { await action(); } catch(e){setError((e as Error).message);} finally{setBusy(false);}
  }
  async function reload(){
    const next:Document=await api(url);
    setRecord(next);setGraph(next.graph);setUndo([]);setRedo([]);setSelected([]);setEdge('');
  }
  useEffect(()=>{
    let live=true;
    api(url).then((next:Document)=>{if(live){setRecord(next);setGraph(next.graph);}})
      .catch(e=>{if(live)setError(e.message);});
    return ()=>{live=false;};
  },[api,url]);
  useEffect(()=>{
    if(!dirty) return;
    const prevent=(event:BeforeUnloadEvent)=>event.preventDefault();
    window.addEventListener('beforeunload',prevent);
    return ()=>window.removeEventListener('beforeunload',prevent);
  },[dirty]);

  if(!graph||!record) return <p role={error?'alert':undefined}>{error||'正在读取职业路线…'}</p>;
  const data=graph;
  const node=data.nodes.find(item=>item.id===selected[selected.length-1]);
  const link=data.links.find(item=>item.id===edge);
  const map=new Map(data.nodes.map(item=>[item.id,item]));
  const width=Math.max(1120,...data.nodes.map(n=>n.x+210),...data.markers.map(m=>m.x+120));
  const height=Math.max(480,...data.nodes.map(n=>n.y+130));
  const locked=readOnly||busy;

  function commit(next:Graph,original=data){
    if(locked) return;
    setUndo(values=>[...values.slice(-49),original]);setRedo([]);setGraph(next);setMessage('');
  }
  function edit(update:(draft:Graph)=>void){
    const next=structuredClone(data);update(next);commit(next);
  }
  function updateNode(id:string,fields:Partial<Stage>){
    edit(d=>{d.nodes=d.nodes.map(n=>n.id===id?{...n,...fields}:n);});
  }
  function point(event:{clientX:number;clientY:number}){
    const rect=surface.current!.getBoundingClientRect();
    return {x:clamp((event.clientX-rect.left)/zoom),y:clamp((event.clientY-rect.top)/zoom)};
  }
  function addNode(placeholder:boolean,x=50+(data.nodes.length%5)*205,y=85+Math.floor(data.nodes.length/5)*110){
    const next=stage(x,y,placeholder);
    edit(d=>d.nodes.push(next));setSelected([next.id]);setEdge('');
  }
  function drop(event:DragEvent<HTMLDivElement>){
    if(locked) return;
    event.preventDefault();
    const type=event.dataTransfer.getData('application/x-hms-route-node');
    if(!['stage','placeholder'].includes(type)) return;
    const {x,y}=point(event);addNode(type==='placeholder',x,y);
  }
  function startNode(event:PointerEvent<HTMLDivElement>,current:Stage){
    if(locked||pan||event.button!==0||(event.target as HTMLElement).closest('.route-port')) return;
    event.stopPropagation();setEdge('');
    if(event.shiftKey){
      setSelected(items=>items.includes(current.id)?items.filter(item=>item!==current.id):[...items,current.id]);
      return;
    }
    const ids=selected.includes(current.id)?selected:[current.id];
    setSelected(ids);
    drag.current={startX:event.clientX,startY:event.clientY,original:data,ids:new Set(ids)};
    event.currentTarget.setPointerCapture(event.pointerId);
  }
  function move(event:PointerEvent){
    if(wireStart.current){setWire({source:wireStart.current,...point(event)});return;}
    if(panStart.current&&viewport.current){
      const pos=panStart.current;
      viewport.current.scrollLeft=pos.left+pos.x-event.clientX;
      viewport.current.scrollTop=pos.top+pos.y-event.clientY;
      return;
    }
    const state=drag.current;
    if(!state) return;
    const dx=(event.clientX-state.startX)/zoom,dy=(event.clientY-state.startY)/zoom;
    setGraph({...state.original,nodes:state.original.nodes.map(n=>state.ids.has(n.id)
      ?{...n,x:clamp(n.x+dx),y:clamp(n.y+dy)}:n)});
  }
  function finish(event:PointerEvent){
    panStart.current=null;
    if(wireStart.current){
      const from=wireStart.current;
      const target=document.elementFromPoint(event.clientX,event.clientY)?.closest<HTMLElement>('[data-route-target]')?.dataset.routeTarget;
      wireStart.current=null;setWire(undefined);
      if(target) connect(from,target);
      return;
    }
    if(drag.current){
      const original=drag.current.original;drag.current=null;
      if(stringifyLossless(original)!==stringifyLossless(data)) commit(data,original);
    }
  }
  function cancel(){
    if(drag.current) setGraph(drag.current.original);
    drag.current=null;panStart.current=null;wireStart.current=null;setWire(undefined);
  }
  function connect(from:string,to:string){
    if(locked||from===to||!map.has(from)||!map.has(to))return;
    if(data.links.some(item=>item.kind===kind&&(item.source===from&&item.target===to||
      kind==='exclusive'&&item.source===to&&item.target===from))) return;
    const next={id:id('link'),source:from,target:to,kind,condition:''};
    edit(d=>d.links.push(next));setEdge(next.id);setSelected([]);
  }
  function exportGraph(){
    const url=URL.createObjectURL(new Blob([stringifyLossless(data,null,2)],{type:'application/json'}));
    const anchor=document.createElement('a');anchor.href=url;anchor.download='profession-route.json';anchor.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  }

  return <section className="box routes" aria-label="职业路线编辑器">
    <div className="routes-toolbar">
      <h2>职业路线</h2><span>V{record.revision}{dirty?' · 未保存':''}</span>
      <button disabled={locked||!dirty} onClick={()=>void execute(async()=>{
        let saved:Document;
        try{
          saved=await api(url,'PUT',{revision:record.revision,graph:data});
          setMessage('路线已保存');
        }catch(e){
          const err=e as Error & {status?:number};
          if(err.status!==409) throw e;
          const latest:Document=await api(url);
          if(stringifyLossless(latest.graph)!==stringifyLossless(record.graph)) {
            throw new Error('职业路线已被其他操作修改，请刷新后手动合并；当前编辑仍保留');
          }
          saved=await api(url,'PUT',{revision:latest.revision,graph:data});
          setMessage('成长或副职业配置已更新版本，路线按最新版本保存');
        }
        setRecord(saved);setGraph(saved.graph);setUndo([]);setRedo([]);
      })}>保存路线</button>
      <button className="light" disabled={busy} onClick={()=>{if(!dirty||confirm('放弃未保存的路线修改？'))void execute(reload);}}>重新加载</button>
      <button className="light" disabled={locked||!undo.length} onClick={()=>{
        setGraph(undo[undo.length-1]);setUndo(undo.slice(0,-1));setRedo([...redo,data]);
      }}>撤销</button>
      <button className="light" disabled={locked||!redo.length} onClick={()=>{
        setGraph(redo[redo.length-1]);setRedo(redo.slice(0,-1));setUndo([...undo,data]);
      }}>重做</button>
      <button className="light" onClick={exportGraph}>导出路线 JSON</button>
      <label className="upload"><Upload size={16}/>导入路线 JSON<input aria-label="导入路线 JSON" type="file" accept=".json,application/json" disabled={locked} onChange={e=>{
        const file=e.target.files?.[0];e.target.value='';
        if(!file)return;
        void execute(async()=>{
          const checked:Document=await api(url+'/preview','POST',{revision:record.revision,graph:parseLossless(await file.text())});
          commit(checked.graph);setSelected([]);setEdge('');setMessage('导入预览已载入，保存后写入');
        });
      }}/></label>
    </div>
    {message&&<p role="status">{message}</p>}{error&&<p role="alert">{error}</p>}
    <p>{readOnly?'原著基准路线只读，可导出后导入原创职业。':'路线设计记录职阶、关系与来源。人物计算继续使用职阶成长配置中的明确规则。'}</p>
    <div className="routes-workspace">
      <aside className="routes-tools">
        <h3>素材库</h3>
        {[false,true].map(placeholder=><button key={String(placeholder)} disabled={locked} draggable={!locked}
          onDragStart={e=>e.dataTransfer.setData('application/x-hms-route-node',placeholder?'placeholder':'stage')}
          onClick={()=>addNode(placeholder)}>{placeholder?'添加占位':'添加职阶节点'}</button>)}
        <button disabled={locked} onClick={()=>{if(!data.nodes.length||confirm('用结构模板替换未保存的路线设计？')){
          commit(template(data.system));setSelected([]);setEdge('');
        }}}>复制机械系结构</button>
        <button disabled={locked} onClick={()=>edit(d=>d.markers.push({id:id('marker'),label:'一转',x:220+d.markers.length*230}))}>添加阶段</button>
        <button disabled={locked} onClick={()=>edit(d=>d.directions.push({id:id('direction'),name:'方向 '+(d.directions.length+1)}))}>添加方向</button>
        <label>连线类型<select aria-label="连线类型" value={kind} onChange={e=>setKind(e.target.value)}>{options(kinds)}</select></label>
        <p>拖动节点右侧连接点到另一节点。按 Shift 多选；也可选中两个节点后连接。</p>
        <button disabled={locked||selected.length!==2} onClick={()=>connect(selected[0],selected[1])}>连接选中节点</button>
      </aside>
      <div className="routes-center">
        <div className="routes-toolbar">
          <label>缩放 <input aria-label="画布缩放" type="range" min=".5" max="1.5" step=".1" value={zoom} onChange={e=>setZoom(e.target.valueAsNumber)}/></label>
          <button className="light" aria-pressed={pan} onClick={()=>setPan(!pan)}>平移画布</button>
          <button className="light" disabled={locked} onClick={()=>edit(d=>d.nodes.forEach((n,i)=>{n.x=50+i%5*205;n.y=85+Math.floor(i/5)*110;}))}>网格排列</button>
        </div>
        <div ref={viewport} className={'route-viewport'+(pan?' panning':'')} onDragOver={e=>e.preventDefault()} onDrop={drop}
          onPointerMove={move} onPointerUp={finish} onPointerCancel={cancel} onPointerDown={e=>{
            if(!pan||e.button!==0)return;
            const vp=viewport.current!;panStart.current={x:e.clientX,y:e.clientY,left:vp.scrollLeft,top:vp.scrollTop};
            vp.setPointerCapture(e.pointerId);
          }}>
          <div style={{width:width*zoom,height:height*zoom,position:'relative'}}>
            <div ref={surface} className="route-surface" style={{width,height,transform:'scale('+zoom+')'}}>
              <svg className="route-wires" width={width} height={height} aria-label="路线关系">
                <defs><marker id={'route-arrow-'+professionId} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto">
                  <path d="M0 0 L10 5 L0 10 Z" fill="context-stroke"/>
                </marker></defs>
                {data.links.map(item=>{
                  const a=map.get(item.source),b=map.get(item.target);
                  if(!a||!b)return null;
                  const x1=a.x+164,y1=a.y+35,x2=b.x,y2=b.y+35,mid=(x1+x2)/2;
                  return <g key={item.id} className={'route-wire '+item.kind+(item.id===edge?' selected':'')} onClick={()=>{setEdge(item.id);setSelected([]);}}>
                    <path d={`M ${x1},${y1} C ${mid},${y1} ${mid},${y2} ${x2},${y2}`} markerEnd={'url(#route-arrow-'+professionId+')'}/>
                    <text x={mid} y={(y1+y2)/2-7}>{kinds[item.kind]}</text>
                  </g>;
                })}
                {wire&&map.has(wire.source)&&<line className="route-wire-preview" x1={map.get(wire.source)!.x+164}
                  y1={map.get(wire.source)!.y+35} x2={wire.x} y2={wire.y}/>}
              </svg>
              {data.markers.map(marker=><div key={marker.id} className="route-marker" style={{left:marker.x}}>{marker.label}</div>)}
              {data.nodes.map(n=><div key={n.id} data-route-target={n.id} className={'route-node'+(selected.includes(n.id)?' selected':'')+(n.placeholder?' placeholder':'')}
                style={{left:n.x,top:n.y}} onPointerDown={e=>startNode(e,n)}>
                <button className="route-node-name" onClick={e=>{
                  if(e.detail===0){setSelected([n.id]);setEdge('');}
                }}>{n.name||'待补职阶'}</button>
                <small>{data.directions.find(d=>d.id===n.direction_id)?.name??'未分配方向'} · {n.max_level===null?'上限未知':'Lv.'+n.max_level}</small>
                <button type="button" className="route-port" aria-label={'从 '+(n.name??'待补职阶')+' 连线'} disabled={locked||pan}
                  onPointerDown={e=>{if(e.button!==0)return;e.stopPropagation();wireStart.current=n.id;setWire({source:n.id,...point(e)});e.currentTarget.setPointerCapture(e.pointerId);}}>+</button>
              </div>)}
            </div>
          </div>
        </div>
      </div>
      <aside className="routes-inspector">
        <label>职业体系<input value={data.system} disabled={locked} onChange={e=>edit(d=>{d.system=e.target.value;})}/></label>
        {node&&<fieldset disabled={locked}>
          <legend>职阶属性</legend>
          <label>职阶名称<input value={node.name??''} onChange={e=>updateNode(node.id,{name:e.target.value||null})}/></label>
          <label><input type="checkbox" checked={node.placeholder} onChange={e=>updateNode(node.id,{placeholder:e.target.checked})}/> 占位节点</label>
          <label>等级上限<input type="number" min={1} max={10000} value={node.max_level??''} onChange={e=>updateNode(node.id,{max_level:e.target.value===''?null:e.target.valueAsNumber})}/></label>
          <label>专业方向<select value={node.direction_id??''} onChange={e=>updateNode(node.id,{direction_id:e.target.value||null})}>
            <option value="">未分配</option>{data.directions.map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
          <label>进阶阶段<select value={node.marker_id??''} onChange={e=>updateNode(node.id,{marker_id:e.target.value||null})}>
            <option value="">未分配</option>{data.markers.map(m=><option key={m.id} value={m.id}>{m.label}</option>)}</select></label>
          {(['description','prerequisites','effects'] as const).map(key=><label key={key}>{({description:'描述与备注',prerequisites:'前置条件',effects:'职业效果'})[key]}
            <textarea value={node[key]} onChange={e=>updateNode(node.id,{[key]:e.target.value})}/></label>)}
          <label>来源类型<select value={node.source_type} onChange={e=>updateNode(node.id,{source_type:e.target.value})}>{options(sourceTypes)}</select></label>
          <label>来源档案<select value={node.source_id??''} onChange={e=>updateNode(node.id,{source_id:e.target.value||null})}>
            <option value="">未关联</option>{sources.map(s=><option key={s.id} value={s.id}>{s.title}</option>)}</select></label>
          <label>证据等级<select value={node.evidence_grade} onChange={e=>updateNode(node.id,{evidence_grade:e.target.value})}>
            {['A','B','C','D','E'].map(grade=><option key={grade}>{grade}</option>)}</select></label>
          <label>核验状态<select value={node.verification_status} onChange={e=>updateNode(node.id,{verification_status:e.target.value})}>{options(verification)}</select></label>
          <button className="light" onClick={()=>{const copy={...node,id:id('stage'),x:clamp(node.x+35),y:clamp(node.y+65),created_at:null,updated_at:null};
            edit(d=>d.nodes.push(copy));setSelected([copy.id]);}}>复制节点</button>
          <button className="light" onClick={()=>{if(confirm('删除选中节点及其连线？')){
            edit(d=>{d.nodes=d.nodes.filter(n=>!selected.includes(n.id));d.links=d.links.filter(l=>!selected.includes(l.source)&&!selected.includes(l.target));});
            setSelected([]);
          }}}>删除选中节点</button>
        </fieldset>}
        {link&&<fieldset disabled={locked}><legend>关系属性</legend>
          <p>{map.get(link.source)?.name??'占位'} → {map.get(link.target)?.name??'占位'}</p>
          <label>关系类型<select value={link.kind} onChange={e=>edit(d=>{d.links=d.links.map(l=>l.id===link.id?{...l,kind:e.target.value}:l);})}>{options(kinds)}</select></label>
          <label>条件说明<textarea value={link.condition} onChange={e=>edit(d=>{d.links=d.links.map(l=>l.id===link.id?{...l,condition:e.target.value}:l);})}/></label>
          <button className="light" onClick={()=>{edit(d=>{d.links=d.links.filter(l=>l.id!==link.id);});setEdge('');}}>删除关系</button>
        </fieldset>}
        <details><summary>方向与阶段</summary>
          {data.directions.map(d=><div className="routes-toolbar" key={d.id}><label>方向名称<input disabled={locked} value={d.name}
            onChange={e=>edit(g=>{g.directions=g.directions.map(x=>x.id===d.id?{...x,name:e.target.value}:x);})}/></label>
            <button className="light" disabled={locked} onClick={()=>edit(g=>{g.directions=g.directions.filter(x=>x.id!==d.id);
              g.nodes=g.nodes.map(n=>n.direction_id===d.id?{...n,direction_id:null}:n);})}>移除方向</button></div>)}
          {data.markers.map(m=><div className="routes-toolbar" key={m.id}><label>阶段名称<input disabled={locked} value={m.label}
            onChange={e=>edit(g=>{g.markers=g.markers.map(x=>x.id===m.id?{...x,label:e.target.value}:x);})}/></label>
            <label>阶段位置<input disabled={locked} type="number" min={0} max={10000} value={m.x}
              onChange={e=>edit(g=>{g.markers=g.markers.map(x=>x.id===m.id?{...x,x:clamp(e.target.valueAsNumber||0)}:x);})}/></label>
            <button className="light" disabled={locked} onClick={()=>edit(g=>{g.markers=g.markers.filter(x=>x.id!==m.id);
              g.nodes=g.nodes.map(n=>n.marker_id===m.id?{...n,marker_id:null}:n);})}>移除阶段</button></div>)}
        </details>
      </aside>
    </div>
  </section>;
}
