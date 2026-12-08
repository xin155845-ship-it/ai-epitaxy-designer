import copy
import csv
import io
import json
import zipfile
import xml.etree.ElementTree as ET
import pytest
from backend.app.schemas import Project
from backend.app.physics.core import simulate


@pytest.fixture(scope='module')
def computed():
    p=Project(); p.config.refine_check=False
    return p,simulate(p)


def api():
    from backend.app.ai import reporting
    return reporting


def archive(data):
    return zipfile.ZipFile(io.BytesIO(data))


def test_structure_only_report_does_not_invent_results():
    text=api().report_text(Project())
    assert '仅结构' in text and '未计算' in text
    assert '1.424' not in text


def test_export_preserves_actual_arrays_snapshot_and_editable_docx(computed):
    p,r=computed; before=copy.deepcopy(r)
    z=archive(api().export_report(p,r))
    assert json.loads(z.read('result.json'))==json.loads(json.dumps(before))
    assert json.loads(z.read('project.json'))==p.model_dump(mode='json')
    rows=list(csv.reader(io.StringIO(z.read('bands.csv').decode('utf-8-sig'))))
    assert float(rows[1][0])==r['z_nm'][0]
    assert float(rows[2][1])==r['ec_ev'][1]
    assert len(rows)==len(r['z_nm'])+1
    d=archive(z.read('report.docx')); xml=d.read('word/document.xml')
    root=ET.fromstring(xml); ns={'w':'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
    assert root.findall('.//w:t',ns) and not root.findall('.//w:drawing',ns)
    assert '仿宋_GB2312'.encode() in xml and b'Times New Roman' in xml
    assert b'SEQ' in xml and b'firstLineChars="200"' in xml
    assert b'line="560"' in xml and b'lineRule="exact"' in xml
    assert b'left="1800"' in xml and b'top="1440"' in xml
    assert r==before


def test_stale_and_diagnostic_results_are_refused(computed):
    p,r=computed; changed=p.model_copy(deep=True); changed.structure.layers[1].thickness_nm=9
    with pytest.raises(ValueError,match='过期|快照'): api().export_report(changed,r)
    failed=copy.deepcopy(r);failed['electrostatics']={'mode':'equilibrium_sp','converged':False}
    with pytest.raises(ValueError,match='收敛|诊断'): api().report_text(p,failed)


def test_electron_only_result_has_no_fake_holes_or_transition(computed):
    p,r=computed;r=copy.deepcopy(r);r['holes']=[];r['transition']=None
    text=api().report_text(p,r)
    assert '空穴结果不可用' in text and '跃迁结果不可用' in text
    assert '重空穴近似：' not in text


def test_selected_source_ids_and_pages_preserved_without_file_access(tmp_path):
    from backend.app.ai.sources import SourceChunk
    source=tmp_path/'private.txt';source.write_text('do not include me')
    chunk=SourceChunk('paper-1','论文标题',str(source),7,'selected passage','a'*64)
    z=archive(api().export_report(Project(),explanation='依据[source:paper-1]。',sources=[chunk]))
    manifest=json.loads(z.read('sources.json'))
    assert manifest==[{'id':'paper-1','title':'论文标题','page':7,'digest':'a'*64}]
    assert not any('private' in name for name in z.namelist())
    assert b'do not include me' not in b''.join(z.read(n) for n in z.namelist())
    assert chunk.text=='selected passage'
    assert 'AI解释' in z.read('report.txt').decode()
    with pytest.raises(ValueError,match='来源|source'):api().report_text(Project(),explanation='[source:missing]',sources=[chunk])


def test_history_excludes_arbitrary_secrets_and_replays_actual_snapshot(computed):
    p,r=computed
    h={'event':'adopt','provider_id':'local','model':'chosen-model','profile_name':'研究配置',
       'input_hash':r['input_hash'],'operations':[{'op':'set_layer','id':p.structure.layers[1].id,'thickness_nm':8}],
       'input_snapshot':p.model_dump(mode='json'),'config':{'api_key':'TOP_SECRET'},
       'headers':{'Authorization':'TOP_SECRET'},'unexpected':{'nested':'TOP_SECRET'}}
    z=archive(api().export_report(p,r,history=[h]))
    raw=z.read('history.json');assert b'TOP_SECRET' not in raw
    out=json.loads(raw)[0]
    assert out['provider_id']=='local' and out['model']=='chosen-model'
    assert Project.model_validate(out['input_snapshot'])==p
    assert out['operations']==h['operations']
    repro=json.loads(z.read('reproducibility.json'))
    assert repro['input_hash']==r['input_hash'] and len(repro['result_sha256'])==64
    assert repro['api_replay'] is False


def test_history_nested_operation_secret_is_not_exported():
    z=archive(api().export_report(Project(),history=[{'event':'adopt','operations':[{'op':'set_layer','id':'x','api_key':'SECRET_NESTED'}]}]))
    assert b'SECRET_NESTED' not in z.read('history.json')


def test_project_only_export_is_reproducible_and_has_original_layer_csv():
    p=Project();data=api().export_report(p)
    assert data==api().export_report(p)
    z=archive(data)
    assert 'result.json' not in z.namelist() and 'bands.csv' not in z.namelist()
    assert '48' in z.read('report.txt').decode()
    assert '20' in z.read('layers.csv').decode('utf-8-sig')


def test_real_adoption_history_preserves_proposal_and_exact_resulting_input():
    from backend.app.ai.proposals import compile_proposal,apply_proposal
    from native_app.model import Document
    p=Project();doc=Document(p)
    payload={'title':'Change well','summary':'set thickness','operations':[{'op':'set_layer','layer_id':p.structure.layers[1].id,'changes':{'thickness_nm':9}}],'questions':[],'assumptions':[],'sources':[]}
    compiled=compile_proposal(p,payload,doc.session_id);apply_proposal(doc,compiled)
    h={'event':'adopt','payload':payload,'input_snapshot':doc.project.model_dump(mode='json'),'base_snapshot_key':compiled.base_snapshot_key,'candidate_key':compiled.candidate_key}
    z=archive(api().export_report(doc.project,history=[h]));saved=json.loads(z.read('history.json'))[0]
    assert saved['operations']==payload['operations']
    assert saved['candidate_key']==compiled.candidate_key
    assert Project.model_validate(saved['input_snapshot']).structure.layers[1].thickness_nm==9


def test_research_export_preserves_actual_candidate_inputs_and_summary():
    from backend.app.ai.research import evaluate_plan
    from backend.app.ai.research_types import ResearchPlan
    p=Project();p.config.refine_check=False
    plan=ResearchPlan(variables=[{'key':'well','layer_id':p.structure.layers[1].id,'field':'thickness_nm','lower':7,'upper':9,'unit':'nm'}],objectives=[{'metric':'electron_energy_ev','target':1.5}],max_evaluations=2)
    research=evaluate_plan(p,plan)
    z=archive(api().export_report(p,research=research));out=json.loads(z.read('research.json'))
    assert out['evaluations'][0]['project']==research['evaluations'][0]['project']
    assert out['evaluations'][0]['result']['input_hash']==research['evaluations'][0]['result']['input_hash']
    assert out['summary']==research['summary']
    assert out['final_candidate']==research['final_candidate'] or out['final_candidate']['id']==research['final_candidate']['id']


def test_sp_never_exports_unsupported_hole_or_transition_predictions(computed):
    p,r=computed;p=p.model_copy(deep=True);p.electrostatics.mode='equilibrium_sp'
    from backend.app.fingerprints import physics_key
    r=copy.deepcopy(r);r['input_snapshot']=p.model_dump(mode='json');r['input_hash']=physics_key(p)
    r['electrostatics']={'mode':'equilibrium_sp','converged':True,'occupancy_complete':True}
    r['diagnostics']['self_consistency']={'converged':True}
    assert r['holes'] and r['transition']
    with pytest.raises(ValueError,match='空穴|跃迁'):api().export_report(p,r)


def test_xml_text_is_escaped_and_source_ids_cannot_make_zip_entries():
    p=Project();p.name='<script>&scientific'
    data=api().export_report(p,sources=[{'id':'../../danger','title':'<xml>&x','page':None,'digest':'z'}],explanation='<tag> & [source:../../danger]')
    z=archive(data);d=archive(z.read('report.docx'))
    root=ET.fromstring(d.read('word/document.xml'))
    assert not any('..' in n for n in z.namelist())
    assert '<tag> &' in ''.join(root.itertext())


def test_report_compares_only_successful_actual_research_metrics():
    from backend.app.ai.research_types import ResearchPlan
    p=Project()
    plan=ResearchPlan(variables=[{'key':'well','layer_id':p.structure.layers[1].id,'field':'thickness_nm','lower':7,'upper':9,'unit':'nm'}],objectives=[{'metric':'electron_energy_ev','target':1.5}],max_evaluations=2)
    research={'input_snapshot':p.model_dump(mode='json'),'plan':plan.model_dump(mode='json'),'status':'completed','solver_calls':2,
        'evaluations':[{'id':'one','phase':'screening','status':'success','verified':False,'values':{'well':8},'metrics':{'electron_energy_ev':1.47},'score':.0009},
                       {'id':'two','phase':'screening','status':'failed','verified':False,'values':{'well':9},'metrics':{'electron_energy_ev':99.123}}],
        'pareto_ids':['one'],'final_candidate':None,'summary':{'method':'finite local sampling'},'warnings':['No independently verified final candidate']}
    text=api().report_text(p,research=research)
    assert 'one' in text and '1.47eV' in text
    assert '99.123' not in text
    assert '未独立验证' in text


def test_report_symbol_fonts_and_field_update_format_are_explicit(computed):
    p,r=computed
    doc=archive(archive(api().export_report(p,r)).read('report.docx'))
    ns={'w':api()._W};w='{'+api()._W+'}'
    root=ET.fromstring(doc.read('word/document.xml'))
    symbol_runs=[run for run in root.findall('.//w:r',ns) if (run.find('w:t',ns) is not None and run.find('w:t',ns).text in '=+≤')]
    assert symbol_runs
    for run in symbol_runs:
        fonts=run.find('w:rPr/w:rFonts',ns)
        assert all(fonts.get(w+slot)=='宋体' for slot in ('ascii','hAnsi','eastAsia','cs'))
    instruction=root.find('.//w:instrText',ns)
    assert 'SEQ 表' in instruction.text and 'CHARFORMAT' in instruction.text
    caption=next(p for p in root.findall('./w:body/w:p',ns) if p.find('.//w:instrText',ns) is not None)
    assert caption.find('w:pPr/w:rPr/w:sz',ns).get(w+'val')=='24'
    assert caption.find('w:pPr/w:autoSpaceDN',ns).get(w+'val')=='0'
    assert all(run.find('w:rPr/w:sz',ns).get(w+'val')=='24' for run in caption.findall('w:r',ns))


def test_readable_diagnostics_preserve_original_values_in_archive(computed):
    p,r=computed;z=archive(api().export_report(p,r));text=z.read('report.txt').decode()
    assert '完整诊断保存在复现包result.json中' in text
    assert '数值收敛：否' in text and '边界：通过' in text
    assert '"checks": {' not in text
    assert json.loads(z.read('result.json'))['diagnostics']==json.loads(json.dumps(r['diagnostics']))


def test_adopted_strict_nullable_operation_is_exportable():
    from backend.app.ai.proposals import compile_proposal,proposal_schema
    p=Project()
    properties=proposal_schema()['properties']['operations']['items']['properties']
    op=dict.fromkeys(properties)
    op.update(op='set_layer',layer_id=p.structure.layers[1].id,changes={'thickness_nm':9})
    payload={'title':'Change well','summary':'Set well thickness','operations':[op],'questions':[],'assumptions':[],'sources':[]}
    compiled=compile_proposal(p,payload,'nullable-report')
    assert compiled.candidate_key
    z=archive(api().export_report(p,history=[{'event':'adopt','payload':payload}]))
    saved=json.loads(z.read('history.json'))[0]['operations'][0]
    assert saved['changes']=={'thickness_nm':9}
    assert saved['layer_id']==p.structure.layers[1].id
    assert not {'layer_ids','layer','layers'} & saved.keys()

