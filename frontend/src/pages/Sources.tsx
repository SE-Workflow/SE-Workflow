import {useEffect,useState,type FormEvent} from 'react'
import {Cable,Check,Database,Download,FileText,Link2,Plus,RefreshCw,Server,Unplug} from 'lucide-react'
import {Badge,Empty,Heading,Modal,Notice,PanelHead} from '../components/UI'
import {api,apiPrefix,date,message,states,ver,type RemoteProject,type RemoteVersion,type Snapshot,type SourceConnection} from '../types'

interface Props {connections:SourceConnection[];snapshots:Snapshot[];refresh:()=>Promise<void>;pick:(s:Snapshot)=>void}
export default function Sources({connections,snapshots,refresh,pick}:Props){
  const [selected,setSelected]=useState(''),[projects,setProjects]=useState<RemoteProject[]>([]),[project,setProject]=useState(''),[versions,setVersions]=useState<RemoteVersion[]>([]),[version,setVersion]=useState('')
  const [adding,setAdding]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState(''),[note,setNote]=useState(''),[loaded,setLoaded]=useState(false),[versionState,setVersionState]=useState('idle'),[manual,setManual]=useState('')
  const [listRevision,setListRevision]=useState(0)
  const active=connections.find(c=>c.id===selected)||connections[0], cid=active?.id
  const remote=projects.find(p=>p.id===project)
  useEffect(()=>{setProjects([]);setProject('');setLoaded(false);setNote('');setError('')},[cid])
  useEffect(()=>{setVersions([]);setVersion('');setManual('');setVersionState('idle');setError('')
    if(!project||!cid)return
    let alive=true;setVersionState('loading')
    api<RemoteVersion[]>(apiPrefix+'/'+encodeURIComponent(project)+'/versions?connection_id='+encodeURIComponent(cid))
      .then(rows=>{if(alive){setVersions(rows);setVersionState('loaded');setVersion(rows.find(r=>r.eligible)?.version||'')}})
      .catch(e=>{if(alive){setVersionState('error');setError(message(e))}})
    return()=>{alive=false}
  },[cid,project,listRevision])
  async function run(fn:()=>Promise<void>){setBusy(true);setError('');setNote('');try{await fn()}catch(e){setError(message(e))}finally{setBusy(false)}}
  async function list(){if(!cid)return;await run(async()=>{try{const rows=await api<RemoteProject[]>(apiPrefix+'/projects?connection_id='+cid);setProjects(rows);setLoaded(true);setProject(rows.some(p=>p.id===project)?project:rows[0]?.id||'');setListRevision(n=>n+1);setNote('已从来源读取 '+rows.length+' 个项目。')}finally{await refresh()}})}
  async function test(){await run(async()=>{try{const r=await api<{project_count:number}>(apiPrefix+'/test','POST',{connection_id:cid});setNote('连接成功，来源返回 '+r.project_count+' 个项目。')}finally{await refresh()}})}
  async function sync(){await run(async()=>{const s=await api<Snapshot & {change:string}>(apiPrefix+'/sync','POST',{connection_id:cid,project_id:project,version:version==='manual'?manual:version||null});await refresh();setNote(({first:'已保存第一份需求快照。',unchanged:'文件未变化，已更新同步时间。',changed:'检测到需求变化，新快照已保存，可生成新计划。'} as Record<string,string>)[s.change])})}
  const noEligible=Boolean(active?.versions_path)&&versionState==='loaded'&&!versions.some(v=>v.eligible)
  const canSync=!!project&&versionState==='loaded'&&!noEligible&&(version!=='manual'||!!manual.trim())
  return <><Heading title="需求项目连接" sub="通过只读 API 获取来源项目、审批状态和需求规格。"><button className="primary" onClick={()=>setAdding(true)}><Plus size={17}/>添加连接</button></Heading>
    {error&&<Notice error>{error}</Notice>}{note&&<Notice>{note}</Notice>}
    <section className="panel"><PanelHead title="来源连接" icon={Cable}/>{!active?<Empty title="添加第一个来源连接" icon={Unplug}>填写 idea2req 只读服务的地址，验证后即可读取项目。</Empty>:<div className="connection-body"><div className="connection-line"><i className="icon-tile mint"><Server size={22}/></i><div className="grow"><label>当前来源<select aria-label="当前来源" value={active.id} disabled={busy} onChange={e=>setSelected(e.target.value)}>{connections.map(c=><option key={c.id} value={c.id}>{c.name} · {c.base_url}</option>)}</select></label></div><span className={'badge b-'+active.test_status}>{({connected:'已连接',failed:'连接失败',untested:'待验证'} as Record<string,string>)[active.test_status]}</span></div>
    <div className="source-actions"><small>最近验证 {date(active.tested_at)}</small><div className="actions"><button disabled={busy} onClick={test}><Link2 size={15}/>测试 API</button><button className="primary" disabled={busy} onClick={list}><RefreshCw size={15}/>读取项目列表</button></div></div></div>}</section>
    {active&&<section className="panel"><PanelHead title="同步需求规格" icon={Download}/>{!loaded?<Empty title="等待读取来源项目" icon={Database}>读取项目列表后，可选择项目和已审批的版本。</Empty>:!projects.length?<Empty title="来源未返回项目"/>:<div className="connection-body"><div className="form-grid"><label>来源项目<select value={project} disabled={busy} onChange={e=>setProject(e.target.value)}>{projects.map(p=><option key={p.id} value={p.id}>{p.name} · {p.id.slice(0,8)}{p.mode==='mock'?'（模拟）':''}</option>)}</select></label><label>需求规格版本<select value={version} disabled={busy||versionState!=='loaded'} onChange={e=>setVersion(e.target.value)}><option value="">最新已审批规格</option>{versions.filter(v=>v.version!=null).map(v=><option value={String(v.version)} disabled={!v.eligible} key={v.version}>{ver(v.version)} · {states[v.status]||v.status}{v.mode==='mock'?' · 模拟':''}</option>)}{!active.versions_path&&active.version_path&&<option value="manual">指定版本号…</option>}</select></label></div>
    {version==='manual'&&<label>版本号<input value={manual} onChange={e=>setManual(e.target.value)}/></label>}
    <div className="source-meta"><span>项目 ID <code>{project}</code></span>{remote?.stage&&<span>流程状态 <b>{remote.stage}</b></span>}</div>
    {versions.length>0&&<div className="table-wrap"><table><thead><tr><th>需求版本</th><th>来源状态</th><th>审批编号</th><th>运行类型</th></tr></thead><tbody>{versions.map((v,i)=><tr key={i}><td>{ver(v.version)}</td><td><Badge s={v.status}/></td><td>{v.approval_id||'—'}</td><td>{v.mode==='mock'?'模拟':v.mode==='model'?'真实模型':'来源规格'}</td></tr>)}</tbody></table></div>}
    {noEligible&&<Notice>此项目暂无可同步的正式规格。请在来源系统完成真实需求的审批和导出。</Notice>}
    <div className="panel-actions"><button className="primary" disabled={busy||!canSync} onClick={sync}><Download size={16}/>{busy?'正在处理…':'同步需求'}</button></div></div>}</section>}
    <section className="panel"><PanelHead title="已同步需求" icon={FileText}/>{!snapshots.length?<div className="empty-line"><FileText size={18}/> 尚无已审批的需求快照。</div>:snapshots.map(s=><div className="snapshot" key={s.id}><div className="row"><h3>{s.project_name}</h3><Badge s={s.status}/></div><p>{s.filename} · {ver(s.version)} · {s.requirement_count} 条需求</p><p>{s.summary}</p><small>来源 ID {s.source_project_id} · 同步于 {date(s.synced_at)}</small><code>SHA-256 {s.hash}</code><div className="actions"><a className="button" href={'/api/snapshots/'+s.id+'/file'} download>下载原规格</a><button className="primary" onClick={()=>pick(s)}><Check size={15}/>使用此规格</button></div></div>)}</section>
    {adding&&<ConnectionForm close={()=>setAdding(false)} saved={async id=>{await refresh();setSelected(id);setAdding(false)}}/>}</>
}

function ConnectionForm({close,saved}:{close:()=>void;saved:(id:string)=>Promise<void>}){
  const [error,setError]=useState(''),[busy,setBusy]=useState(false)
  async function submit(e:FormEvent<HTMLFormElement>){e.preventDefault();const form=e.currentTarget;const data=Object.fromEntries(new FormData(form));setBusy(true);setError('')
    try{const c=await api<SourceConnection>(apiPrefix+'/connect','POST',{...data,field_map:JSON.parse(String(data.field_map||'{}'))});form.reset();await saved(c.id)}catch(e){setError(message(e));setBusy(false)}}
  return <Modal title="添加需求项目连接" close={close}><form className="form-stack" onSubmit={submit}>
    <label>连接名称<input name="name" defaultValue="idea2req" required/></label><label>只读 API 地址<input type="url" name="base_url" placeholder="http://127.0.0.1:8766" required/></label>
    <label>API Token（可选）<input name="token" type="password" autoComplete="new-password" placeholder="仅保存至后端"/></label>
    <details><summary>接口路径与字段映射</summary><div className="form-stack inset">{Object.entries({projects_path:['项目列表','/api/integration/projects'],versions_path:['版本列表（可留空）','/api/integration/projects/{project_id}/requirements/versions'],latest_path:['最新已审批规格','/api/integration/projects/{project_id}/requirements/latest-approved'],version_path:['指定版本（可留空）','/api/integration/projects/{project_id}/requirements/{version}']}).map(([name,[label,path]])=><label key={name}>{label}<input name={name} defaultValue={path}/></label>)}<label>字段映射（JSON，可留空）<textarea name="field_map" placeholder='{"projects.root":"data.projects"}'/></label></div></details>
    {error&&<Notice error>{error}</Notice>}<div className="actions end"><button type="button" onClick={close}>取消</button><button className="primary" disabled={busy}>保存连接</button></div></form></Modal>
}
