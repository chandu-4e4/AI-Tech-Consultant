from datetime import date
from pathlib import Path
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180, pattern=r"^[^\r\n\x00]+$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
Fit = Literal["NATIVE_SETTING","CONFIG_PLUS_MINOR_WORK","CUSTOM_CODE","NEEDS_CLARIFICATION"]
Kind = Literal["FUNCTIONAL","NON_FUNCTIONAL","OBJECTIVE","CONSTRAINT","QUESTION","ASSUMPTION","DEPENDENCY","ACCEPTANCE","EXCLUSION","ADMINISTRATIVE"]

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT.parent/".env", extra="ignore")
    offline_mock_mode: bool = True
    anthropic_api_key: str = ""
    claude_fast_model: str = "claude-haiku-4-5"
    claude_balanced_model: str = "claude-sonnet-4-5"
    task1_base_url: str = "http://localhost:8001"
    sow_db: Path = ROOT/"data/sow.db"
    sow_max_bytes: int = Field(500000, ge=1000, le=5000000)
    sow_chunk_chars: int = Field(6000, ge=200, le=18000)
    sow_overlap: int = Field(400, ge=0)
    sow_tool_pairs: int = Field(12, ge=0, le=60)
    sow_hourly_rate: float | None = Field(None, gt=0, allow_inf_nan=False)
    sow_base_hours: dict[Fit,int] = {"NATIVE_SETTING":2,"CONFIG_PLUS_MINOR_WORK":6,"CUSTOM_CODE":16,"NEEDS_CLARIFICATION":4}
    sow_qa_percent: int = Field(25, ge=1, le=100)
    sow_prices: dict[str,tuple[float,float]] = {}

    @model_validator(mode="after")
    def rules(self) -> "Settings":
        if self.sow_overlap > self.sow_chunk_chars//2 or len(self.sow_base_hours)!=4 or min(self.sow_base_hours.values())<1:
            raise ValueError("Invalid overlap or estimation rules")
        return self

class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

class Meeting(Model):
    meeting_title: Label
    meeting_date: date
    raw_text: str = Field(min_length=5, pattern=r"^[^\x00]+$")
    is_followup: bool = False
    participants: str = Field("",max_length=500)
    recording_reference: str = Field("",max_length=500)
    duration_minutes: int | None = Field(None,gt=0)

Currency = Literal["USD","INR"]

class Project(Model):
    currency: Currency="USD"
    hourly_rate: float | None = Field(None,gt=0,le=100000,allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_currency(self) -> "Project":
        if self.hourly_rate_usd is not None and (self.currency!="USD" or self.hourly_rate is not None):
            raise ValueError("Supply one rate. hourly_rate_usd is only valid for USD.")
        return self
    client_name: Label
    project_title: Label
    hourly_rate_usd: float | None = Field(None,gt=0,le=100000,allow_inf_nan=False)
    meetings: list[Meeting] = Field(default_factory=list,max_length=12)

class Decision(Model):
    reviewer: Label
    confirm: Literal[True]
    comments: str = Field("", max_length=4000)
    executive_summary: str = Field('',max_length=2000)
    category: Literal["WORDING","ESTIMATION","KB_CHECK","OUT_OF_SCOPE"]="WORDING"

class Segment(Model):
    model_config=ConfigDict(str_strip_whitespace=False)
    meeting: str
    start: int
    end: int
    offset: int
    text: str
    speakers: list[str]

class Finding(Model):
    quote: Text
    kind: Kind
    priority: Literal["High","Normal","Low"]="Normal"
    inferred: bool=False
    question: str=""
    dependency: str=""
    acceptance: str=""

class Findings(Model):
    items: list[Finding]=Field(max_length=100)

class Citation(Model):
    title: Text
    url: str
    article_id: str
    chunk_id: str
    snippet: str
    image_captions: list[str]

class Requirement(Finding):
    id: str
    meeting: str
    line: int
    speaker: str
    fit: Fit="NEEDS_CLARIFICATION"
    evidence: list[Citation]=[]
    verification: Literal["VERIFIED","UNVERIFIED"]="UNVERIFIED"
    reason: str="Unverified"

class Task(Model):
    currency: Currency='USD'
    estimated_cost: float | None=None
    id: str
    requirement: str
    description: str
    role: str
    complexity: str
    fit: Fit
    minimum: int
    likely: int
    maximum: int
    testing: int
    dependency: str
    assumption: str
    risk: str

class Change(Model):
    requires_estimation: bool=False
    quoted_hours: int=0
    source_id: str=""
    baseline_id: str=""
    kind: Literal["UNCHANGED","MODIFIED","NEW_IN_SCOPE","OUT_OF_SCOPE_EXTRA_QUOTE","REMOVED"]
    before: str=""
    after: str=""
    delta: int
    additional_cost: float | None
    impact: str

class Scope(Model):
    hourly_rate: float | None=None
    currency: Currency="USD"
    discovery_hours: int=0
    implementation_hours: int=0
    budget_note: str=""
    questions: list[str]=[]
    requirements: list[Requirement]=[]
    tasks: list[Task]=[]
    changes: list[Change]=[]
    warnings: list[str]=[]
    summary: str=""
    minimum: int=0
    likely: int=0
    maximum: int=0
    savings: int=0
    gross_additional_hours: int=0
    removed_hours: int=0
    net_change_hours: int=0
    gross_additional_cost: float | None=None
    removed_cost: float | None=None
    net_change_cost: float | None=None
    additional: int=0
    cost: float | None=None
    additional_cost: float | None=None
    notes: list[str]=[]
    mode: str=""
    baseline: int | None=None
    proposal: str=""

class Trace(Model):
    agent: str
    model: str
    status: str="RUNNING"
    version: str="v1"
    latency_ms: int=0
    input_tokens: int=0
    output_tokens: int=0
    usd: float | None=0
    attempts: int=0
    detail: str=""
