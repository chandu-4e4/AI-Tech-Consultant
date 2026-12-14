import { readFileSync } from "node:fs";
import { parseArgs } from "node:util";
import Database from "better-sqlite3";
import { drizzle } from "drizzle-orm/better-sqlite3";
import * as schema from "@/db/schema";
import { quality } from "@/services/quality";
import { settings } from "@/lib/config";
import { evaluate } from "./evaluate";

async function run(){
  const {values}=parseArgs({options:{file:{type:"string",default:"evals/emails.json"},
    live:{type:"boolean"},compare:{type:"boolean"},reviews:{type:"string"}}});
  const data=JSON.parse(readFileSync(values.file,"utf8")),c=settings();
  console.log(JSON.stringify(await evaluate(data,c,values.live)));
  if(values.compare && values.live) console.log(JSON.stringify(await evaluate(data,{
    ...c,CLAUDE_FAST_MODEL:c.CLAUDE_BALANCED_MODEL,CLAUDE_BALANCED_MODEL:c.CLAUDE_FAST_MODEL},true)));
  if(values.reviews){
    const db=new Database(values.reviews,{readonly:true,fileMustExist:true});
    try{console.log(JSON.stringify({human:quality(drizzle(db,{schema}))}));}finally{db.close();}
  }
}
run().catch(()=>{console.error("Check dataset, mode, model settings and optional review snapshot.");process.exitCode=1;});
