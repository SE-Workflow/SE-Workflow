import {Activity, Boxes, CheckCheck, CircleDashed, ClipboardList, FileCheck2, FileStack, FolderTree, GitBranch, Layers3, ListChecks, Network, PlugZap, RefreshCw, ShieldCheck, Sparkles, Workflow} from 'lucide-react'
import {Badge,Heading,PanelHead} from '../components/UI'
import {date,ver,type Catalog,type Page,type Plan,type Snapshot} from '../types'

function Diagram(){return <div className="diagram" aria-label="来源需求、交付模块、工作包与任务的层级示意">
  <div className="diagram-line trunk"/><div className="diagram-line twig t1"/><div className="diagram-line twig t2"/>
  <div className="diagram-node root-node"><FileStack/>来源需求</div><div className="diagram-node module-node"><Boxes/>交付模块</div>
  <div className="diagram-node package-node"><Layers3/>工作包</div><div className="diagram-node task-node"><ListChecks/>可执行任务</div>
</div>}
interface Props {plan:Plan|null;snap?:Snapshot;history:Catalog[];connected:boolean;go:(p:Page)=>void;generate:()=>void;busy:boolean;choose:(p:Catalog)=>void;edit:()=>void;review:()=>void;latest?:Snapshot;useLatest:()=>void}
export default function Overview({plan:p,snap,history,connected,go,generate,busy,choose,edit,review,latest,useLatest}:Props){
  const quality=p?.validation_result
  const metrics=[{label:'交付模块',val:p?.modules.length,icon:Boxes,tint:'mint',unit:'个'},
    {label:'工作包',val:p?.work_packages.length,icon:Layers3,tint:'violet',unit:'个'},
    {label:'可执行任务',val:p?.tasks.length,icon:ListChecks,tint:'blue',unit:'项'},
    {label:'需求覆盖率',val:quality?.requirement_coverage,icon:ShieldCheck,tint:'amber',unit:'%'}]
  const shortcuts=[{page:'wbs' as Page,icon:FolderTree,title:'WBS 任务树',sub:'按模块和工作包查看任务'},
    {page:'graph' as Page,icon:GitBranch,title:'任务依赖',sub:'查看执行顺序与关键路径'},
    {page:'trace' as Page,icon:Network,title:'需求追溯矩阵',sub:'核对需求与验收条件'},
    {page:'docs' as Page,icon:ClipboardList,title:'任务文档',sub:'预览并下载详细分解计划'}]
  return <>
    <Heading title="任务分解总览" sub="从已审批的需求规格，到可执行的项目计划。"/>
    {p&&latest&&latest.id!==p.snapshot_id&&<div className="notice"><RefreshCw size={17}/><span>最近同步的规格与 V{p.plan_version} 的来源不同。</span><button className="link" onClick={useLatest}>选择最近同步的规格</button></div>}
    <section className="hero"><div className="hero-copy"><div className="hero-label"><Workflow size={16}/> 计划工作区</div>
      <h2>{p?p.source.project_name:snap?snap.project_name:'从一份需求规格开始'}</h2><p>{p?p.summary:snap?'需求已同步，可生成三级 WBS、任务依赖和详细文档。':'连接来源项目，同步已审批的规格，生成第一份任务计划。'}</p>
      <div className="actions"><button className="hero-btn" disabled={busy} onClick={snap?generate:()=>go('sources')}>{snap?<Sparkles size={16}/>:<PlugZap size={16}/>}
        {busy?'正在生成…':snap?(p?'重新生成计划':'生成任务计划'):(connected?'选择需求规格':'连接需求项目')}</button>
        {p&&<button className="hero-secondary" onClick={()=>go('wbs')}>查看 WBS</button>}</div></div><Diagram/></section>
    <div className="metric-grid">{metrics.map(({label,val,icon:Icon,tint,unit})=><div className="metric" key={label}><div className="metric-top"><span>{label}</span><i className={'icon-tile '+tint}><Icon size={18}/></i></div><div className="metric-value">{val??'—'}{val!==undefined&&<small>{unit}</small>}</div></div>)}</div>
    <div className="overview-columns"><section className="panel"><PanelHead title={p?'当前任务计划':'计划准备进度'} icon={Activity}>{p?<Badge s={p.status}/>:<span className="muted small">{Number(connected)+Number(!!snap)} / 3</span>}</PanelHead>
      {p?<><dl className="facts"><dt>来源项目</dt><dd>{p.connection_name} · {p.source.project_name}</dd><dt>原始需求</dt><dd>{p.source.filename} · {ver(p.source_requirement_version)}</dd><dt>当前版本</dt><dd>V{p.plan_version} · {date(p.updated_at)}</dd><dt>任务完整度</dt><dd>{quality?.task_completeness}%</dd><dt>质量校验</dt><dd>{quality?.passed?'通过':quality?.issues.length+' 项待修正'}</dd></dl><div className="panel-actions"><button onClick={edit}>编辑为新版本</button>{['draft','reviewed'].includes(p.status)&&<button onClick={review}>{p.status==='reviewed'?'发布计划':'审核计划'}</button>}</div>
      {quality&&!quality.passed&&<details className="issue-list"><summary>查看校验项（{quality.issues.length}）</summary><ul>{quality.issues.map((s,i)=><li key={i}>{s}</li>)}</ul></details>}</>:
        <div className="steps-list">{[{title:'连接需求项目',text:'验证来源 API，读取项目列表',done:connected,fn:()=>go('sources')},
          {title:'同步已审批规格',text:snap?snap.filename:'选择项目和需求版本',done:!!snap,fn:()=>go('sources')},
          {title:'生成任务计划',text:'分解工作包并检查覆盖情况',done:false,fn:snap?generate:()=>go('sources')}].map((s,i)=><button key={s.title} className="step-row" onClick={s.fn} disabled={busy}><i className={s.done?'step done':'step'}>{s.done?<CheckCheck size={16}/>:i+1}</i><span><b>{s.title}</b><small>{s.text}</small></span><span className="step-state">{s.done?'已完成':i===0||i===1&&connected||i===2&&snap?'待操作':'待完成'}</span></button>)}</div>}</section>
      <section className="panel"><PanelHead title="计划视图" icon={FolderTree}/><div className="shortcut-grid">{shortcuts.map(({page,icon:Icon,title,sub})=><button className="shortcut" key={page} onClick={()=>go(page)}><Icon size={20}/><b>{title}</b><small>{sub}</small></button>)}</div></section></div>
    <section className="panel"><PanelHead title="版本记录" icon={FileCheck2}/>{history.length?<div className="table-wrap"><table><thead><tr><th>计划版本</th><th>绑定需求</th><th>修改原因</th><th>生成时间</th><th>状态</th></tr></thead><tbody>{history.map(row=><tr key={row.plan_id}><td><button className="link" onClick={()=>choose(row)}>TaskPlan V{row.plan_version}</button></td><td>{ver(row.source_requirement_version)}</td><td>{row.reason}</td><td>{date(row.created_at)}</td><td><Badge s={row.status}/></td></tr>)}</tbody></table></div>:<div className="empty-line"><CircleDashed size={18}/> 生成首份计划后，可在这里回看每个版本及对应的需求文件。</div>}</section>
  </>
}
