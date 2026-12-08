import json
import pytest
from backend.app.ai.presets import load_presets, create_profile
from backend.app.ai.settings import AISettingsStore


class Vault:
    def protect(self,s):return s.encode().hex()
    def unprotect(self,s):return bytes.fromhex(s).decode()


def test_key_only_profile_keeps_existing_roles_and_secrets(tmp_path):
    store=AISettingsStore(tmp_path/'settings.json',vault=Vault())
    config=create_profile(store,'deepseek-official','private-api-key')
    assert config.model=='deepseek-chat' and config.base_url=='https://api.deepseek.com/v1'
    assert store.get_secret(config.id)=='private-api-key'
    assert store.role_defaults['structure']==config.id
    assert 'private-api-key' not in json.dumps(store.export_config())
    second=create_profile(store,'qwen-singapore','other-key')
    assert 'dashscope-intl' in second.base_url and store.role_defaults['structure']==config.id
    second.base_url='https://dashscope.aliyuncs.com/compatible-mode/v1'
    assert store.get_secret(second.id)==''
    assert len(load_presets())>=8


def test_custom_requires_explicit_endpoint_and_model(tmp_path):
    store=AISettingsStore(tmp_path/'settings.json',vault=Vault())
    with pytest.raises(ValueError):create_profile(store,'custom','key')
    assert not store.profiles
    cfg=create_profile(store,'custom','key',base_url='https://custom.test/v1',model_id='model')
    assert cfg.base_url=='https://custom.test/v1'
