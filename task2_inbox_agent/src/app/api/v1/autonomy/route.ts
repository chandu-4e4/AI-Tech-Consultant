import { inbox } from "@/db";
import { settings } from "@/lib/config";
import { failure, ok } from "@/lib/emailApi";
import { overview } from "@/services/autonomy";
export async function GET(){
  try {return ok(overview(inbox(),settings()),"Delivery history.");} catch(e){return failure(e);}
}
