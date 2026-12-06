import {useEffect,useId,useRef,type ReactNode} from 'react'
import {AlertCircle, Boxes, Search, X, type LucideIcon} from 'lucide-react'
import {states} from '../types'

export function Badge({s}:{s:string}){return <span className={'badge b-'+s}>{states[s]||s}</span>}
export function Heading({title,sub,children}:{title:string;sub?:string;children?:ReactNode}){return <div className="page-heading"><div><h1>{title}</h1>{sub&&<p>{sub}</p>}</div><div className="actions">{children}</div></div>}
export function PanelHead({title,icon:Icon,children}:{title:string;icon?:LucideIcon;children?:ReactNode}){return <div className="panel-head"><h2>{Icon&&<Icon size={18}/>} {title}</h2>{children}</div>}
export function Empty({title,children,action,icon:Icon=Boxes}:{title:string;children?:ReactNode;action?:ReactNode;icon?:LucideIcon}){return <div className="empty"><span className="empty-icon"><Icon size={24}/></span><h3>{title}</h3>{children&&<p>{children}</p>}{action}</div>}
export function Notice({children,error=false}:{children:ReactNode;error?:boolean}){return <div role={error?'alert':'status'} className={'notice '+(error?'error':'')}><AlertCircle size={17}/><div>{children}</div></div>}
export function SearchBox({value,onChange,placeholder='搜索编号或名称'}:{value:string;onChange:(v:string)=>void;placeholder?:string}){return <label className="search"><Search size={16}/><input aria-label={placeholder} placeholder={placeholder} value={value} onChange={e=>onChange(e.target.value)}/></label>}
export function Modal({title,children,close,wide=false}:{title:string;children:ReactNode;close:()=>void;wide?:boolean}){
  const ref=useRef<HTMLDialogElement>(null), id=useId()
  useEffect(()=>{const d=ref.current!;d.showModal();return()=>d.close()},[])
  return <dialog ref={ref} aria-labelledby={id} className={wide?'modal wide':'modal'} onCancel={e=>{e.preventDefault();close()}}><div className="modal-head"><h2 id={id}>{title}</h2><button className="icon-btn" aria-label="关闭" onClick={close}><X size={19}/></button></div><div className="modal-body">{children}</div></dialog>
}
