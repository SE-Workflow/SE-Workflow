export type Page = 'overview' | 'sources' | 'wbs' | 'graph' | 'trace' | 'docs'
export interface SourceConnection {id:string; name:string; base_url:string; has_token:boolean; test_status:string; tested_at:string|null; versions_path:string; version_path:string}
export interface RemoteProject {id:string; name:string; mode?:string; stage?:string; version_count?:number}
export interface RemoteVersion {version:string|null; status:string; eligible:boolean; mode?:string; approval_id?:string}
export interface Snapshot {id:string; project_id:string; connection_id:string; source_project_id:string; project_name:string; filename:string; version:string|null; status:string; approval_id:string|null; summary:string; hash:string; requirement_count:number; synced_at:string}
export interface Acceptance {id:string; text:string}
export interface Requirement {id:string; title:string; kind:string; description:string; acceptance:Acceptance[]}
export interface Source {project_id:string; project_name:string; filename:string; version:string|null; approval_id:string|null; summary:string; requirements:Requirement[]}
export interface Module {module_id:string; title:string; objective:string; responsibilities:string[]; deliverables:string[]}
export interface WorkPackage {work_package_id:string; module_id:string; title:string; objective:string; scope:string[]; deliverables:string[]}
export interface Task {task_id:string; module_id:string; work_package_id:string; title:string; description:string; objective:string;
  requirement_ids:string[]; acceptance_ids:string[]; steps:string[]; inputs:string[]; outputs:string[]; deliverables:string[];
  dependencies:string[]; owner_role:string; priority:string; estimated_effort:number; completion_criteria:string[]; acceptance_criteria:string[]; risks:string[]; status:string}
export interface Content {summary:string; modules:Module[]; work_packages:WorkPackage[]; tasks:Task[]; risks:string[]; assumptions:string[]}
export interface Catalog {plan_id:string; project_id:string; snapshot_id:string; project_name:string; plan_version:number; revision:number; status:string; source_requirement_version:string|null; source_requirement_hash:string; created_at:string; updated_at:string; reason:string; task_count:number}
export interface Trace {requirement_id:string; title:string; kind:string; tasks:{task_id:string; title:string; module_id:string; work_package_id:string; acceptance_ids:string[]; acceptance_criteria:string[]}[]; acceptance:(Acceptance & {covered:boolean})[]}
export interface Graph {predecessors:Record<string,string[]>; successors:Record<string,string[]>; order:string[]; critical_path:string[]; critical_hours:number; levels:Record<string,number>; edges:{source:string;target:string}[]; issues:string[]; blocked:string[]}
export interface Plan extends Content, Catalog {source:Source; connection_name:string; source_project_id:string; dependencies:Graph; traceability_matrix:Trace[];
  validation_result:{passed:boolean; issues:string[]; requirement_coverage:number; task_completeness:number; uncovered_requirements:string[]; uncovered_acceptance:string[]};
  events:{at:string;actor:string;status:string;note:string}[]}
export const states:Record<string,string>={todo:'待开始',in_progress:'进行中',done:'已完成',blocked:'受阻',draft:'草稿',changes_requested:'已退回',reviewed:'已审核',published:'已发布',approved:'已审批',frozen:'已冻结',pending_validation:'待校验',rejected:'已退回',invalid:'无效'}
export const date=(s:string|null|undefined)=>s?new Intl.DateTimeFormat('zh-CN',{dateStyle:'short',timeStyle:'short',hour12:false}).format(new Date(s)):'—'
export const ver=(s:string|null|undefined)=>s?'V'+s:'未提供正式版本号'
export const apiPrefix='/api/integrations/requirements'
export async function api<T>(path:string,method='GET',body?:unknown):Promise<T>{
  let res:Response
  try {res=await fetch(path,{method,headers:body?{'Content-Type':'application/json'}:undefined,body:body?JSON.stringify(body):undefined,cache:'no-store'})}
  catch {throw Error('无法连接任务服务，请检查后端是否已启动。')}
  if(!res.ok){const data=await res.json().catch(()=>null);throw Error(typeof data?.detail==='string'?data.detail:'请求失败（HTTP '+res.status+'）。')}
  return res.headers.get('content-type')?.includes('application/json')?res.json():res.text() as Promise<T>
}
export const message=(e:unknown)=>e instanceof Error?e.message:String(e)
export const contentOf=(p:Plan):Content=>({summary:p.summary,modules:p.modules,work_packages:p.work_packages,tasks:p.tasks,risks:p.risks,assumptions:p.assumptions})
