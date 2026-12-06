import {useState,type FormEvent} from 'react'
import {FilePenLine,GitBranch} from 'lucide-react'
import {Badge,Modal,Notice} from './UI'
import {api,contentOf,message,states,type Plan,type Task} from '../types'

export function TaskDetail({plan,t,close,edit,select}:{plan:Plan;t:Task;close:()=>void;edit:()=>void;select:(t:Task)=>void}){
  const group=plan.modules.find(m=>m.module_id===t.module_id),pack=plan.work_packages.find(w=>w.work_package_id===t.work_package_id)
  const lists:[string,string[]][]=[['具体实施步骤',t.steps],['前置输入',t.inputs],['预期输出',t.outputs],['交付物',t.deliverables],['完成标准',t.completion_criteria],['验收条件',t.acceptance_criteria],['潜在风险',t.risks]]
  const links=(ids:string[])=>ids.length?ids.map(id=>{const other=plan.tasks.find(x=>x.task_id===id);return other?<button key={id} className="link" onClick={()=>select(other)}>{id} · {other.title}</button>:<span key={id}>{id}（无效）</span>}):'无'
  return <Modal title={'任务详情 · '+t.task_id} close={close} wide><div className="row"><Badge s={t.priority}/><Badge s={t.status}/></div><h2 className="detail-title">{t.title}</h2><p>{t.description}</p><dl className="facts"><dt>任务目标</dt><dd>{t.objective}</dd><dt>交付模块</dt><dd>{group?.title} · {t.module_id}</dd><dt>工作包</dt><dd>{pack?.title} · {t.work_package_id}</dd><dt>执行角色 / 工作量</dt><dd>{t.owner_role} · {t.estimated_effort} 人时</dd><dt>关联需求</dt><dd>{t.requirement_ids.map(id=>id+' '+(plan.source.requirements.find(r=>r.id===id)?.title||'')).join('、')}</dd><dt>关联验收编号</dt><dd>{t.acceptance_ids.join('、')||'无'}</dd><dt>前置任务</dt><dd className="dep-links">{links(t.dependencies)}</dd><dt>后续任务</dt><dd className="dep-links">{links(plan.dependencies.successors[t.task_id]||[])}</dd></dl>
    {lists.map(([label,items])=><section className="detail-section" key={label}><h3>{label}</h3>{items.length?<ol>{items.map((x,i)=><li key={i}>{x}</li>)}</ol>:<p>无</p>}</section>)}<div className="actions end"><button onClick={edit}><FilePenLine size={15}/>编辑任务</button></div></Modal>
}
const listFields:Partial<Record<keyof Task,string>>={requirement_ids:'关联需求编号',acceptance_ids:'关联验收编号',dependencies:'前置任务编号',steps:'实施步骤',inputs:'前置输入',outputs:'预期输出',deliverables:'交付物',completion_criteria:'完成标准',acceptance_criteria:'验收条件',risks:'潜在风险'}
export function EditPlan({plan,task,close,saved}:{plan:Plan;task?:Task;close:()=>void;saved:(p:Plan)=>Promise<void>}){
  const [json,setJson]=useState(()=>JSON.stringify(contentOf(plan),null,2)),[reason,setReason]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false)
  async function submit(e:FormEvent<HTMLFormElement>){e.preventDefault();setError('');setBusy(true)
    try{let content=contentOf(plan)
      if(task){const data=new FormData(e.currentTarget);const updated={...task}
        for(const [field,value] of data){if(field==='reason')continue;Object.assign(updated,{[field]:field in listFields?String(value).split('\n').map(s=>s.trim()).filter(Boolean):field==='estimated_effort'?Number(value):String(value)})}
        content={...content,tasks:content.tasks.map(t=>t.task_id===task.task_id?updated:t)}
      }else content=JSON.parse(json)
      const result=await api<Plan>('/api/task-plans/'+plan.plan_id,'PUT',{revision:plan.revision,reason,content});await saved(result);close()
    }catch(e){setError(message(e));setBusy(false)}}
  return <Modal wide title={task?'编辑 '+task.task_id:'编辑任务计划'} close={close}><form className="form-stack" onSubmit={submit}><Notice>保存将以 V{plan.plan_version} 为基础创建新的草稿版本。</Notice>
    {task?<><div className="form-grid">{Object.entries({title:'任务名称',objective:'任务目标',module_id:'交付模块编号',work_package_id:'工作包编号',owner_role:'执行角色'}).map(([field,label])=><label key={field}>{label}<input name={field} defaultValue={String(task[field as keyof Task])} required/></label>)}<label>预计人时<input name="estimated_effort" type="number" min="0" step="any" defaultValue={task.estimated_effort}/></label><label>优先级<select name="priority" defaultValue={task.priority}>{['P0','P1','P2','P3'].map(s=><option key={s}>{s}</option>)}</select></label><label>任务状态<select name="status" defaultValue={task.status}>{['todo','in_progress','done','blocked'].map(s=><option key={s} value={s}>{states[s]}</option>)}</select></label></div><label>任务描述<textarea name="description" defaultValue={task.description}/></label><div className="form-grid">{Object.entries(listFields).map(([field,label])=><label key={field}>{label}（每行一项）<textarea name={field} defaultValue={(task[field as keyof Task] as string[]).join('\n')}/></label>)}</div></>:<label>计划内容（JSON）<textarea className="code-editor" spellCheck={false} value={json} onChange={e=>setJson(e.target.value)}/></label>}
    <label>修改原因<input required name="reason" value={reason} onChange={e=>setReason(e.target.value)}/></label>{error&&<Notice error>{error}</Notice>}<div className="actions end"><button type="button" onClick={close}>取消</button><button className="primary" disabled={busy}>保存为新版本</button></div></form></Modal>
}
export function Review({plan,close,saved}:{plan:Plan;close:()=>void;saved:(p:Plan)=>Promise<void>}){
  const publishing=plan.status==='reviewed',[decision,setDecision]=useState(plan.validation_result.passed?'approve':'return'),[busy,setBusy]=useState(false),[error,setError]=useState('')
  async function submit(e:FormEvent<HTMLFormElement>){e.preventDefault();setBusy(true);setError('');const values=Object.fromEntries(new FormData(e.currentTarget))
    try{const p=await api<Plan>('/api/task-plans/'+plan.plan_id+(publishing?'/publish':'/review'),'POST',{...values,revision:plan.revision,...(publishing?{}:{decision})});await saved(p);close()}catch(e){setError(message(e));setBusy(false)}}
  return <Modal title={(publishing?'发布':'审核')+'计划 V'+plan.plan_version} close={close}><form className="form-stack" onSubmit={submit}>{!publishing&&<label>审核结论<select value={decision} onChange={e=>setDecision(e.target.value)}><option value="approve" disabled={!plan.validation_result.passed}>审核通过</option><option value="return">退回修改</option></select></label>}<label>操作人<input name="actor" required/></label><label>{publishing?'发布说明':'审核意见'}<textarea name="note" required/></label>{error&&<Notice error>{error}</Notice>}<div className="actions end"><button type="button" onClick={close}>取消</button><button className="primary" disabled={busy}>{publishing?'确认发布':'提交审核结果'}</button></div></form></Modal>
}
