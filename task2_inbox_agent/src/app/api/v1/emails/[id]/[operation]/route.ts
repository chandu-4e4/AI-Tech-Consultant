import { z } from "zod";
import { inbox } from "@/db";
import { settings } from "@/lib/config";
import { failure, ok } from "@/lib/emailApi";
import { reviewJson } from "@/lib/reviewApi";
import { validate } from "@/services/ingestion";
const confirmation=z.strictObject({actor:z.string().trim().regex(/^[\w.@-]{1,80}$/),confirm:z.literal(true)});
import { authorize } from "@/services/autonomy";
import { emailId } from "@/schemas/ingestion";
import { deliver,audit } from "@/services/delivery";
export async function POST(req:Request,ctx:{params:Promise<{id:string;operation:string}>}){
  try {
    const c=settings(),p=await ctx.params,id=validate(emailId,p.id);
    const operation=validate(z.enum(["audit","send","dispatch"]),p.operation);
    const body=await reviewJson(req);
    const guard=()=>authorize(c,req.headers.get("x-operator-key"));
    if(operation==="audit"){
      guard();
      const score=z.number().min(0).max(1).optional();
      const data=validate(confirmation.extend({rating:z.enum(["GOOD","FLAGGED_BAD"]),accuracy:score,tone:score}),body);
      return ok(audit(inbox(),id,data.actor,data.rating,data.accuracy,data.tone),"Audit recorded.");
    }
    const data=validate(confirmation.extend({draft_id:z.uuid(),mode:z.enum(["SIMULATION","LIVE"])}),body);
    if(data.mode==="LIVE" || operation==="dispatch") guard();
    const record=await deliver(inbox(),c,{emailId:id,draftId:data.draft_id,mode:data.mode,actor:data.actor,automatic:operation==="dispatch"});
    return ok(record,record.state,201);
  } catch(e){return failure(e);}
}
