import {useEffect,useRef} from 'react';
import {useLocation} from 'react-router-dom';
import {api,type LegacyHarnessRun} from '../api';
export const LEGACY_HARNESS_KINDS=new Set(['ai_ask','authority_assist','project_plan','placement_suggest','dataset_mapping','material_reading','material_segments','experience_start','experience_turn','experience_question','experience_proposal']);
const active=(status?:string)=>['queued','running','cancelling'].includes(status||'');
const readable=(value:unknown,maximum=4000)=>typeof value==='string'?value.slice(0,maximum).replace(/Harness/g,'智能助手'):'';
const list=(value:any)=>Array.isArray(value)?value:[];
export function legacyBusinessSummary(run:LegacyHarnessRun):string {
  const result=run.result;if(!result||typeof result!=='object')return typeof result==='string'?readable(result):'结果已准备好，请返回业务页面核对。';
  const parts:string[]=[];
  const add=(label:string,value:unknown)=>{const text=readable(value);if(text&&!/^\s*[\[{]\s*["\]}]/.test(text))parts.push(label?'### '+label+'\n\n'+text:text)};
  if(run.kind==='ai_ask')add('',result.answer);
  add('',result.summary);add('补充说明',result.note);if(typeof result.notes==='string')add('补充说明',result.notes);
  for(const warning of list(result.warnings).slice(0,5))add('需留意',warning);
  if(run.kind==='project_plan'){
    const tasks=list(result.tasks).slice(0,12);if(tasks.length)parts.push('### 建议工作安排\n\n'+tasks.map((task:any,index:number)=>`${index+1}. **${readable(task.title,200)||'待核对的工作项'}**${readable(task.instruction)?'\n   '+readable(task.instruction):''}`).join('\n\n'));
  }else if(run.kind==='placement_suggest'){
    const candidates=new Map(list(result.candidates).map((item:any)=>[item.id,readable(item.title,200)]));
    const suggestions=list(result.suggestions).slice(0,12);if(suggestions.length)parts.push('### 建议关联\n\n'+suggestions.map((item:any,index:number)=>`${index+1}. **${readable(item.target_title,200)||candidates.get(item.target_id)||'待核对的业务对象'}**${readable(item.reason)?'\n   '+readable(item.reason):''}`).join('\n\n'));
  }else if(run.kind==='dataset_mapping'){
    const items=list(result.items).slice(0,12);if(items.length)parts.push('### 字段对应建议\n\n'+items.map((item:any,index:number)=>`${index+1}. **${readable(item.source_header,200)||readable(item.source_column,200)||`第${index+1}项字段`}**${readable(item.standard_title,200)?' → '+readable(item.standard_title,200):''}${readable(item.reason)?'\n   '+readable(item.reason):''}`).join('\n\n'));
  }else if(run.kind==='material_reading'||run.kind==='material_segments'){
    const segments=list(result.segments||result.sections).slice(0,12);if(segments.length)parts.push('### 材料整理要点\n\n'+segments.map((item:any,index:number)=>`${index+1}. **${readable(item.heading,200)||readable(item.title,200)||`第${index+1}部分`}**${readable(item.content||item.text,700)?'\n   '+readable(item.content||item.text,700):''}`).join('\n\n'));
    if(typeof result.characters==='number')parts.push(`本次原文范围：${result.characters.toLocaleString()}字。`);
  }else if(run.kind==='authority_assist'){
    const spec=result.spec||result.authority_spec||{};
    add('规范主题',spec.title);add('适用范围',spec.scope);add('办理依据',spec.basis);
    const nodes=list(spec.nodes).slice(0,15);if(nodes.length)parts.push('### 办理要素\n\n'+nodes.map((item:any,index:number)=>`${index+1}. **${readable(item.title||item.label||item.name,200)||'待核对的办理环节'}**${readable(item.description||item.instruction,600)?'\n   '+readable(item.description||item.instruction,600):''}`).join('\n\n'));
  }else if(run.kind.startsWith('experience_')){
    add('经验主题',result.entity?.title);add('内容摘要',result.entity?.summary);
    const turns=list(result.entity?.payload?.turns);const question=[...turns].reverse().find((turn:any)=>turn.role==='assistant');
    add('接下来可以补充',result.question||result.next_question||question?.content);
  }
  const citations=list(result.citations||result.sources).slice(0,8);if(citations.length){const titles=citations.map((item:any)=>readable(item.title||item.source_title||item.entity_title,200)).filter(Boolean);if(titles.length)parts.push('### 本轮参考\n\n'+titles.map((title:string)=>'- '+title).join('\n'))}
  if(!parts.length)parts.push('本轮处理已完成，具体内容已准备好。请返回对应业务页面，继续查看与核对。');
  return parts.join('\n\n').slice(0,26000);
}

/** Read-only opt-in restoration for existing business proposal views. */
export function useHarnessResultRestore(operation:string,onResult:(result:any,run:LegacyHarnessRun)=>void,entityId=''){
  const location=useLocation(),callback=useRef(onResult),consumed=useRef(new Set<string>());callback.current=onResult;
  useEffect(()=>{
    const ident=new URLSearchParams(location.search).get('harness_run');if(!ident||!LEGACY_HARNESS_KINDS.has(operation)||consumed.current.has(ident))return;
    const controller=new AbortController();let disposed=false,timer:ReturnType<typeof setTimeout>|undefined;
    const clear=()=>{disposed=true;controller.abort();clearTimeout(timer);consumed.current.clear()};window.addEventListener('ontology:scope-cleared',clear);
    async function restore(){try{const run=await api<LegacyHarnessRun>('/harness/runs/'+encodeURIComponent(ident!),{signal:controller.signal});if(disposed||run.kind!==operation||(run.entity_id||'')!==entityId)return;if(run.status==='completed'&&Object.prototype.hasOwnProperty.call(run,'result')){consumed.current.add(ident!);callback.current(run.result,run)}else if(active(run.status))timer=setTimeout(restore,1500)}catch{/* A stale or withdrawn task never populates an adoption form. */}}
    void restore();return()=>{disposed=true;controller.abort();clearTimeout(timer);window.removeEventListener('ontology:scope-cleared',clear)};
  },[location.search,operation,entityId]);
}

