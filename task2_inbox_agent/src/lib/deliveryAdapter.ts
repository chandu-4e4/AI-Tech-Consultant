import { z } from "zod";
import type { Settings } from "./config";
export type Envelope={id:string;to:string;subject:string;body:string};
export type Result={status:"DELIVERED";receipt:string}|{status:"SIMULATED"|"FAILED"|"RETRY"|"UNKNOWN"};
export interface Adapter {
  mode:"LIVE"|"SIMULATION";
  send(message:Envelope,signal:AbortSignal):Promise<Result>;
}
export const simulation:Adapter={mode:"SIMULATION",async send(){return {status:"SIMULATED"};}};

// A gateway must guarantee idempotency and return final delivery evidence.
// Accepted, queued, invalid, or indeterminate responses are never receipts.
export function gateway(c:Settings):Adapter {
  return {mode:"LIVE",async send(message,signal){
    const response=await fetch(c.INBOX_DELIVERY_URL!,{method:"POST",redirect:"error",signal,
      headers:{"Content-Type":"application/json",Authorization:"Bearer "+c.INBOX_DELIVERY_TOKEN,
        "Idempotency-Key":message.id},body:JSON.stringify(message)});
    const data=z.discriminatedUnion("status",[
      z.strictObject({id:z.literal(message.id),status:z.literal("DELIVERED"),receipt:z.string().trim().min(1).max(250)}),
      z.strictObject({id:z.literal(message.id),status:z.enum(["FAILED","RETRY"]),accepted:z.literal(false)}),
    ]).safeParse(await response.json());
    if(!data.success || (data.data.status==="DELIVERED" && response.status!==200)) return {status:"UNKNOWN"};
    return data.data;
  }};
}
