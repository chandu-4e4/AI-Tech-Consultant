import { z } from "zod";
import { inbox } from "@/db";
import { settings } from "@/lib/config";
import { failure, ok } from "@/lib/emailApi";
import { reviewJson } from "@/lib/reviewApi";
import { validate } from "@/services/ingestion";
const confirmation=z.strictObject({actor:z.string().trim().regex(/^[\w.@-]{1,80}$/),confirm:z.literal(true)});
import { authorize, change } from "@/services/autonomy";
import { category } from "@/schemas/inbox";
export async function POST(req:Request,ctx:{params:Promise<{category:string;action:string}>}){
  try {
    const c=settings(),p=await ctx.params;
    authorize(c,req.headers.get("x-operator-key"));
    const data=validate(confirmation.extend({revision:z.int().nonnegative().optional()}),await reviewJson(req));
    change(inbox(),c,validate(category.or(z.literal("all")),p.category),
      validate(z.enum(["enable","revoke","stop","resume"]),p.action),data.actor,data.revision);
    return ok(null,"Authorization updated.");
  } catch(e){return failure(e);}
}
