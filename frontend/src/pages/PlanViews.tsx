import {useEffect,useMemo,useState} from 'react'
import {Background,Controls,Handle,MarkerType,Position,ReactFlow,ReactFlowProvider,useNodesState,useReactFlow,type Node,type NodeProps} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import {BookOpen,Boxes,Check,ChevronRight,Download,FileText,FolderTree,GitBranch,Layers3,List,Network,ScanLine,Search,ShieldCheck} from 'lucide-react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import {Badge,Empty,Heading,Notice,PanelHead,SearchBox} from '../components/UI'
import {api,date,message,states,type Plan,type Task} from '../types'

type Props={plan:Plan;inspect:(t:Task)=>void}
export function Wbs({plan,inspect}:Props){
  const [search,setSearch]=useState(''),[priority,setPriority]=useState(''),[status,setStatus]=useState(''),[closed,setClosed]=useState<string[]>([])
  const query=search.trim().toLowerCase()
  const moduleTitle=Object.fromEntries(plan.modules.map(m=>[m.module_id,m.title]))
  const packageTitle=Object.fromEntries(plan.work_packages.map(w=>[w.work_package_id,w.title]))
  const tasks=plan.tasks.filter(t=>(!query||[t.task_id,t.title,t.description,t.module_id,t.work_package_id,moduleTitle[t.module_id],packageTitle[t.work_package_id],...t.requirement_ids].join(' ').toLowerCase().includes(query))&&(!priority||t.priority===priority)&&(!status||t.status===status))
  const toggle=(id:string)=>setClosed(old=>old.includes(id)?old.filter(x=>x!==id):[...old,id])
  const filtered=!!(query||priority||status)
  const hierarchy=new Set(plan.work_packages.filter(w=>plan.modules.some(m=>m.module_id===w.module_id)).map(w=>w.module_id+'/'+w.work_package_id))
  const taskRow=(t:Task,i:number)=><button className="task-row" key={t.task_id+i} onClick={()=>inspect(t)}><FileText size={15}/><code>{t.task_id}</code><b>{t.title}</b><Badge s={t.priority}/><Badge s={t.status}/></button>
  return <><Heading title="WBS 任务树" sub="逐层展开交付模块和工作包，查看可执行任务。"/><section className="panel"><div className="toolbar"><SearchBox value={search} onChange={setSearch}/><select aria-label="优先级筛选" value={priority} onChange={e=>setPriority(e.target.value)}><option value="">全部优先级</option>{['P0','P1','P2','P3'].map(p=><option key={p}>{p}</option>)}</select><select aria-label="任务状态筛选" value={status} onChange={e=>setStatus(e.target.value)}><option value="">全部状态</option>{['todo','in_progress','done','blocked'].map(s=><option key={s} value={s}>{states[s]}</option>)}</select><button onClick={()=>setClosed(closed.length?[]:plan.modules.map(m=>'m'+m.module_id))}>{closed.length?'展开全部':'折叠全部'}</button></div><div className="section-line"><span>交付结构</span><small>共 {tasks.length} 项任务</small></div>
    <div className="tree">{plan.modules.map((m,mi)=>{const matches=tasks.filter(t=>t.module_id===m.module_id);if(filtered&&!matches.length)return null
      return <div className="tree-module" key={m.module_id+mi}><button className="tree-heading" aria-expanded={!closed.includes('m'+m.module_id)} onClick={()=>toggle('m'+m.module_id)}><ChevronRight className={closed.includes('m'+m.module_id)?'':'turned'} size={16}/><Boxes size={19}/><b>{m.title}</b><code>{m.module_id}</code><small>{matches.length} 项任务</small></button>
        {!closed.includes('m'+m.module_id)&&plan.work_packages.filter(w=>w.module_id===m.module_id).map((w,wi)=>{const leaves=matches.filter(t=>t.work_package_id===w.work_package_id);if(filtered&&!leaves.length)return null
          return <div className="tree-package" key={w.work_package_id+wi}><button className="tree-heading" onClick={()=>toggle('w'+w.work_package_id)} aria-expanded={!closed.includes('w'+w.work_package_id)}><ChevronRight size={15} className={closed.includes('w'+w.work_package_id)?'':'turned'}/><Layers3 size={16}/><b>{w.title}</b><code>{w.work_package_id}</code><small>{leaves.length} 项</small></button>{!closed.includes('w'+w.work_package_id)&&leaves.map(taskRow)}</div>})}</div>})}
      {tasks.some(t=>!hierarchy.has(t.module_id+'/'+t.work_package_id))&&<div className="tree-module"><h3>归属待修正</h3>{tasks.filter(t=>!hierarchy.has(t.module_id+'/'+t.work_package_id)).map(taskRow)}</div>}
      {!tasks.length&&<Empty title="没有匹配的任务" icon={Search}>可调整搜索词或筛选条件。</Empty>}</div></section></>
}

type TaskNode=Node<{task:Task;critical:boolean;inspect:(t:Task)=>void},'task'>
function CardNode({data}:NodeProps<TaskNode>){return <div className={'graph-task '+(data.critical?'critical':'')}><Handle type="target" position={Position.Left}/><button onClick={()=>data.inspect(data.task)}><code>{data.task.task_id}</code><strong>{data.task.title}</strong><small>{data.task.estimated_effort} 人时 · {data.task.priority}</small></button><Handle type="source" position={Position.Right}/></div>}
const nodeTypes={task:CardNode}
function GraphCanvas({plan,inspect,critical}:{critical:boolean}&Props){
  const graph=plan.dependencies,flow=useReactFlow()
  const initial=useMemo(()=>{const lanes:Record<number,number>={},seen=new Set<string>();return plan.tasks.filter(t=>{if(seen.has(t.task_id))return false;seen.add(t.task_id);return true}).map(t=>{const level=graph.levels[t.task_id]??0, row=lanes[level]??0;lanes[level]=row+1
    return {id:t.task_id,type:'task' as const,position:{x:level*260,y:row*132},data:{task:t,critical:graph.critical_path.includes(t.task_id),inspect}}})},[plan,inspect,graph])
  const [nodes,setNodes,onNodesChange]=useNodesState(initial)
  useEffect(()=>{setNodes(initial)},[initial,setNodes])
  useEffect(()=>{if(critical&&graph.critical_path.length)void flow.fitView({nodes:graph.critical_path.map(id=>({id})),padding:.25,duration:280})},[critical,flow,graph.critical_path])
  const pathEdges=new Set(graph.critical_path.slice(1).map((id,i)=>graph.critical_path[i]+'>'+id))
  const edges=graph.edges.map(({source,target},i)=>{const hot=pathEdges.has(source+'>'+target);const color=hot?'#228575':'#95a7ad';return {id:'edge'+i,source,target,type:'smoothstep',style:{stroke:color,strokeWidth:hot?2.4:1.4,opacity:critical && !hot ? 0.25 : 1},markerEnd:{type:MarkerType.ArrowClosed,color}}})
  return <div className="graph-canvas"><ReactFlow nodes={nodes} edges={edges} onNodesChange={onNodesChange} nodeTypes={nodeTypes} nodesConnectable={false} edgesReconnectable={false} fitView minZoom={.1} maxZoom={2.5} proOptions={{hideAttribution:true}}><Background color="#c5d3cc" gap={20}/><Controls showInteractive={false}/></ReactFlow></div>
}
export function DependencyView(props:Props){const [focus,setFocus]=useState(false),g=props.plan.dependencies
  return <><Heading title="任务依赖" sub="拖动节点查看前后关系；按预计人时定位关键路径。"/>{g.issues.length>0&&<Notice error>{g.issues.join('；')}</Notice>}<section className="panel"><PanelHead title="依赖关系图" icon={GitBranch}><button className={focus?'selected':''} disabled={!g.critical_path.length} onClick={()=>setFocus(!focus)}><ScanLine size={16}/>{focus?'取消聚焦':'定位关键路径'}</button></PanelHead><ReactFlowProvider><GraphCanvas {...props} critical={focus}/></ReactFlowProvider><div className="graph-legend"><i/> 关键依赖路径 <span>{g.critical_hours} 人时</span></div></section>
    <section className="panel"><PanelHead title="执行顺序" icon={List}/><div className="chips">{g.order.length?g.order.map((id,i)=><button key={id} onClick={()=>props.inspect(props.plan.tasks.find(t=>t.task_id===id)!)}>{i+1}. {id}</button>):'依赖校验通过后可生成执行顺序。'}</div></section></>
}

export function Traceability({plan,inspect}:Props){const [query,setQuery]=useState(''),[uncovered,setUncovered]=useState(false)
  const rows=plan.traceability_matrix.filter(r=>(r.requirement_id+' '+r.title+' '+r.kind).toLowerCase().includes(query.toLowerCase())&&(!uncovered||!r.tasks.length||r.acceptance.some(a=>!a.covered)))
  const mods=Object.fromEntries(plan.modules.map(m=>[m.module_id,m.title])),wps=Object.fromEntries(plan.work_packages.map(w=>[w.work_package_id,w.title]))
  return <><Heading title="需求追溯矩阵" sub="按原始需求核对交付任务及其对应的验收条件。"/><section className="panel"><div className="toolbar"><SearchBox value={query} onChange={setQuery} placeholder="搜索需求编号或名称"/><label className="check"><input type="checkbox" checked={uncovered} onChange={e=>setUncovered(e.target.checked)}/>仅看未覆盖</label><span className="push muted">{rows.length} 条需求</span></div><div className="table-wrap"><table className="trace-table"><thead><tr>{['需求编号 / 名称','交付模块','工作包','关联任务','来源验收条件'].map(s=><th key={s}>{s}</th>)}</tr></thead><tbody>{rows.flatMap(r=>(r.tasks.length?r.tasks:[null]).map((t,i)=><tr key={r.requirement_id+i}>{i===0&&<td rowSpan={Math.max(r.tasks.length,1)}><code>{r.requirement_id}</code><b>{r.title}</b><small>{r.kind}</small>{r.acceptance.filter(a=>!a.covered).map(a=><small className="bad" key={a.id}>未覆盖 · {a.id} {a.text}</small>)}</td>}<td>{t?mods[t.module_id]||t.module_id:'—'}</td><td>{t?wps[t.work_package_id]||t.work_package_id:'—'}</td><td>{t?<button className="link" onClick={()=>inspect(plan.tasks.find(x=>x.task_id===t.task_id)!)}>{t.task_id} · {t.title}</button>:<span className="bad">未覆盖需求</span>}</td><td>{t?r.acceptance.filter(a=>t.acceptance_ids.includes(a.id)).map(a=><div key={a.id}><code>{a.id}</code>{a.text}</div>):'—'}</td></tr>))}</tbody></table></div>{!rows.length&&<Empty title="没有符合筛选条件的需求" icon={ShieldCheck}/>}</section></>
}

interface Doc {revision:number;at:string;status:string}
export function Documents({plan}:{plan:Plan}){
  const [docs,setDocs]=useState<Doc[]>([]),[rev,setRev]=useState(plan.revision),[md,setMd]=useState(''),[error,setError]=useState(''),[closed,setClosed]=useState<number[]>([])
  const base='/api/task-plans/'+plan.plan_id+'/documents'
  useEffect(()=>{let active=true;setError('');api<Doc[]>(base).then(rows=>{if(active)setDocs(rows)}).catch(e=>{if(active)setError(message(e))});return()=>{active=false}},[base,plan.revision])
  useEffect(()=>{let active=true;setMd('');setError('');api<string>(base+'/preview?revision='+rev).then(s=>{if(active)setMd(s)}).catch(e=>{if(active)setError(message(e))});return()=>{active=false}},[base,rev])
  const sections=useMemo(()=>md.split(/^## /m).slice(1).map(part=>{const pos=part.indexOf('\n');return {title:part.slice(0,pos),body:part.slice(pos+1)}}),[md])
  function jump(n:number,task?:string){setClosed(c=>c.filter(x=>x!==n));requestAnimationFrame(()=>document.getElementById(task?'doc-task-'+task:'chapter-'+n)?.scrollIntoView({behavior:'smooth',block:'start'}))}
  return <><Heading title="任务文档" sub={plan.source.project_name+' · TaskPlan V'+plan.plan_version}><a className="button primary" href={base+'/download?revision='+rev} download><Download size={16}/>下载 Markdown</a></Heading>
    {error&&<Notice error>{error}</Notice>}<div className="doc-layout"><aside className="panel doc-index"><PanelHead title="文档目录" icon={BookOpen}/><nav>{sections.map((s,i)=><button key={s.title} onClick={()=>jump(i)}>{s.title}</button>)}</nav></aside><section className="panel doc-paper"><div className="toolbar"><FileText size={17}/><b>TaskPlan.md</b><select aria-label="历史文档版本" value={rev} onChange={e=>setRev(Number(e.target.value))}>{docs.map(d=><option key={d.revision} value={d.revision}>R{d.revision} · {states[d.status]} · {date(d.at)}</option>)}</select></div><div className="toolbar"><select aria-label="定位任务" value="" onChange={e=>{if(e.target.value)jump(5,e.target.value)}}><option value="">定位到任务…</option>{plan.tasks.map((t,i)=><option key={t.task_id+i} value={t.task_id}>{t.task_id} · {t.title}</option>)}</select><button onClick={()=>setClosed(closed.length?[]:sections.map((_,i)=>i))}>{closed.length?'展开章节':'折叠章节'}</button></div>
    <article className="markdown"><h2>项目任务分解计划</h2>{!sections.length&&!error&&<p>正在读取文档…</p>}{sections.map((s,i)=><details id={'chapter-'+i} key={i} open={!closed.includes(i)}><summary onClick={e=>{e.preventDefault();setClosed(c=>c.includes(i)?c.filter(x=>x!==i):[...c,i])}}>{s.title}</summary><Markdown remarkPlugins={[remarkGfm]} components={{h3:({children})=><h3 id={i===5?'doc-task-'+String(children).split(' · ')[0]:undefined}>{children}</h3>}}>{s.body}</Markdown></details>)}</article></section></div></>
}
