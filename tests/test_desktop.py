import sys
from pathlib import Path
from backend.app.runtime import resource_root, user_data_dir

def test_source_resources_stay_in_project(monkeypatch):
    monkeypatch.delattr(sys,'frozen',raising=False)
    assert (resource_root()/'data/materials/gaas_algaas_300k.json').exists()

def test_frozen_data_is_separate_from_install(monkeypatch):
    monkeypatch.setattr(sys,'frozen',True,raising=False)
    monkeypatch.setenv('LOCALAPPDATA','D:/isolated-user-data')
    monkeypatch.delenv('EPITAXY_DATA_DIR',raising=False)
    assert user_data_dir()==Path('D:/isolated-user-data')/'AI Epitaxy Designer'
    assert user_data_dir()!=resource_root()

def test_data_override_for_isolated_acceptance(monkeypatch):
    monkeypatch.setenv('EPITAXY_DATA_DIR','D:/isolated-acceptance')
    assert user_data_dir()==Path('D:/isolated-acceptance')
