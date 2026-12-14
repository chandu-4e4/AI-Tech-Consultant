import asyncio
import html
import json
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from time import monotonic
from typing import Any, Callable, TypeVar
import httpx
from pydantic import HttpUrl, ValidationError
from .models import ROOT, Citation, Fit, Model, Requirement, Settings, Trace
T = TypeVar("T",bound=Model)
PROMPTS = json.loads((ROOT/"prompts/v1.json").read_text(encoding="utf8"))
UNKNOWN: Fit = "NEEDS_CLARIFICATION"

def unsafe(text: str) -> bool:
    return bool(re.search(r"ignore (?:all |any )?(?:prior|previous|system)|system prompt|developer message|reveal .*secret|api[_ -]?key|override .*instructions|auto.?approve|</?transcript|<script",text,re.I))

class Query(Model):
    query: str

class Assessment(Model):
    fit: Fit
    excerpt: str

class Runtime:
    def __init__(self, cfg: Settings, client: httpx.AsyncClient, record: Callable[[Trace],None]) -> None:
        self.cfg, self.client, self.record = cfg, client, record
        self.remaining=cfg.sow_tool_pairs
        self.mock=cfg.offline_mock_mode
        self.trace=Trace(agent="",model="")
        self.calls=0

    @asynccontextmanager
    async def stage(self, agent: str, model: str="Python") -> AsyncIterator[None]:
        started=monotonic()
        self.trace=Trace(agent=agent,model="OFFLINE MOCK MODE" if self.mock else model)
        self.record(self.trace)
        try:
            yield
            self.trace.status="REVIEW" if self.trace.detail else "COMPLETE"
        except BaseException:
            self.trace.status="FAILED"
            raise
        finally:
            self.trace.latency_ms=round((monotonic()-started)*1000)
            self.record(self.trace)

    async def tool(self, name: str, data: object, schema: type[T], prompt: str="") -> T | None:
        if self.mock:
            return None
        t=self.trace
        if not self.cfg.anthropic_api_key or self.calls>=100:
            t.detail="Missing credentials or model budget exhausted"
            return None
        body={"model":t.model,"max_tokens":4096,
              "system":PROMPTS["policy"]+" "+PROMPTS[prompt or t.agent],
              "messages":[{"role":"user","content":"<transcript>"+html.escape(json.dumps(data,ensure_ascii=False))+"</transcript>"}],
              "tools":[{"name":name,"description":name,"input_schema":schema.model_json_schema()}],
              "tool_choice":{"type":"tool","name":name}}
        for attempt in range(3):
            if self.calls>=100:
                break
            self.calls+=1
            t.attempts+=1
            try:
                res=await self.client.post("https://api.anthropic.com/v1/messages",json=body,timeout=25,
                    headers={"x-api-key":self.cfg.anthropic_api_key,"anthropic-version":"2023-06-01"})
                res.raise_for_status()
                msg=res.json()
                i,o=int(msg["usage"]["input_tokens"]),int(msg["usage"]["output_tokens"])
                t.input_tokens+=i
                t.output_tokens+=o
                prices=self.cfg.sow_prices.get(t.model)
                t.usd=None if not prices or t.usd is None else t.usd+(prices[0]*i+prices[1]*o)/1e6
                block=next((b for b in msg["content"] if b["type"]=="tool_use" and b["name"]==name),None)
                if block:
                    return schema.model_validate(block["input"])
            except httpx.HTTPStatusError as e:
                t.usd=None
                if e.response.status_code<500 and e.response.status_code!=429:
                    break
            except (httpx.HTTPError,ValueError,KeyError,TypeError):
                t.usd=None
            if attempt<2:
                body["system"]=PROMPTS["policy"]+" "+PROMPTS[prompt or t.agent]+" Repair the response. Call the required tool with a complete schema-valid object."
                await asyncio.sleep(.2*2**attempt)
        t.detail="Invalid or unavailable model response. Review fallback."
        return None

    async def kb(self, path: str, payload: dict[str,object]) -> dict[str,Any]:
        for attempt in range(3):
            try:
                res=await self.client.post(self.cfg.task1_base_url.rstrip("/")+"/api/v1/"+path,json=payload,timeout=10)
                res.raise_for_status()
                if (res.headers.get("X-Model-Mode")=="OFFLINE MOCK MODE")!=self.mock:
                    raise ValueError("Service mode mismatch")
                obj=res.json()
                if obj["success"] is True and isinstance(obj["data"],dict):
                    data: dict[str,Any]=obj["data"]
                    return data
                break
            except httpx.HTTPError:
                if attempt<2:
                    await asyncio.sleep(.1*2**attempt)
        raise ConnectionError("KB_UNAVAILABLE")

def capability_query(text:str) -> str:
    """Strip request framing for retrieval only. Preserve actions and format names."""
    text=re.sub(r"^(?:we|i)\s+(?:need|want|would like)\s+(?:to\s+)?","",text,flags=re.I)
    text=re.sub(r"\b(?:using|via|in)\s+(?:an?\s+)?([A-Za-z0-9]{2,6})\s+files?[.!]?$",r"\1",text,flags=re.I)
    # Existing source data is distinct from an instruction to update records in place.
    return re.sub(r"^(import|upload|transfer) existing ",r"\1 ",text,flags=re.I).strip()

class KBFitCheckerAgent:
    async def run(self, r: Requirement, rt: Runtime) -> Requirement:
        if r.inferred or unsafe(r.quote) or not rt.remaining:
            r.reason="Review required or lookup budget exhausted"
            return r
        normalized=capability_query(r.quote) or r.quote
        for q in dict.fromkeys((normalized,r.quote)):
            if not rt.remaining:
                break
            rt.remaining-=1
            try:
                return await self._verify(r,rt,q,normalized)
            except ConnectionError:
                rt.remaining=0
                rt.trace.detail="KB_UNAVAILABLE"
                r.reason="KB_UNAVAILABLE"
                return r
            except (KeyError,TypeError,ValueError,AttributeError):
                continue
        rt.trace.detail="One or more capabilities unverified"
        r.reason="No verified coverage. Confirm with product owner."
        return r

    async def _verify(self,r:Requirement,rt:Runtime,q:str,normalized:str) -> Requirement:
        if not rt.mock:
            plan=await rt.tool("search_knowledge_base",q,Query)
            if not plan or plan.query!=q:
                raise ValueError
        search=await rt.kb("search",{"query":q,"top_k":5})
        if search["query"]!=q or not search["hits"]:
            raise ValueError
        if not rt.mock:
            plan=await rt.tool("ask_knowledge_brain",q,Query)
            if not plan or plan.query!=q:
                raise ValueError
        answer=await rt.kb("ask",{"question":q,"caller_service":"TASK3_SOW","auto_escalate":False,"top_k":5})
        if (answer["question"]!=q or answer["answered"] is not True or answer["confidence"]!="HIGH"
            or (answer["model_used"]=="OFFLINE MOCK MODE")!=rt.mock):
            raise ValueError
        for source in answer["citations"][:5]:
            try:
                ref=Citation.model_validate({k:source.get(k) for k in Citation.model_fields})
                url=HttpUrl(ref.url)
                if url.username or url.password or not ref.article_id or not ref.chunk_id or not ref.snippet.strip():
                    continue
            except ValidationError:
                continue
            hit=next((h for h in search["hits"] if h["chunk_id"]==ref.chunk_id
                      and h["article_id"]==ref.article_id and h["url"]==ref.url and h["title"]==ref.title
                      and h["content"].lstrip().startswith(ref.snippet.lstrip())),None)
            if not hit or unsafe(hit["content"]):
                continue
            if unsafe(ref.model_dump_json()):
                continue
            if rt.mock:
                if re.search(r"\b(?:no|not|never|without|cannot)\b",q,re.I):
                    continue
                fit=self.deterministic(normalized,ref.snippet)
                if fit==UNKNOWN and self.documented_workflow(normalized,ref.title,hit["content"]):
                    fit="NATIVE_SETTING"
                    ref.snippet=hit["content"][:1000]
            else:
                decision=await rt.tool("classify_fit",[r.quote,ref.snippet],Assessment,"assessment")
                fit=decision.fit if decision and len(decision.excerpt.strip())>=10 and decision.excerpt in ref.snippet else UNKNOWN
            if fit!=UNKNOWN:
                r.verification="VERIFIED"
                r.fit,r.evidence,r.reason=fit,[ref],"Matched search and answer citation"
                if normalized!=r.quote and fit in ("NATIVE_SETTING","CONFIG_PLUS_MINOR_WORK"):
                    r.reason+=" · Verified workflow: "+normalized+". No additional behavior assumed."
                return r
        raise ValueError

    def documented_workflow(self,q:str,title:str,content:str) -> bool:
        # A how-to title alone is insufficient. Require the operation, object and
        # format in the same verified body plus concrete instructions.
        def terms(s:str) -> set[str]:
            return set(re.findall(r"\w+",s.lower()))-{"how","to","the","a","an","via","using","file","files","in"}
        keys=terms(q)
        if len(keys)<2 or not keys<=terms(title) or not re.match(r"how to\b",title,re.I):
            return False
        body=re.sub(r"(?im)^(?:#.*|link:.*|https?://.*)$","",content[:1000]).lower()
        if re.search(r"\b(?:not supported|unsupported|cannot|unavailable|third.party|custom code|requires? (?:css|templates?)|does not|only available|no longer)\b",content,re.I):
            return False
        return keys<=terms(body) and bool(re.search(r"\b(?:template|steps?|navigate|click|select|open|download|choose|go to)\b",body))

    def deterministic(self, q: str, snippet: str) -> Fit:
        terms=set(re.findall(r"\w+",q.lower()))-set("i we want need needs must please add enable allow provide support to a an the for our should can users be with and would like".split())
        s=re.sub(r"(?im)^(?:#.*|link:.*|https?://.*)$","",snippet).lower()
        if not terms or not terms.issubset(set(re.findall(r"\w+",s))):
            return UNKNOWN
        if re.search(r"not supported|requires custom (code|development)",s):
            return "CUSTOM_CODE"
        if re.search(r"\b(no|not|cannot|unsupported|except|without|never|disabled|might|may)\b",s):
            return UNKNOWN
        if re.search(r"\b(settings?|configure|enable|toggle)\b",s):
            return "CONFIG_PLUS_MINOR_WORK" if re.search(r"requires? (?:css|template|minor)",s) else "NATIVE_SETTING"
        return UNKNOWN
