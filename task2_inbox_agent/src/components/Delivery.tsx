"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import type { overview } from "@/services/autonomy";
import { display } from "./Knowledge";

type Snapshot=ReturnType<typeof overview>;
export function Controls({summary,target}:{summary?:Snapshot;target?:{id:string;draft:string;live:boolean;simulated:boolean;to:string}}){
  const router=useRouter();
  const [actor,identify]=useState("");
  const [key,secret]=useState("");
  const [busy,working]=useState(false);
  const [message,report]=useState("");
  function action(label:string,path:string,fields:Record<string,unknown>={},simulation=false){
    return <button className="secondary" disabled={busy || !actor.trim() || (!simulation && !key)}
      onClick={async()=>{
        if(!window.confirm(label+" "+(target?.to ?? path)+"?"))return;
        working(true);
        try{
          const res=await fetch("/api/v1/"+path,{method:"POST",headers:{"Content-Type":"application/json","x-operator-key":simulation?"":key},
            body:JSON.stringify({...fields,actor,confirm:true})});
          report((await res.json()).message);
          router.refresh();
        }catch{report("Check the delivery log before retrying.");}
        finally{working(false);secret("");}
      }}>{label}</button>;
  }
  return <details className="triage"><summary>{target?"Delivery confirmation":"Genuine unchanged deliveries by category"}</summary>
    <p>Simulation never sends mail or advances eligibility. Only confirmed live deliveries count.</p>
    <label>Operator ID <input value={actor} maxLength={80} onChange={e=>identify(e.target.value)}/></label>
    {(!target || target.live) && <label> Operator key <input type="password" autoComplete="off" value={key} onChange={e=>secret(e.target.value)}/></label>}
    <p role="status">{busy?"Recording…":message}</p>
    {target && <>
      {!target.simulated && action("Simulate delivery","emails/"+target.id+"/send",{draft_id:target.draft,mode:"SIMULATION"},true)}
      {target.live && action("Send approved reply LIVE to","emails/"+target.id+"/send",{draft_id:target.draft,mode:"LIVE"})}
    </>}
    {summary && <>
      {summary.stopped?action("Resume disabled","autonomy/all/resume"):action("Emergency stop","autonomy/all/stop")}
      {summary.categories.map(s=><section key={s.category}>
        <strong>{display(s.category)} · {s.status}</strong>
        <p><progress value={s.consecutiveUnchangedCount} max={summary.threshold}/> {s.consecutiveUnchangedCount}/{summary.threshold} unchanged · {s.totalSent} delivered · {s.simulated} simulated</p>
        {s.lastRevokedReason && <p>{s.lastRevokedReason}</p>}
        {summary.live && summary.configured && s.status==="ELIGIBLE" && !s.autoSendEnabled && action("Enable live automation","autonomy/"+s.category+"/enable",{revision:s.revision})}
        {!s.stopped && (s.autoSendEnabled || s.consecutiveUnchangedCount>0) && action("Revoke","autonomy/"+s.category+"/revoke")}
      </section>)}
      <h3>Recent decisions</h3>
      {summary.events.map(e=><p key={e.id}>{e.createdAt} · {display(e.category)} · {display(e.eventType)} · {e.reason}</p>)}
      <h3>Delivery log</h3>
      {summary.deliveries.map(d=><p key={d.id}><a href={"/?email="+d.emailId}>{d.createdAt} · {display(d.category)}</a> · {d.actor} · {d.mode} · {d.state} · {d.attempts} attempts {d.detail}
        {d.automatic && d.state==="DELIVERED" && <>
          {action("Good","emails/"+d.emailId+"/audit",{rating:"GOOD"})}
          {action("Flag bad","emails/"+d.emailId+"/audit",{rating:"FLAGGED_BAD"})}
        </>}</p>)}
    </>}
  </details>;
}
