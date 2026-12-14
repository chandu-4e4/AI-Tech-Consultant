import hashlib
import math
import re
from decimal import Decimal
from .models import Currency, Change, Finding, Findings, Meeting, Model, Requirement, Scope, Segment, Settings, Task
from .gateway import KBFitCheckerAgent, Runtime, unsafe

SPEAKER=re.compile(r"^\s*(?:\[\d[\d:. ]*\]\s*)?(?!(?:timeline|launch date|business objective|goal|objective|assumption|acceptance|dependency|constraint|budget|deadline|out of scope|requirement|decision|priority):)([\w .()'-]{1,50}):\s*",re.I)
WORK={"FUNCTIONAL","NON_FUNCTIONAL"}
REMOVE=re.compile(r"\b(remove|drop|cancel|exclude|no longer|omit)\b",re.I)
MODIFY=re.compile(r"\b(modify|replace|change|update|instead|increase|decrease|extend|revise)\b",re.I)

class TranscriptChunkerAgent:
    def run(self, key: str, meeting: Meeting, cfg: Settings) -> list[Segment]:
        raw=meeting.raw_text
        segments=[]
        start=0
        while start<len(raw):
            end=min(start+cfg.sow_chunk_chars,len(raw))
            if end<len(raw):
                boundary=raw.rfind("\n",start+max(cfg.sow_overlap,cfg.sow_chunk_chars//2),end)
                if boundary>=0:
                    end=boundary+1
            chunk=raw[start:end]
            speakers=list(dict.fromkeys(m[1] for line in chunk.splitlines() if (m:=SPEAKER.match(line))))
            segments.append(Segment(meeting=key,start=raw.count("\n",0,start)+1,end=raw.count("\n",0,end-1)+1,
                                    offset=start,text=chunk,speakers=speakers))
            if end==len(raw):
                break
            start=end-cfg.sow_overlap
        return segments

# Coordination belongs in the meeting record, never in the delivery estimate.
ADMIN=re.compile(
    r"\b(?:prepare|share|request|send|give|provide|submit|issue|draft|create|give us|need|want|receive|put together|get)"
    r"\s+(?:(?:us|me|a|an|the|your|separate|revised|detailed|new|updated|formal|cost|price|final|additional|initial|project|itemized|written)\s+){0,6}"
    r"(?:quotation|quote|estimate|proposal|scope of work|meeting (?:notes|minutes)|sow|cost breakdown|timeline)\b"
    r"|\b(?:quote|price|estimate|bill)\b.{0,32}\bseparately\b"
    r"|\b(?:schedule|arrange|book|set up)\b.{0,25}\b(?:call|meeting|demo)\b"
    r"|\b(?:we(?:'ll| will)|i(?:'ll| will)) (?:check|review|follow up|confirm|discuss|investigate|look into|send you)\b",re.I)

CONSULTANT=re.compile(r"\b(consultant|interviewer|facilitator|advisor|project manager)\b",re.I)
EXCLUDE=re.compile(
    r"\b(?:out[ -]of[ -]scope|not (?:included|needed|required|in scope)|outside (?:the )?scope|"
    r"excluded|exclude|defer(?:red)?|later phase|future phase|do not need|don't need|won't include|"
    r"(?:do not|don't|never) include|leave .{1,70}? out of|keep .{1,70}? out of)\b",re.I)
SEPARATE_QUOTE=re.compile(
    r"\b(?:separate(?:ly)?|standalone|independent)\b.{0,120}\b(?:quotation|quote|estimate|pricing)\b"
    r"|\b(?:quotation|quote|estimate|price|pricing)\b.{0,140}\b(?:separate(?:ly)?|standalone|independent)\b",re.I)
SCHEDULE=re.compile(
    r"\b(?:launch|timeline|deadline|time frame|timeframe|go[ -]live|delivery date|target date|"
    r"completion (?:date|window|target)|project schedule)\b"
    r"|\b(?:launch(?:ed|ing)?|deliver(?:ed|y)?|complet(?:e|ed|ion)|ready|release|rollout|finish(?:ed)?)\b"
    r".{0,45}\b(?:by|before|within|in|on|next|this|no later than)\b",re.I)
SCHEDULE_CHANGE=re.compile(r"\b(?:move|push|shift|reschedule|shorten|bring forward)\b",re.I)
SCOPE_BOUNDARY=re.compile(
    r"\b(?:out[ -]of[ -]scope|outside (?:the )?scope|"
    r"(?:scope|baseline|project|release|delivery|phase|sow))\b",re.I)


def separate_scope_quote(text:str) -> bool:
    exclusion=EXCLUDE.search(text)
    return bool(SEPARATE_QUOTE.search(text) and exclusion and
                SCOPE_BOUNDARY.search(text[exclusion.start():]))


def statement_parts(line:str) -> list[str]:
    """Keep an explicit separate quote and its adjacent exclusion together."""
    boundaries=[0,*(m.end() for m in re.finditer(r"(?<=[.!?;])\s+",line)),len(line)]
    parts:list[str]=[]
    i=0
    while i+1<len(boundaries):
        end=i+1
        part=line[boundaries[i]:boundaries[end]].strip()
        if end+1<len(boundaries) and not separate_scope_quote(part):
            following=line[boundaries[end]:boundaries[end+1]].strip()
            if separate_scope_quote(line[boundaries[i]:boundaries[end+1]]):
                end+=1
                part=line[boundaries[i]:boundaries[end]].strip()
        parts.append(part)
        i=end
    return parts

def administrative(text:str) -> bool:
    match=ADMIN.search(text)
    if not match:
        return False
    # A product that generates quotes is distinct from requesting a quote for a product.
    return not (re.search(r"\b(?:users?|customers?|members?|system|portal|app|software|automatically|automated)\b",text[:match.start()],re.I)
                or re.match(r"\s+(?:generator|module|button|workflow|automatically|system|feature)\b",text[match.end():],re.I))

def parse_statement(text: str) -> Finding:
    kind="FUNCTIONAL"
    for pattern,label in [
        (r"\?$","QUESTION"),
        (EXCLUDE.pattern,"EXCLUSION"),
        (r"\b(acceptance criteria|accepted when|success means|considered complete|done when|verified when|pass if)\b","ACCEPTANCE"),
        (r"\b(budget|deadline|constraint|timeline|time frame|timeframe|must use|target date|launch date|go.live date|spending limit|cost ceiling|maximum spend|delivery date|time limit)\b"
         r"|\b(?:go live|live)\b.{0,45}\b(?:by|before|within|in|on|next|this|no later than)\b|"+SCHEDULE.pattern+
         r"|\b(?:within|in)\s+(?:\d+|\w+)\s+(?:business )?(?:weeks?|months?|days?)\b","CONSTRAINT"),
        (r"out.of.scope|^exclude","EXCLUSION"),(r"^assum|we assume","ASSUMPTION"),
        (r"acceptance|^done when|^verify","ACCEPTANCE"),(r"depend|prerequisite","DEPENDENCY"),
        (r"\b(objectives?|goals?|aim to|business outcome|purpose is|our mission|trying to|our business needs to|we aim to|we are looking to|we intend to)\b"
         r"|\b(?:increase|grow|improve|boost|reduce|cut|save|streamline|eliminate)\s+(?:our |the )?(?:sales|revenue|profits?|leads?|conversion|retention|customer satisfaction|membership|manual|costs?|admin|time|effort|workload|registrations?|signups?|operating costs?|visibility|engagement|productivity|efficiency|bookings?|churn)\b","OBJECTIVE"),
        (r"\b(?:we|i)\s+(?:want|plan|intend|aim|hope|would like) to (?:build|create|launch|establish|start|develop)\b.*\b(?:platform|website|marketplace|portal|business|directory|store|community)\b","OBJECTIVE"),
        (r"performance|security|seconds|latency|accessible|uptime|encryption","NON_FUNCTIONAL"),
        ]:
        if re.search(pattern,text,re.I):
            kind=label
            break
    dependency=re.search(r"\b(?:depends? on|requires? access to|only after|subject to)\s+(.+)",text,re.I)
    if kind in ("DEPENDENCY","FUNCTIONAL") and dependency and dependency.start()>10 and re.search(r"\b(need|must|implement|add|enable|build|want)\b",text,re.I):
        kind="FUNCTIONAL"
    return Finding.model_validate(dict(quote=text,kind=kind,inferred=kind=="ASSUMPTION",
        dependency=dependency[1] if dependency else "",
        priority="High" if re.search(r"\b(must|critical|urgent|required)\b",text,re.I) else
                 "Low" if re.search(r"nice to have|optional",text,re.I) else "Normal"))

class ConsultantDiscoveryAgent:
    async def run(self, chunks: list[Segment], meetings: dict[str,Meeting], rt: Runtime, scope: Scope) -> list[Requirement]:
        found: dict[str,Requirement]={}
        seen:set[str]=set()
        source_lines={key:m.raw_text.split("\n") for key,m in meetings.items()}
        speakers:dict[tuple[str,int],str]={}
        for key,source in source_lines.items():
            speaker=""
            for number,line_text in enumerate(source,1):
                label=SPEAKER.match(line_text.strip(" #*-\t").replace("**",""))
                if label:
                    speaker=label[1].strip()
                speakers[key,number]=speaker
        visited:set[tuple[str,int]]=set()
        for chunk in chunks:
            lines=source_lines[chunk.meeting]
            result=None
            if unsafe(chunk.text):
                scope.warnings.append("Potential instruction injection in "+chunk.meeting+". Review source manually.")
            else:
                result=await rt.tool("extract_requirements",chunk.text,Findings)
            items:list[tuple[int,Finding]]=[]
            if result and result.items and all(f.quote in chunk.text for f in result.items):
                items=[(chunk.start+chunk.text.count("\n",0,chunk.text.index(f.quote)),f) for f in result.items]
                # A model may split either clause into its own finding. Recover
                # the original paired wording before classifying or estimating it.
                for n in range(chunk.start,chunk.end+1):
                    line=SPEAKER.sub("",lines[n-1]).strip()
                    for part in statement_parts(line):
                        if separate_scope_quote(part) and part in chunk.text and not unsafe(part):
                            items=[(i,f) for i,f in items if i!=n or f.quote.strip() not in part]
                            items.append((n,parse_statement(part)))
                items.sort(key=lambda item:item[0])
            else:
                if not rt.mock:
                    rt.trace.detail="Using deterministic extraction. Check against transcript."
                for n in range(chunk.start,chunk.end+1):
                    if (chunk.meeting,n) in visited:
                        continue
                    visited.add((chunk.meeting,n))
                    line=SPEAKER.sub("",lines[n-1].strip(" #*-\t").replace("**","")).strip()
                    for part in statement_parts(line):
                        if len(part)<4 or unsafe(part) or re.fullmatch(r"(hi|ok|hello|thanks|thank you)[.!]?",part,re.I):
                            continue
                        for pos in range(0,len(part),1800):
                            excerpt=part[pos:pos+1800].strip()
                            if excerpt:
                                items.append((n,parse_statement(excerpt)))
            for n,f in items:
                if unsafe(f.model_dump_json()):
                    continue
                speaker=speakers[chunk.meeting,n]
                if CONSULTANT.search(speaker):
                    if not f.quote.endswith("?"):
                        continue
                    f.kind="QUESTION"
                if f.kind!="QUESTION" and separate_scope_quote(f.quote):
                    f.kind="EXCLUSION"
                    f.question=""
                    f.acceptance=""
                elif administrative(f.quote):
                    f.kind="ADMINISTRATIVE"
                    f.question=""
                norm=" ".join(f.quote.lower().split())
                if norm in seen:
                    continue
                seen.add(norm)
                rid="R-"+hashlib.sha256((chunk.meeting+norm).encode()).hexdigest()[:10]
                r=Requirement(**f.model_dump(),id=rid,meeting=chunk.meeting,line=n,speaker=speaker)
                if r.kind in WORK and not r.question:
                    r.question=("Which observable results and metrics define success?" if re.search(
                        r"\b(better|easy|faster|modern|improve)\b",norm) else "Who will validate and sign off on the requirements?")
                if r.kind in WORK and (not f.question):
                    if re.search(r"\b(?:import|migrat\w*)\b",norm):
                        r.question="Which source fields, validation rules and duplicate handling are required?"
                    elif re.search(r"\b(?:notifications?|alerts?)\b",norm):
                        r.question="Which events, recipients, channels and consent rules apply?"
                    elif re.search(r"\b(?:reports?|dashboard|analytics)\b",norm):
                        r.question="Which measures, data sources and access roles are required?"
                    elif re.search(r"\b(?:search|filters?)\b",norm) and "better" in norm:
                        r.question="Which queries and expected results will demonstrate improved search?"
                found[rid]=r
        return list(found.values())

def money(hours: int, rate: float | None) -> float | None:
    return None if rate is None else float((Decimal(str(rate))*hours).quantize(Decimal(".01")))

class DeveloperEstimatorAgent:
    def run(self, r: Requirement, cfg: Settings) -> Task:
        drivers=[]
        if re.search(r"\b(integrat(?:ion|e|ing)|sync(?:hroni[sz]ation)?|webhooks?|external api)\b",r.quote,re.I):
            drivers.append("interface contract and failure paths")
        if re.search(r"\b(migrat(?:ion|e|ing)|data mapping|deduplication)\b",r.quote,re.I):
            drivers.append("data mapping and reconciliation")
        if re.search(r"\b(real.time|encryption|concurrency|uptime)\b",r.quote,re.I):
            drivers.append("additional reliability or security checks")
        if r.dependency:
            drivers.append("dependency validation")
        discovery=r.fit=="NEEDS_CLARIFICATION"
        unit=cfg.sow_base_hours[r.fit]
        # One additional technical investigation for integration/migration, half
        # a work unit for narrower constraints. Never quote implementation on gaps.
        extra=sum(unit if d.startswith(("interface","data mapping")) else math.ceil(unit/2) for d in drivers)
        base=unit+min(extra,unit if discovery else 2*unit)
        basis=f"{unit} h base + {base-unit} h for "+(", ".join(drivers) or "no added complexity")
        qa=math.ceil(base*cfg.sow_qa_percent/100)
        surfaces=set(re.findall(r"\b(?:sms|email|push|whatsapp|web|android|ios)\b",r.quote.lower().replace("e-mail","email")))
        if len(surfaces)>1:
            # Validate a separate path per extra client or delivery channel.
            qa+=len(surfaces)-1
            basis+=f". QA includes one extra validation hour per additional channel/platform ({', '.join(sorted(surfaces))})"
        verb,role={
            "NATIVE_SETTING":("Configure and verify","Config/Admin"),
            "CONFIG_PLUS_MINOR_WORK":("Configure and adapt the template for","Frontend"),
            "CUSTOM_CODE":("Design, implement and test","Backend"),
            "NEEDS_CLARIFICATION":("Investigate feasibility and define acceptance tests for","Consultant")
        }[r.fit]
        return Task(id="T-"+r.id,requirement=r.id,fit=r.fit,role=role,description=verb+" — "+r.quote,
            complexity="S" if base<=3 else "M" if base<=8 else "L" if base<=20 else "XL",
            minimum=math.ceil(base*.75)+qa,likely=base+qa,maximum=math.ceil(base*1.5)+qa,testing=qa,
            assumption=("Discovery only, implementation excluded. " if discovery else "One environment and one QA cycle. ")+basis,
            dependency=r.dependency or "Confirm access and acceptance criteria",
            risk="Unverified capability" if not r.evidence else "Confirm compatibility with deployed version")

class Link(Model):
    id: str

# Normalize phrasing, never quantities, permissions, negation or channel names.
FILLER=set(("we our us i would like want wants need needs require requires required must should can could please "
            "the a an for to by via using with of from be able ability allow enable support add include have "
            "provide keep existing same as before previously discussed agreed original remains remain still unchanged "
            "continue also now functionality feature features option feature request as and retain unchanged remain").split())
ALIASES={"alerts":"notification","alert":"notification","notifications":"notification","notify":"notification",
         "emails":"email","filters":"filter","filtering":"filter","searching":"search","searchable":"search",
         "categories":"category","locations":"location","members":"member","users":"user","listings":"listing",
         "customers":"customer","profiles":"profile","payments":"payment","importing":"import","exporting":"export","files":"file",
         "registration":"register","signup":"register","registrations":"register","admins":"admin",
         "administrators":"admin","administrator":"admin","viewing":"view","display":"show","displaying":"show"}

def words(text:str) -> set[str]:
    raw=text.casefold().replace("e-mail","email")
    raw=re.sub(r"\btext messages?\b","sms",raw)
    raw=re.sub(r"\b(?:sign[ -]?up|create an account)\b","register",raw)
    raw=re.sub(r"\b(?:send|receive|get)\s+(?=(?:email |sms |push )?(?:alerts?|notifications?))","",raw)
    raw=re.sub(r"\b(?:in addition to|along with|as well as)\b"," ",raw)
    raw=re.sub(r"\b(?:using|via|in) (?:an? )?(\w{2,6}) files?\b",r"\1",raw)
    raw=re.sub(r"\b(?:import|upload) existing\b","import",raw)
    return {ALIASES.get(w,w) for w in re.findall(r"\w+(?:\.\d+)?",raw) if w not in FILLER}

def equivalent(a:str,b:str) -> bool:
    if a.casefold()==b.casefold():
        return True
    left,right=words(a),words(b)
    if not left or left!=right:
        return False
    # Keep direction-sensitive statements and explicit changes for review.
    if re.search(r"\b(?:from|into|instead|replace|except|not|never|without|only|before|after)\b",a+" "+b,re.I):
        return False
    return True

def target(text:str, candidates:dict[str,str],remove:bool) -> str|None:
    requested=words(REMOVE.sub("",text) if remove else text)-{"remove","drop","cancel","omit","change","modify","replace","update","extend","new","instead"}
    if not requested:
        return None
    ranked=[]
    for key,quote in candidates.items():
        prior=words(quote)
        common=prior & requested
        exact_removal=requested==prior
        # A client may omit the purpose clause when withdrawing a feature.
        # Only accept a unique, specific name and preserve numeric qualifiers.
        named_removal=(len(requested)>=2 and requested<prior and
                       re.findall(r"\d+",text)==re.findall(r"\d+",quote)
                       and re.search(r"\b(?:to|for|that|which)\b",quote,re.I) is not None
                       and any(words(quote[:m.start()])==requested for m in re.finditer(r"\b(?:to|for|that|which)\b",quote,re.I)))
        if not common or (remove and not (exact_removal or named_removal)):
            continue
        if not remove and re.search(r"\b(?:separate|independent|standalone)\b",text,re.I):
            continue
        if not remove and not MODIFY.search(text) and not (
            prior<requested or "notification" in common or len(common)>=2 and len(common)*2>=len(prior|requested)
        ):
            continue
        ranked.append((1.0 if remove else len(common)/len(prior|requested),key))
    ranked.sort(reverse=True)
    return ranked[0][1] if ranked and (len(ranked)==1 or ranked[0][0]>ranked[1][0]) else None

def constraint_topic(text:str) -> str:
    if re.search(r"\bbudget\b",text,re.I):
        return "budget"
    if SCHEDULE.search(text):
        return "timeline"
    return ""

class ScopeDiffAgent:
    async def run(self, base: Scope, scope: Scope, rate: float | None, rt: Runtime) -> Scope:
        old={r.id:r for r in base.requirements}
        # Build a working copy so even in-memory callers keep their approved snapshot.
        current={k:r.model_copy(deep=True) for k,r in old.items()}
        tasks={t.requirement:t.model_copy() for t in base.tasks}
        fresh={t.requirement:t for t in scope.tasks}
        corrected=set()
        for key,item in current.items():
            if key not in tasks:
                continue
            kind=parse_statement(item.quote).kind
            if CONSULTANT.search(item.speaker) or administrative(item.quote):
                kind="ADMINISTRATIVE"
            if kind not in {"ADMINISTRATIVE","OBJECTIVE","CONSTRAINT","QUESTION","EXCLUSION","ACCEPTANCE"}:
                continue
            item.kind=kind
            item.question=""
            item.acceptance=""
            prior_task=tasks.pop(key)
            corrected.add(key)
            scope.changes.append(Change(kind="REMOVED",before=item.quote,after="Reclassified as "+kind,
                baseline_id=key,delta=-prior_task.likely,additional_cost=money(0,rate),
                impact="Non-billable baseline correction. Confirm during review."))
        for r in scope.requirements:
            text=r.quote
            if r.kind=="ADMINISTRATIVE":
                current[r.id]=r
                continue
            if any(x.kind==r.kind and equivalent(x.quote,text) for x in current.values()):
                continue
            if r.kind=="EXCLUSION" and separate_scope_quote(text):
                current[r.id]=r
                scope.changes.append(Change(kind="OUT_OF_SCOPE_EXTRA_QUOTE",after=text,delta=0,
                    source_id=r.id,additional_cost=None,requires_estimation=True,
                    impact="Excluded from the main scope and estimate. Prepare a separate quotation after scoping."))
                continue
            remove=bool(REMOVE.search(text)) and r.kind in WORK
            candidates={k:v.quote for k,v in current.items() if v.kind in WORK and k in old}
            match=None
            if r.kind=="CONSTRAINT" and constraint_topic(text):
                topic=constraint_topic(text)
                same=[k for k,item in current.items() if item.kind=="CONSTRAINT"
                      and constraint_topic(item.quote)==topic]
                if len(same)==1 and (MODIFY.search(text) or topic=="timeline" and SCHEDULE_CHANGE.search(text)):
                    match=same[0]
            if r.kind in WORK:
                match=next((k for k in candidates if k.casefold() in text.casefold()),None)
                if not match:
                    match=target(text,candidates,remove)
                if not match and (remove or MODIFY.search(text)) and not rt.mock:
                    link=await rt.tool("match_requirement",[text,candidates],Link)
                    if link and link.id in candidates:
                        match=link.id
                if not match and (remove or MODIFY.search(text)):
                    scope.warnings.append("Confirm change target for "+r.id)
            prior=None
            if match:
                previous=current.pop(match)
                before=previous.quote
                prior=tasks.pop(match,None)
                hours=prior.likely if prior else 0
            else:
                before=""
                hours=0
            if remove and not match:
                r.kind="EXCLUSION"
            if not (remove and match):
                current[r.id]=r
                if r.id in fresh and r.kind in WORK:
                    tasks[r.id]=fresh[r.id]
            pending=False
            if prior and not remove and r.id in tasks:
                revised=tasks[r.id]
                if revised.likely<=prior.likely:
                    pending=True
                    # Retain the approved allowance until a human estimates the
                    # replacement. Do not invent a discount or zero-cost extension.
                    tasks[r.id]=prior.model_copy(update={
                        "id":"T-"+r.id,"requirement":r.id,
                        "description":"Prior allowance only · "+prior.description,
                        "risk":"Changed work requires further estimation",
                        "assumption":"Unpriced change. "+prior.assumption})
                    scope.warnings.append(r.id+" · Further estimation required. Original allowance retained.")
            delta=(tasks[r.id].likely if r.id in tasks else 0)-hours
            change=Change.model_validate(dict(kind="REMOVED" if remove and match else "MODIFIED" if match else
                "NEW_IN_SCOPE" if r.kind not in WORK or re.search(r"\b(within scope|clarification)\b",text,re.I) else "OUT_OF_SCOPE_EXTRA_QUOTE",
                before=before,after=text,delta=delta,additional_cost=None,requires_estimation=pending,
                source_id=r.id,baseline_id=match or "",
                impact=r.id+" · "+("Further estimation required" if pending else
                    r.dependency or "Review downstream dependencies and milestone impact")))
            if change.kind in {"MODIFIED","OUT_OF_SCOPE_EXTRA_QUOTE"} and not pending:
                change.quoted_hours=max(0,delta)
            if not pending:
                change.additional_cost=money(change.quoted_hours,rate)
            if change.kind in {"MODIFIED","OUT_OF_SCOPE_EXTRA_QUOTE"} and r.kind in WORK and r.fit=="NEEDS_CLARIFICATION":
                change.requires_estimation=True
                change.impact+=" · Implementation requires further estimation. Any added hours cover discovery only."
            scope.changes.append(change)
        for k in sorted((old.keys() & current.keys())-corrected):
            scope.changes.append(Change(kind="UNCHANGED",baseline_id=k,before=old[k].quote,after=old[k].quote,delta=0,additional_cost=money(0,rate),impact="Carry forward"))
        scope.requirements=list(current.values())
        scope.tasks=list(tasks.values())
        scope.gross_additional_hours=sum(max(0,c.delta) for c in scope.changes)
        scope.removed_hours=sum(max(0,-c.delta) for c in scope.changes)
        scope.net_change_hours=scope.gross_additional_hours-scope.removed_hours
        if scope.net_change_hours!=sum(t.likely for t in scope.tasks)-sum(t.likely for t in base.tasks):
            raise ValueError("Change order does not reconcile to the approved task list")
        scope.gross_additional_cost=money(scope.gross_additional_hours,rate)
        scope.removed_cost=money(scope.removed_hours,rate)
        scope.net_change_cost=money(scope.net_change_hours,rate)
        scope.additional=sum(c.quoted_hours for c in scope.changes)
        scope.additional_cost=money(scope.additional,rate)
        return scope

class Highlights(Model):
    objectives: list[str]

def budget_check(s:Scope) -> str:
    budgets=[r.quote for r in s.requirements if r.kind=="CONSTRAINT" and re.search(r"\bbudget\b",r.quote,re.I)]
    if not budgets:
        return ""
    if len(budgets)!=1 or s.cost is None:
        return "Budget comparison pending a single budget and hourly rate."
    text=budgets[0]
    match=re.search(r"(?:(INR|USD|₹|US\$|\$)\s*([\d,]+(?:\.\d+)?)|([\d,]+(?:\.\d+)?)\s*(INR|USD|rupees?|dollars?))",text,re.I)
    if not match or len(re.findall(r"\d[\d,.]*",text))!=1 or re.search(r"\b(lakhs?|crores?|thousand|million)\b|\d[km]\b",text,re.I):
        return "Budget comparison pending an explicit amount and currency."
    if len(re.findall(r"INR|USD|₹|US\$|\$|rupees?|dollars?",text,re.I))!=1:
        return "Budget comparison pending one clearly identified currency."
    code=(match[1] or match[4]).upper()
    currency="INR" if code in ("INR","₹","RUPEE","RUPEES") else "USD"
    if s.currency!=currency:
        return f"Budget in {currency} and estimate in {s.currency}. No conversion or comparison."
    raw=match[2] or match[3]
    if not re.fullmatch(r"(?:\d+|\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3})(?:\.\d{1,2})?",raw):
        return "Budget comparison pending a valid amount."
    amount=Decimal(raw.replace(",",""))
    difference=amount-Decimal(str(s.cost))
    return (f"Budget {currency} {amount:,.2f}. Priced work is {currency} {abs(difference):,.2f} "
            +("over budget." if difference<0 else "within budget.")+
            (" Unverified implementation excluded." if s.discovery_hours else ""))

def price(cost: float|None,currency:Currency) -> str:
    return "Rate pending" if cost is None else f"{currency} {cost:,.2f}"

def render(scope: Scope,title: str,client: str) -> str:
    out=[title+" — Scope of work for "+client,scope.mode,"Executive summary",scope.summary,*scope.warnings]
    for heading,kinds in [("Business objectives",{"OBJECTIVE"}),("Project scope",WORK),
                          ("Dependencies, assumptions and constraints",{"DEPENDENCY","CONSTRAINT","ASSUMPTION"}),
                          ("Out of scope",{"EXCLUSION"}),("Administrative follow-up · no charge",{"ADMINISTRATIVE"}),("Acceptance criteria",{"ACCEPTANCE"}),("Open questions",{"QUESTION"})]:
        out+=["",heading]
        rows=[r for r in scope.requirements if r.kind in kinds]
        for r in rows:
            out.append(f"{r.id} · {r.priority} · {r.quote} ({r.speaker} {r.meeting} L{r.line})"+(" [assumption]" if r.inferred else ""))
            if r.kind in WORK:
                out.append(r.fit+" · "+r.reason)
                for ref in r.evidence:
                    out.append(ref.title+" — "+ref.url+" · "+ref.snippet+" "+" ".join(ref.image_captions))
        if heading=="Open questions":
            out.extend(scope.questions or list(dict.fromkeys(r.question for r in scope.requirements if r.question)))
        if heading=="Acceptance criteria":
            out.extend(r.acceptance for r in scope.requirements if r.acceptance)
        if not rows and not (heading=="Open questions" and scope.questions) and not (
                heading=="Acceptance criteria" and any(r.acceptance for r in scope.requirements)):
            out.append("No explicit items recorded. Confirm during review.")
    out+=["","Deliverables and estimated effort · minimum / likely / maximum hours"]
    for phase,fits in [("Discovery",{"NEEDS_CLARIFICATION"}),("Configuration",{"NATIVE_SETTING","CONFIG_PLUS_MINOR_WORK"}),("Custom development",{"CUSTOM_CODE"})]:
        out.append(phase)
        for t in scope.tasks:
            if t.fit in fits:
                out.extend([f"{t.id} · {t.role} · {t.complexity} · {t.description}",
                    f"{t.minimum} / {t.likely} / {t.maximum} h including {t.testing} h QA · {t.assumption}",
                    "Dependency: "+t.dependency+" · Risk: "+t.risk])
    if scope.hourly_rate is not None:
        out.append(f"Hourly rate · {price(scope.hourly_rate,scope.currency)}")
    out+=[f"Planning estimate only · {scope.minimum} / {scope.likely} / {scope.maximum} h · {price(scope.cost,scope.currency)}",
          f"Estimated native configuration savings vs custom work: {scope.savings} h"]
    if scope.discovery_hours or scope.implementation_hours:
        out.append(f"Discovery only: {scope.discovery_hours} h · Implementation: {scope.implementation_hours} h")
    if scope.budget_note:
        out.append(scope.budget_note)
    if scope.changes:
        out+=["","Change order against v"+str(scope.baseline)]
        for c in scope.changes:
            quote="Estimation pending" if c.requires_estimation and c.additional_cost is None else price(c.additional_cost,scope.currency)
            out.append(f"{c.kind} · {c.before} → {c.after} · {c.delta:+} h · Extra quote: {quote} · {c.impact}")
        out.extend([f"Gross additions: {scope.gross_additional_hours} h · {price(scope.gross_additional_cost,scope.currency)}",
                    f"Removed effort: {scope.removed_hours} h · {price(scope.removed_cost,scope.currency)}",
                    f"Net scope change: {scope.net_change_hours:+} h · {price(scope.net_change_cost,scope.currency)}",
                    "Additional quotation · excludes absorbed additions and pending estimates. Removals are not automatic credits."])
        out.append(f"Additional estimate included above: {scope.additional} h · {price(scope.additional_cost,scope.currency)}")
    if scope.notes:
        out+=["","Reviewer amendments",*scope.notes]
    return "\n".join(out+["","Next steps","Confirm open questions and exclusions, agree acceptance tests, then schedule discovery, implementation and QA. Timing subject to review."])

class ProposalWriterAgent:
    async def run(self,s: Scope,title: str,client: str,rate: float|None,rt: Runtime) -> Scope:
        s.hourly_rate=rate
        for task in s.tasks:
            task.currency=s.currency
            task.estimated_cost=money(task.likely,rate)
        s.minimum=sum(t.minimum for t in s.tasks)
        s.likely=sum(t.likely for t in s.tasks)
        s.maximum=sum(t.maximum for t in s.tasks)
        s.cost=money(s.likely,rate)
        s.discovery_hours=sum(t.likely for t in s.tasks if t.fit=="NEEDS_CLARIFICATION")
        s.implementation_hours=s.likely-s.discovery_hours
        s.budget_note=budget_check(s)
        groups:dict[str,list[str]]={}
        for r in sorted(s.requirements,key=lambda x:{"High":0,"Normal":1,"Low":2}[x.priority]):
            if r.question:
                groups.setdefault(r.question,[]).append(r.id)
        s.questions=[q+" ("+", ".join(ids)+")" for q,ids in groups.items()]
        s.savings=sum(max(0,rt.cfg.sow_base_hours["CUSTOM_CODE"]-t.likely) for t in s.tasks if t.fit=="NATIVE_SETTING")
        goals=[r.quote for r in s.requirements if r.kind=="OBJECTIVE"]
        selected=await rt.tool("prioritize_objectives",goals,Highlights) if goals else None
        lead=[q for q in selected.objectives if q in goals] if selected else []
        s.summary=" ".join((lead or goals)[:3])+f" This plan covers {len(s.tasks)} work items. Unverified features are scoped for investigation only."
        s.proposal=render(s,title,client)
        return s

async def pipeline(rt: Runtime, meetings: dict[str,Meeting],title: str,client: str,rate: float|None,
                   baseline: tuple[int,Scope]|None, notes:list[str],currency:Currency='USD') -> tuple[Scope,list[Segment]]:
    cfg=rt.cfg
    s=Scope(currency=currency,mode="OFFLINE MOCK MODE" if rt.mock else "LIVE PIPELINE",notes=notes)
    async with rt.stage("TranscriptChunkerAgent"):
        chunks=[c for key,m in meetings.items() for c in TranscriptChunkerAgent().run(key,m,cfg)]
    async with rt.stage("ConsultantDiscoveryAgent",cfg.claude_fast_model):
        s.requirements=await ConsultantDiscoveryAgent().run(chunks,meetings,rt,s)
        if rt.trace.detail:
            s.warnings.append(rt.trace.detail)
        if not s.requirements:
            s.warnings.append("No requirements extracted. Review the transcript.")
    async with rt.stage("KBFitCheckerAgent",cfg.claude_balanced_model):
        for r in s.requirements:
            if r.kind in WORK and not REMOVE.search(r.quote):
                await KBFitCheckerAgent().run(r,rt)
                if not r.acceptance:
                    r.acceptance=(f"{r.id} · Proposed discovery check: document feasibility, evidence and unresolved decisions for "
                                  if r.fit=="NEEDS_CLARIFICATION" else f"{r.id} · Proposed check: demonstrate the requested outcome for ")+r.quote
        if any(r.reason=='KB_UNAVAILABLE' for r in s.requirements):
            s.warnings.append('KB_UNAVAILABLE · Verify capabilities before approval.')
    async with rt.stage("DeveloperEstimatorAgent"):
        s.tasks=[DeveloperEstimatorAgent().run(r,cfg) for r in s.requirements if r.kind in WORK]
    if baseline:
        async with rt.stage("ScopeDiffAgent",cfg.claude_balanced_model):
            s.baseline=baseline[0]
            s=await ScopeDiffAgent().run(baseline[1],s,rate,rt)
    async with rt.stage("ProposalWriterAgent",cfg.claude_balanced_model):
        return await ProposalWriterAgent().run(s,title,client,rate,rt),chunks
