import copy
import zipfile

import pytest

from backend.app.figures.assets import make_asset
from backend.app.figures.assets import asset_from_result
from backend.app.figures.contracts import FigureProject, PlotSeries, PlotSpec
from backend.app.physics.core import simulate
from backend.app.schemas import Project
from backend.app.storage.portable_workspace import PortableWorkspace, check_result, write_workspace
from native_app.window import MainWindow, create_app
from native_app.portable_workspace import figure_relation


def test_result_snapshot_cannot_claim_other_physics():
    project = Project()
    result = copy.deepcopy(simulate(project))
    result['input_snapshot']['structure']['layers'][1]['thickness_nm'] += 1.
    with pytest.raises(ValueError):
        check_result(project, result)


def test_figure_render_failure_preserves_document_and_dirty_history(tmp_path, monkeypatch):
    monkeypatch.setenv('EPITAXY_DATA_DIR', str(tmp_path/'data'))
    asset = make_asset(name='独立测量', source_kind='measured', conditions={},
                       columns=[dict(key='x', unit='nm'), dict(key='y', unit='eV')],
                       values={'x':[-1,1], 'y':[0,1]})
    spec = PlotSpec(x_scale='log', series=[PlotSeries(data_id=asset.id,x='x',y='y')])
    incoming = PortableWorkspace(Project(name='另一个结构'),
                                 figure=FigureProject(name='不能渲染的图',spec=spec,assets=[asset]))
    target = tmp_path/'incoming.epiwork.zip'
    write_workspace(target,incoming)
    app = create_app()
    owner = MainWindow(recovery_prompt=False)
    try:
        original = owner.doc
        original.edit_layer(1,thickness_nm=9.)
        owner.refresh()
        prompts = []
        monkeypatch.setattr(owner,'confirm_leave',lambda: prompts.append(True) or True)
        with pytest.raises(ValueError,match='对数横轴'):
            owner.open_project_path(target)
        assert owner.doc is original and owner.doc.dirty and original.past
        assert owner.layers.item(1,2).text()=='9'
        assert not prompts and not owner.figure_windows
    finally:
        owner.force_close=True
        owner.close()
        app.processEvents()


def test_mixed_figure_uses_referenced_asset_origins():
    project=Project()
    local=asset_from_result(project,simulate(project),['ec_ev'])[0]
    other=Project()
    foreign=asset_from_result(other,simulate(other),['ec_ev'])[0]
    assets={a.id:a for a in (local,foreign)}
    def relation(*items):
        spec=PlotSpec(series=[PlotSeries(data_id=a.id,x='z_nm',y='ec_ev') for a in items])
        return figure_relation(project,spec,assets)
    assert relation(foreign)=='独立图表'
    assert relation(local)=='当前结构'
    assert relation(local,foreign)=='混合来源'


def test_compressed_member_is_rejected_before_member_read(tmp_path,monkeypatch):
    from backend.app.storage import portable_workspace as storage
    # Lower the member limit to exercise a compressible payload without large allocation.
    monkeypatch.setitem(storage.LIMITS,'input.json',256)
    path=tmp_path/'limit.epiwork.zip'
    with zipfile.ZipFile(path,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('manifest.json','{}')
        archive.writestr('input.json',' '*1024)
    def no_read(*args,**kwargs):
        pytest.fail('不应读取过大的解压成员')
    monkeypatch.setattr(zipfile.ZipFile,'read',no_read)
    with pytest.raises(ValueError,match='成员过大'):
        storage.read_workspace(path)


def test_external_potential_and_invalid_wavelength():
    from backend.app.design.band_sweep import run_band_sweep,SweepOptions
    project=Project()
    scan=run_band_sweep('project',project,SweepOptions(parameter='donors_cm3',layer_indices=[1],
                        points=2,start=0.,stop=1e16,electrostatic_mode='external_potential'))
    from backend.app.storage.portable_workspace import validate
    validate(PortableWorkspace(project,sweep=scan))
    frame=scan['frames'][1]
    assert frame['status']=='succeeded' and frame['result']['transition']
    frame['result']['transition']['wavelength_nm']*=1.5
    with pytest.raises(ValueError,match='真空波长'):
        validate(PortableWorkspace(project,sweep=scan))
