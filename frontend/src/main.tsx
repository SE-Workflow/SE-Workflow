import {lazy,Suspense,StrictMode,useCallback,useEffect,useRef,useState} from 'react'
import {createRoot} from 'react-dom/client'
import {Activity,Blocks,BookOpen,Box,Boxes,Cable,ChevronDown,ChevronRight,FileText,Folder,FolderTree,GitFork,Layers3,LayoutDashboard,Menu,Network,PanelLeftClose,PlugZap,ShieldCheck,Workflow,X,type LucideIcon} from 'lucide-react'
import {Badge,Empty,Heading,Notice} from './components/UI'
import {EditPlan,Review,TaskDetail} from './components/PlanActions'
import Overview from './pages/Overview'
import Sources from './pages/Sources'
const DependencyView=lazy(()=>import('./pages/PlanViews').then(m=>({default:m.DependencyView})))
const Documents=lazy(()=>import('./pages/PlanViews').then(m=>({default:m.Documents})))
const Traceability=lazy(()=>import('./pages/PlanViews').then(m=>({default:m.Traceability})))
const Wbs=lazy(()=>import('./pages/PlanViews').then(m=>({default:m.Wbs})))
import {api,apiPrefix,message,ver,type Catalog,type Page,type Plan,type Snapshot,type SourceConnection,type Task} from './types'
import './style.css'

const nav:{id:Page;label:string;icon:LucideIcon}[]=[{id:'overview',label:'任务分解总览',icon:LayoutDashboard},{id:'sources',label:'需求项目连接',icon:Cable},{id:'wbs',label:'WBS 任务树',icon:FolderTree},{id:'graph',label:'任务依赖',icon:GitFork},{id:'trace',label:'需求追溯矩阵',icon:Network},{id:'docs',label:'任务文档',icon:BookOpen}]
const hashPage=():Page=>nav.find(n=>n.id===window.location.hash.slice(1))?.id||'overview'
const remembered=(key:string)=>{try{return localStorage.getItem('xutu.'+key)||''}catch{return ''}}
function App(){
  const [page,setPage]=useState<Page>(hashPage),[mobile,setMobile]=useState(false)
  const [catalog,setCatalog]=useState<Catalog[]>([]),[snaps,setSnaps]=useState<Snapshot[]>([]),[connections,setConnections]=useState<SourceConnection[]>([])
  const [projectId,setProjectId]=useState(()=>remembered('project')),[planId,setPlanId]=useState(()=>remembered('plan')),[snapId,setSnapId]=useState(()=>remembered('source'))
  const [plan,setPlan]=useState<Plan|null>(null),[loaded,setLoaded]=useState(false),[health,setHealth]=useState<'loading'|'online'|'offline'>('loading'),[model,setModel]=useState(false)
  const [error,setError]=useState(''),[busy,setBusy]=useState(false),[target,setTarget]=useState<Task|null>(null),[editor,setEditor]=useState(false),[editTask,setEditTask]=useState<Task>(),[review,setReview]=useState(false)
  const genLock=useRef(false), generationKey=useRef<{snapshot:string;id:string}|null>(null)
  const refresh=useCallback(async()=>{const [versions,sources,configs]=await Promise.all([api<Catalog[]>('/api/task-plans'),api<Snapshot[]>('/api/snapshots'),api<SourceConnection[]>(apiPrefix+'/connections')]);setCatalog(versions);setSnaps(sources);setConnections(configs);setLoaded(true)},[])
  const load=useCallback(async()=>{setError('');try{const h=await api<{model_configured:boolean}>('/api/health');setHealth('online');setModel(h.model_configured);await refresh()}catch(e){setHealth('offline');setLoaded(true);setError(message(e))}},[refresh])
  useEffect(()=>{void load();const onHash=()=>{setPage(hashPage());setMobile(false);setTarget(null)};window.addEventListener('hashchange',onHash);return()=>window.removeEventListener('hashchange',onHash)},[load])
  const projects=[...new Map(snaps.map(s=>[s.project_id,s.project_name])).entries()],key=projects.some(([id])=>id===projectId)?projectId:projects[0]?.[0]
  const history=catalog.filter(c=>c.project_id===key),projectSnaps=snaps.filter(s=>s.project_id===key),snap=projectSnaps.find(s=>s.id===snapId)||projectSnaps[0]
  const row=history.find(r=>r.plan_id===planId)||history[0],activePlan=plan?.plan_id===row?.plan_id?plan:null
  useEffect(()=>{let active=true;if(!row){setPlan(null);return}
    api<Plan>('/api/task-plans/'+row.plan_id).then(p=>{if(active)setPlan(p)}).catch(e=>{if(active)setError(message(e))});return()=>{active=false}
  },[row?.plan_id,row?.revision])
  useEffect(()=>{try{for(const [k,v] of [['project',key],['plan',row?.plan_id],['source',snap?.id]])if(v)localStorage.setItem('xutu.'+k,v)}catch{}},[key,row?.plan_id,snap?.id])
  function go(next:Page){window.location.hash=next;setPage(next);setMobile(false);window.scrollTo({top:0});setTarget(null)}
  function choose(c:Catalog){setProjectId(c.project_id);setPlanId(c.plan_id);setSnapId(c.snapshot_id);setTarget(null)}
  function selectSnap(s:Snapshot){setSnapId(s.id);setProjectId(s.project_id);go('overview')}
  async function saved(p:Plan){await refresh();setPlan(p);choose(p)}
  async function generate(){
    if(!snap||genLock.current)return
    genLock.current=true;setBusy(true);setError('')
    if(!generationKey.current||generationKey.current.snapshot!==snap.id)generationKey.current={snapshot:snap.id,id:crypto.randomUUID()}
    try{const p=await api<Plan>('/api/task-plans/generate','POST',{snapshot_id:snap.id,request_id:generationKey.current.id,reason:history.length?'按所选需求重新生成':'首次生成任务计划'});await saved(p);generationKey.current=null;go('overview')}catch(e){setError(message(e))}finally{setBusy(false);genLock.current=false}
  }
  const inspect=useCallback((t:Task)=>setTarget(t),[])
  const item=nav.find(n=>n.id===page)!
  const navigation=(items:typeof nav)=>items.map(({id,label,icon:Icon})=><a key={id} href={'#'+id} onClick={()=>go(id)} className={page===id?'nav-link active':'nav-link'} aria-current={page===id?'page':undefined}><Icon size={19}/>{label}</a>)
  return <div className="app">{mobile&&<button className="scrim" aria-label="关闭导航" onClick={()=>setMobile(false)}/>}<aside className={'sidebar '+(mobile?'open':'')}><a className="brand" href="#overview" onClick={()=>go('overview')}><span className="brand-mark"><Layers3 size={26} strokeWidth={2.25}/></span><span><strong>序图</strong><small>任务分解中心</small></span></a>
    <nav aria-label="主导航"><div className="nav-group">工作空间</div>{navigation(nav.slice(0,2))}<div className="nav-group lower">计划视图</div>{navigation(nav.slice(2))}</nav>
    <div className="sidebar-foot"><span className={'service-dot '+health}/><div><b>{health==='online'?'任务服务在线':health==='offline'?'任务服务离线':'正在连接服务'}</b><small>独立工作空间</small></div></div></aside>
    <main><header className="topbar"><button className="icon-btn hamburger" aria-label="打开导航" onClick={()=>setMobile(true)}><Menu size={21}/></button><div className="breadcrumb"><Blocks size={17}/><span>工作空间</span><ChevronRight size={13}/><b>{item.label}</b></div>
      <div className="context">{projects.length>0?<label className="compact-select"><Folder size={15}/><select aria-label="选择项目" value={key||''} disabled={busy} onChange={e=>{setProjectId(e.target.value);setPlanId('');setSnapId('')}}>{projects.map(([id,name])=><option value={id} key={id}>{name}</option>)}</select></label>:<span className="context-none"><Folder size={15}/>未选择项目</span>}
      {history.length>0&&<label className="compact-select"><select aria-label="计划版本" value={row?.plan_id} disabled={busy} onChange={e=>choose(history.find(r=>r.plan_id===e.target.value)!)}>{history.map(r=><option key={r.plan_id} value={r.plan_id}>计划 V{r.plan_version}</option>)}</select></label>}</div></header>
    <div className="page">{error&&<Notice error>{error} <button className="link" onClick={health==='offline'?load:()=>setError('')}>{health==='offline'?'重新连接':'关闭'}</button></Notice>}{busy&&<Notice>模型正在分解已同步的需求。完成后会保存为独立版本。</Notice>}
    {!loaded?<div className="loading">正在读取工作空间…</div>:page==='sources'?<Sources connections={connections} snapshots={snaps} refresh={refresh} pick={selectSnap}/>:page==='overview'?<>
      {snap&&<div className="source-selector"><label>生成依据<select aria-label="生成依据" value={snap.id} disabled={busy} onChange={e=>setSnapId(e.target.value)}>{projectSnaps.map(s=><option value={s.id} key={s.id}>{s.filename} · {ver(s.version)} · {s.hash.slice(0,8)}</option>)}</select></label>{!model&&<small>模型尚未配置</small>}</div>}
      <Overview plan={activePlan} snap={snap} history={history} connected={connections.some(c=>c.test_status==='connected')} go={go} generate={generate} busy={busy} choose={choose} edit={()=>{setEditTask(undefined);setEditor(true)}} review={()=>setReview(true)} latest={projectSnaps[0]} useLatest={()=>selectSnap(projectSnaps[0])}/></>:
      !activePlan?<><Heading title={item.label}/><div className="panel"><Empty title={row?'正在读取计划…':'还没有任务计划'} icon={item.icon} action={!row&&<button className="primary" onClick={()=>go(snap?'overview':'sources')}>{snap?'前往任务分解总览':'连接需求项目'}</button>}>{!row&&'同步已审批的需求规格并生成计划后，即可查看此视图。'}</Empty></div></>:<Suspense fallback={<div className="loading">正在读取视图…</div>}><div key={activePlan.plan_id}>{page==='wbs'?<Wbs plan={activePlan} inspect={inspect}/>:page==='graph'?<DependencyView plan={activePlan} inspect={inspect}/>:page==='trace'?<Traceability plan={activePlan} inspect={inspect}/>:<Documents key={activePlan.revision} plan={activePlan}/>}</div></Suspense>}</div>
    </main>{target&&activePlan&&<TaskDetail plan={activePlan} t={target} close={()=>setTarget(null)} select={inspect} edit={()=>{setEditTask(target);setTarget(null);setEditor(true)}}/>}
    {editor&&activePlan&&<EditPlan task={editTask} plan={activePlan} close={()=>setEditor(false)} saved={saved}/>}
    {review&&activePlan&&<Review plan={activePlan} close={()=>setReview(false)} saved={saved}/>}</div>
}
createRoot(document.getElementById('root')!).render(<StrictMode><App/></StrictMode>)
