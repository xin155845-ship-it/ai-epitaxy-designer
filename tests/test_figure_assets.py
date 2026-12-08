import json
import zipfile
import pytest
from pydantic import ValidationError
from backend.app.figures.contracts import DataAsset,Column,PlotSpec,PlotSeries,FigureProject
from backend.app.figures.assets import make_asset,asset_from_result
from backend.app.figures.project_io import save_figure_project,load_figure_project
from backend.app.design.search import template
from backend.app.physics.core import simulate


def asset():
    return make_asset(name='真实测试数据',source_kind='measured',columns=[Column(key='x',unit='nm'),Column(key='y',unit='eV')],
                      values={'x':[0,1,2],'y':[1,None,3]},conditions={},provenance=['test data; not a device claim'])


def test_immutable_hash_null_and_exact_project_roundtrip(tmp_path):
    a=asset();spec=PlotSpec(series=[PlotSeries(data_id=a.id,x='x',y='y')]);project=FigureProject(name='test',spec=spec,assets=[a])
    path=tmp_path/'figure.epifig.zip';save_figure_project(project,path)
    restored=load_figure_project(path)
    assert restored==project and restored.assets[0].content_hash==a.content_hash
    with pytest.raises(ValidationError):DataAsset.model_validate(a.model_dump()|{'values':{'x':[0,1],'y':[1,2]}})
    with pytest.raises(ValidationError):DataAsset.model_validate(a.model_dump()|{'id':'../outside'})
    with pytest.raises(ValidationError):DataAsset.model_validate(a.model_dump()|{'id':'f'*64})
    with pytest.raises(ValueError):make_asset(name='bad',source_kind='measured',columns=a.columns,values={'x':[0,1,2],'y':[1,float('inf'),3]},conditions={})
    with pytest.raises(ValidationError):make_asset(name='bad',source_kind='measured',columns=a.columns,values={'x':[0,1,2],'y':[1,2]},conditions={})
    with zipfile.ZipFile(path,'w') as z:z.writestr('../figure.json','{}')
    with pytest.raises(ValueError):load_figure_project(path)


def test_real_solver_asset_rejects_unconverged_and_uses_band_geometry():
    p=template();r=simulate(p)
    assets=asset_from_result(p,r,['ec_ev','ev_ev'])
    assert assets[0].source_kind=='simulation' and assets[0].values['ec_ev']==tuple(r['ec_ev'])
    bad=dict(r,electrostatics={'mode':'equilibrium_sp','converged':False})
    with pytest.raises(ValueError):asset_from_result(p,bad,['ec_ev'])
