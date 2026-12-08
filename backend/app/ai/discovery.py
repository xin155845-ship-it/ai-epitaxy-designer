"""Explicit, single-origin metadata discovery. This never performs inference."""
import json
from datetime import datetime, timezone
import httpx
from pydantic import Field
from backend.app.performance.contracts import Contract
from .providers import AIClient, _cancelled


class ModelDiscoveryResult(Contract):
    model_ids: list[str] = Field(default_factory=list, max_length=1000)
    status: str
    message: str
    truncated: bool = False
    tested_at: str = Field(default_factory=lambda:datetime.now(timezone.utc).isoformat())
    request_kind: str = 'model_discovery'


def discover_models(config,cancel=None,*,key='',transport=None,store=None):
    if _cancelled(cancel):return ModelDiscoveryResult(status='cancelled',message='模型查询已取消')
    client=AIClient(store,transport=transport,key_getter=(store.get_secret if store else lambda _:key))
    _,headers,_=client._request(config,'',{},None,())
    try:
        with httpx.Client(transport=transport,proxy=config.proxy,trust_env=False,follow_redirects=False,timeout=min(config.timeout_seconds,30)) as http:
            with http.stream('GET',config.base_url+'/models',headers=headers) as response:
                if response.status_code in (401,403):return ModelDiscoveryResult(status='authentication_failed',message='无模型列表权限或认证未通过，可保留手填模型后测试连接')
                if response.status_code==429:return ModelDiscoveryResult(status='rate_limited',message='模型查询限流，请稍后再试或手填模型')
                if response.status_code!=200:return ModelDiscoveryResult(status='unavailable',message='服务未提供模型列表，请手填模型并显式测试连接')
                data=bytearray()
                for chunk in response.iter_bytes():
                    if _cancelled(cancel):return ModelDiscoveryResult(status='cancelled',message='模型查询已取消')
                    data.extend(chunk)
                    if len(data)>1_000_000:raise ValueError()
        payload=json.loads(data);rows=payload.get('models',[]) if config.protocol=='gemini' else payload.get('data',[])
        if not isinstance(rows,list) or len(rows)>10000:raise ValueError()
        ids=[]
        for row in rows:
            if not isinstance(row,dict):raise ValueError()
            if config.protocol=='gemini':
                if 'generateContent' not in row.get('supportedGenerationMethods',[]):continue
                model=row.get('name','').removeprefix('models/')
            else:model=row.get('id','')
            if isinstance(model,str) and model and len(model)<=200 and model not in ids:ids.append(model)
        return ModelDiscoveryResult(model_ids=ids[:1000],status='success' if ids else 'empty',
             message='模型列表不代表结构化、图像或工具能力已验证；可编辑模型名称',
             truncated=bool(payload.get('has_more') or payload.get('nextPageToken') or len(ids)>1000))
    except (httpx.HTTPError,ValueError,TypeError,AttributeError):
        return ModelDiscoveryResult(status='unavailable',message='模型查询未完成，可手填模型；服务端原文未保存')
