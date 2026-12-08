"""Versioned, editable official endpoints. API keys never identify a provider."""
from copy import deepcopy
import json
from pydantic import Field
from backend.app.performance.contracts import Contract
from backend.app.runtime import resource_root
from .settings import ProviderConfig, provider_presets


class ProviderPreset(Contract):
    preset_id: str
    version: int = 1
    provider: str
    region: str
    config: ProviderConfig
    docs_url: str
    verified_at: str
    requires_endpoint: bool = False


class CapabilityRecord(Contract):
    profile_id: str
    model: str
    config_fingerprint: str
    tested_at: str | None = None
    declared: list[str] = Field(default_factory=list)
    observed: list[str] = Field(default_factory=list)
    unknown: list[str] = Field(default_factory=list)


def load_presets():
    data=json.loads((resource_root()/'data/ai/provider-presets.json').read_text(encoding='utf-8'))
    templates={p.name:p for p in provider_presets()}
    result=[]
    for row in data:
        row=dict(row);name=row.pop('template');overrides=row.pop('overrides',{})
        config=ProviderConfig.model_validate(templates[name].model_dump()|overrides)
        result.append(ProviderPreset(config=config,**row))
    return result


def create_profile(store,preset_id,key,*,region=None,model_id=None,base_url=None):
    preset=next((p for p in load_presets() if p.preset_id==preset_id),None)
    if preset is None:raise ValueError('未知服务商预设')
    if region is not None and region!=preset.region:raise ValueError('地域必须与预设一致，请重新选择对应地区')
    if base_url and not preset.requires_endpoint and base_url.rstrip('/')!=preset.config.base_url:raise ValueError('官方预设地址固定；其他网关请使用自定义连接')
    if preset.requires_endpoint and (not base_url or not model_id):raise ValueError('自定义连接必须填写服务地址和模型；Azure还需使用高级配置填写部署地址及认证头')
    if preset.config.auth_kind!='none' and not key.strip():raise ValueError('请填写此服务商的API Key')
    row=preset.config.model_dump(exclude={'id'})
    if model_id:row['model']=model_id.strip()
    if base_url:row['base_url']=base_url.strip()
    config=ProviderConfig(**row)
    state=deepcopy((store.profiles,store.role_defaults,store._secrets,store._secret_origins))
    try:
        store.profiles.append(config);store.set_secret(config.id,key.strip())
        for role in ('structure','explain','research','plot','performance'):
            store.role_defaults.setdefault(role,config.id)
        store.save()
    except Exception:
        store.profiles,store.role_defaults,store._secrets,store._secret_origins=state
        raise ValueError('配置保存失败，原有连接已保留') from None
    return config
