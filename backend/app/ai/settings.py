"""Validated provider profiles and atomic, secret-free portable settings."""
import ipaddress
import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4
from pydantic import BaseModel, ConfigDict, Field, field_validator
from backend.app.runtime import user_data_dir
from .credentials import WindowsVault


def validate_url(value: str) -> str:
    parsed = urlsplit(value)
    if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError('URL must have a host and no credentials, query or fragment')
    local = parsed.hostname.lower() == 'localhost'
    try:
        local = local or ipaddress.ip_address(parsed.hostname).is_loopback
    except ValueError:
        pass
    if parsed.scheme != 'https' and not (parsed.scheme == 'http' and local):
        raise ValueError('HTTPS required except explicit loopback HTTP')
    try:
        parsed.port
    except ValueError:
        raise ValueError('Invalid URL port') from None
    return value.rstrip('/')


class ProviderConfig(BaseModel):
    model_config = ConfigDict(extra='forbid', validate_assignment=True, allow_inf_nan=False)
    id: str = Field(default_factory=lambda: str(uuid4()), min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=100)
    protocol: Literal['responses','chat','anthropic','gemini'] = 'chat'
    base_url: str
    model: str = Field(min_length=1, max_length=200, pattern=r'^[a-zA-Z0-9_./:@+-]+$')
    auth_kind: Literal['bearer','api-key','x-api-key','none','gemini'] = 'bearer'
    output_mode: Literal['json_schema','json_object','text'] = 'json_schema'
    vision: bool = False
    timeout_seconds: float = Field(default=60, ge=1, le=600)
    connect_timeout_seconds: float = Field(default=10, ge=0.1, le=60)
    read_timeout_seconds: float = Field(default=60, ge=0.1, le=600)
    max_output_tokens: int = Field(default=4096, ge=1, le=100000)
    max_retries: int = Field(default=0, ge=0, le=2)
    extra_headers: dict[str,str] = Field(default_factory=dict, repr=False)
    proxy: str | None = None
    input_token_price: float | None = Field(default=None, ge=0)
    output_token_price: float | None = Field(default=None, ge=0)

    @field_validator('base_url')
    @classmethod
    def safe_url(cls, value):
        return validate_url(value)

    @field_validator('proxy')
    @classmethod
    def safe_proxy(cls, value):
        return validate_url(value) if value else None

    @field_validator('extra_headers')
    @classmethod
    def safe_headers(cls, value):
        if len(value)>32:
            raise ValueError('Too many headers')
        for key, content in value.items():
            import re
            if not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+",key) or not content.isascii() or len(key)>100 or len(content)>8192 or any(ord(c)<32 or ord(c)==127 for c in content):
                raise ValueError('Invalid custom header')
            if key.lower() in {'host','content-length','connection','transfer-encoding','authorization','x-api-key','x-goog-api-key','api-key'}:
                raise ValueError('Use dedicated authentication fields')
        return value


def provider_presets() -> list[ProviderConfig]:
    """Editable protocol presets; capability is model-dependent, tools unsupported."""
    return [ProviderConfig(name=n,protocol=p,base_url=u,model=m,auth_kind=a,output_mode=o,vision=v) for n,p,u,m,a,o,v in [
        ('OpenAI','responses','https://api.openai.com/v1','gpt-4.1-mini','bearer','json_schema',True),
        ('DeepSeek','chat','https://api.deepseek.com/v1','deepseek-chat','bearer','json_object',False),
        ('Qwen','chat','https://dashscope.aliyuncs.com/compatible-mode/v1','qwen-plus','bearer','json_object',False),
        ('Claude','anthropic','https://api.anthropic.com/v1','claude-sonnet-4-5','x-api-key','json_schema',True),
        ('Gemini','gemini','https://generativelanguage.googleapis.com/v1beta','gemini-2.5-flash','gemini','json_schema',True),
        ('Ollama','chat','http://127.0.0.1:11434/v1','llama3.2','none','json_object',False),
        ('Custom','chat','https://example.invalid/v1','model','bearer','text',False),
    ]]


class AISettingsStore:
    def __init__(self, path=None, vault=None):
        self.path = Path(path) if path is not None else user_data_dir()/'ai'/'settings.json'
        self.vault = vault if vault is not None else WindowsVault()
        self.profiles: list[ProviderConfig] = []
        self.role_defaults: dict[str,str] = {}
        self.usage_history: list[dict] = []
        self.budgets: dict = {}
        self.usage_totals: dict = {'calls':0,'estimated_cost':0.0}
        self.attempt_totals: dict = {'calls':0,'reserved_cost':0.0,'unknown_cost_attempts':0,'unpriced_attempts':0}
        self._attempt_lock=threading.RLock()
        self._secrets: dict[str,str] = {}
        self._secret_origins: dict[str,str] = {}
        self._header_origins: dict[str,str] = {}
        self.load()

    def load(self):
        if not self.path.exists():
            return self
        if self.path.stat().st_size>4_000_000:
            raise ValueError('Settings size limit exceeded')
        payload=json.loads(self.path.read_text(encoding='utf-8'))
        self.profiles=[]
        for row in payload.get('profiles',[]):
            row=dict(row)
            protected=row.pop('protected_headers',None)
            row['extra_headers']=json.loads(self.vault.unprotect(protected)) if protected else {}
            self.profiles.append(ProviderConfig.model_validate(row))
        self.role_defaults=payload.get('role_defaults',{})
        self.usage_history=payload.get('usage_history',[])[-500:]
        self.budgets=payload.get('budgets',{})
        self.usage_totals=payload.get('usage_totals',{'calls':len(self.usage_history),'estimated_cost':sum(float(r.get('estimated_cost') or 0) for r in self.usage_history)})
        self.attempt_totals=payload.get('attempt_totals',{'calls':self.usage_totals['calls'],'reserved_cost':self.usage_totals['estimated_cost'],'unknown_cost_attempts':0,'unpriced_attempts':0})
        self._secrets=payload.get('protected_secrets',{})
        self._secret_origins=payload.get('secret_origins',{})
        self._header_origins=payload.get('header_origins',{})
        return self

    def set_secret(self, provider_id: str, secret: str):
        profile=next((p for p in self.profiles if p.id==provider_id),None)
        if profile is None:
            raise ValueError('Save profile before its credential')
        if secret:
            self._secrets[provider_id]=self.vault.protect(secret)
            self._secret_origins[provider_id]=profile.base_url
        else:
            self._secrets.pop(provider_id,None)
            self._secret_origins.pop(provider_id,None)

    def get_secret(self, provider_id: str) -> str:
        profile=next((p for p in self.profiles if p.id==provider_id),None)
        if profile is None or self._secret_origins.get(provider_id)!=profile.base_url:
            return ''
        value=self._secrets.get(provider_id)
        return self.vault.unprotect(value) if value else ''

    def export_config(self) -> dict:
        return {'version':1,'profiles':[p.model_dump(exclude={'extra_headers'}) for p in self.profiles], 'role_defaults':dict(self.role_defaults),'budgets':dict(self.budgets)}

    def headers_for(self, profile: ProviderConfig) -> dict[str,str]:
        if profile.extra_headers and self._header_origins.get(profile.id,profile.base_url)!=profile.base_url:
            raise ValueError('Custom headers must be re-entered for changed endpoint')
        return dict(profile.extra_headers)

    def save(self):
        payload=self.export_config()
        payload['profiles']=[]
        for p in self.profiles:
            row=p.model_dump(exclude={'extra_headers'})
            if p.extra_headers:
                self.headers_for(p)
                self._header_origins[p.id]=p.base_url
                row['protected_headers']=self.vault.protect(json.dumps(p.extra_headers))
            else:
                self._header_origins.pop(p.id,None)
            payload['profiles'].append(row)
        payload.update(protected_secrets=self._secrets,secret_origins=self._secret_origins,header_origins=self._header_origins,usage_history=self.usage_history[-500:],usage_totals=self.usage_totals,attempt_totals=self.attempt_totals)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        fd,name=tempfile.mkstemp(prefix='ai-settings-',suffix='.tmp',dir=self.path.parent)
        try:
            with os.fdopen(fd,'w',encoding='utf-8') as stream:
                json.dump(payload,stream,ensure_ascii=False,allow_nan=False)
                stream.flush(); os.fsync(stream.fileno())
            os.replace(name,self.path)
        finally:
            if os.path.exists(name):
                os.unlink(name)

    def reserve_attempt(self, provider_id, model, estimated_reservation=None):
        """Persist a debit before the HTTP send; crashes leave an unknown-cost debit."""
        from datetime import datetime, timezone
        with self._attempt_lock:
            baseline=max(self.attempt_totals.get('calls',0),self.usage_totals.get('calls',0),len(self.usage_history))
            limit=self.budgets.get('max_calls')
            if limit is not None and baseline>=int(limit):
                raise ValueError('Configured call budget reached')
            cost_limit=self.budgets.get('max_estimated_cost')
            if cost_limit is not None:
                if estimated_reservation is None or self.attempt_totals.get('unpriced_attempts',0):
                    raise ValueError('Cannot enforce cost budget with unknown unpriced attempts')
                spent=max(float(self.attempt_totals.get('reserved_cost',0)),float(self.usage_totals.get('estimated_cost',0)))
                if spent+estimated_reservation>float(cost_limit):
                    raise ValueError('Configured estimated cost budget reached')
            attempt_id=str(uuid4())
            self.attempt_totals['calls']=baseline+1
            self.attempt_totals['reserved_cost']=float(self.attempt_totals.get('reserved_cost',0))+float(estimated_reservation or 0)
            self.attempt_totals['unknown_cost_attempts']=self.attempt_totals.get('unknown_cost_attempts',0)+1
            if estimated_reservation is None:
                self.attempt_totals['unpriced_attempts']=self.attempt_totals.get('unpriced_attempts',0)+1
            self.usage_history.append({'attempt_id':attempt_id,'provider_id':provider_id,'model':model,'status':'in_progress','timestamp':datetime.now(timezone.utc).isoformat(),'input_tokens':None,'output_tokens':None,'estimated_cost':None,'reserved_cost':estimated_reservation})
            self.usage_history=self.usage_history[-500:]
            self.save()
            return attempt_id

    def finish_attempt(self, attempt_id, status):
        with self._attempt_lock:
            for row in self.usage_history:
                if row.get('attempt_id')==attempt_id:
                    row['status']=status
                    break
            self.save()

    def record_usage(self, record: dict, *, attempt_id=None):
        # Never persist prompts, images, headers or provider diagnostics.
        allowed={'provider_id','model','input_tokens','output_tokens','estimated_cost','timestamp','status'}
        successful=sum(1 for row in self.usage_history if row.get('status')=='success')
        self.usage_totals['calls']=max(self.usage_totals.get('calls',0),successful)+1
        previous=max(float(self.usage_totals.get('estimated_cost',0)),sum(float(r.get('estimated_cost') or 0) for r in self.usage_history))
        self.usage_totals['estimated_cost']=previous+float(record.get('estimated_cost') or 0)
        clean={k:v for k,v in record.items() if k in allowed}
        if attempt_id is None:
            self.usage_history.append(clean)
        else:
            row=next((r for r in self.usage_history if r.get('attempt_id')==attempt_id),None)
            if row is not None:
                reservation=row.get('reserved_cost')
                known=record.get('estimated_cost')
                if known is not None:
                    self.attempt_totals['reserved_cost']=max(0,float(self.attempt_totals.get('reserved_cost',0))-float(reservation or 0)+float(known))
                    self.attempt_totals['unknown_cost_attempts']=max(0,self.attempt_totals.get('unknown_cost_attempts',0)-1)
                    if reservation is None:
                        self.attempt_totals['unpriced_attempts']=max(0,self.attempt_totals.get('unpriced_attempts',0)-1)
                row.update(clean)
        self.usage_history=self.usage_history[-500:]
        self.save()
