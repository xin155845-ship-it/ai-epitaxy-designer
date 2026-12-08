import runpy
from pathlib import Path
from uuid import uuid4


def test_json_schema_boolean_additional_properties(monkeypatch):
    source=Path(__file__).resolve().parents[1]/'scripts/generate_schema.py'
    tmp_path=source.parents[1]/'work/test-runs'/str(uuid4())
    (tmp_path/'frontend/src').mkdir(parents=True)
    (tmp_path/'docs').mkdir()
    monkeypatch.chdir(tmp_path)
    module=runpy.run_path(str(source))
    assert module['ts']({'type':'object','additionalProperties':True})=='Record<string, unknown>'
    assert module['ts']({'type':'object','additionalProperties':False})=='Record<string, never>'
    assert (tmp_path/'docs/project.schema.json').is_file()
