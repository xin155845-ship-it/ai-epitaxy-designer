import json
import zipfile
from pathlib import Path
import numpy as np
import pytest
from backend.app.design.band_sweep import SweepOptions,run_band_sweep
from backend.app.design.sweep_compare import compare_bands,publication_asset
from backend.app.design.sweep_grid import SweepGrid
from backend.app.physics.core import simulate
from backend.app.schemas import Project
from backend.app.fingerprints import physics_key


def fixture():
    project=Project()
    project.config.dz_nm=.3;project.config.states=2;project.config.refine_check=False
    x=SweepOptions(parameter='thickness_nm',layer_indices=[1],start=6,stop=10,points=5)
    y=SweepOptions(parameter='al_fraction',layer_indices=[0,2],start=.1,stop=.3,points=5)
    return project,x,y


def test_5x5_matches_25_independent_inputs_and_archive_continuation(tmp_path):
    project,x,y=fixture()
    grid=SweepGrid(tmp_path/'chunks','project',project,x,y)
    grid.compute(cancel=lambda:len(grid.records)==7)
    assert len(grid.records)==7
    grid.selected=3;path=tmp_path/'demo.epigrid.zip';grid.save(path)
    loaded=SweepGrid.load(path,tmp_path/'restored')
    assert loaded.selected==3
    visits=[];loaded.compute(on_cell=lambda i,r:visits.append(i))
    assert visits==list(range(7,25))
    for row,fraction in enumerate(np.linspace(.1,.3,5)):
        for col,width in enumerate(np.linspace(6,10,5)):
            p=project.model_copy(deep=True)
            p.structure.layers[1].thickness_nm=float(width)
            for i in [0,2]:p.structure.layers[i].al_fraction=float(fraction)
            expected=simulate(p)
            actual=loaded.frame(row*5+col)
            assert actual['status']=='succeeded' and actual['input_hash']==physics_key(p)
            np.testing.assert_allclose(actual['result']['ec_ev'],expected['ec_ev'])
            assert actual['result']['electrons'][0]['energy_ev']==pytest.approx(expected['electrons'][0]['energy_ev'])
    assert project.structure.layers[1].thickness_nm==8
    saved=tmp_path/'complete.epigrid.zip';loaded.save(saved)
    with zipfile.ZipFile(saved) as z:
        assert len(z.namelist())==26
    assert SweepGrid.load(saved,tmp_path/'again').frame(24)['input_hash']==loaded.frame(24)['input_hash']


def test_grid_missing_failed_and_tampered_data(tmp_path):
    p,x,y=fixture();x=x.model_copy(update={'start':.1,'points':2});y=y.model_copy(update={'points':2})
    grid=SweepGrid(tmp_path/'chunks','project',p,x,y);grid.compute()
    assert grid.frame(0)['status']=='failed' and grid.frame(1)['status']=='succeeded'
    calls=[];grid.compute(on_cell=lambda i,r:calls.append(i));assert calls==[0,2]
    with pytest.raises(ValueError,match='尚未计算'):grid.frame(4)
    path=tmp_path/'grid.zip';grid.save(path)
    invalid=tmp_path/'invalid.zip'
    with zipfile.ZipFile(path) as z, zipfile.ZipFile(invalid,'w') as out:
        for name in z.namelist():
            raw=z.read(name)
            if name=='grid.json':
                manifest=json.loads(raw);manifest['records']['1']['electron_ev']=123;raw=json.dumps(manifest)
            out.writestr(name,raw)
    with pytest.raises(ValueError,match='指标'):SweepGrid.load(invalid,tmp_path/'bad')


def test_resume_retries_only_failed_and_missing_and_refuses_mismatched_source(monkeypatch):
    from backend.app.design import band_sweep
    p,x,y=fixture()
    real=band_sweep.simulate;calls=[]
    def solver(point,**kw):
        calls.append(point.structure.layers[1].thickness_nm)
        if len(calls)==2:raise RuntimeError('temporary failure')
        return real(point,**kw)
    monkeypatch.setattr(band_sweep,'simulate',solver)
    completed=[]
    partial=run_band_sweep('project',p,x,cancel=lambda:len(completed)==3,on_frame=lambda frame:completed.append(frame['index']))
    assert [f['status'] for f in partial['frames']]==['succeeded','failed','succeeded']
    full=run_band_sweep('project',p,x,resume=partial)
    assert calls==[6,7,8,7,9,10]
    assert all(f['status']=='succeeded' for f in full['frames'])
    assert partial['frames'][1]['status']=='failed'
    p.name='edited'
    with pytest.raises(ValueError,match='改变'):run_band_sweep('project',p,x,resume=partial)


def test_comparison_and_provenance_with_nonmatching_meshes():
    p,x,y=fixture();sweep=run_band_sweep('project',p,x);a,b=sweep['frames'][0],sweep['frames'][-1]
    for anchor in ('left','center','right'):
        z,de,dv=compare_bands(b,a,anchor)
        assert len(z)==len(de)==len(dv)
        assert (z[-1]-z[0])<=46.0001
        assert np.max(np.abs(de))>0.001
    assert any('基准input_hash='+a['input_hash']==entry for entry in publication_asset(sweep,4,'difference',0).provenance)
    assert len(publication_asset(sweep,0,'trend').values['e1_ev'])==5
    b['result']['energy_reference']='different'
    with pytest.raises(ValueError,match='参考'):compare_bands(b,a)


def test_native_grid_cell_and_publication_routes(tmp_path,monkeypatch):
    import time
    from native_app.window import create_app,MainWindow
    from native_app.dialogs.sweep_grid import SweepGridDialog
    monkeypatch.setenv('EPITAXY_DATA_DIR',str(tmp_path));app=create_app();owner=MainWindow(recovery_prompt=False)
    try:
        p,x,y=fixture();dialog=owner.scan_dialog();dialog.select_layers([1])
        dialog.restore_bundle(run_band_sweep('project',p,x),4)
        dialog.pin_frame();dialog.slider.setValue(1);dialog.compare_mode.setCurrentIndex(2)
        assert '基准第5帧' in dialog.frame_label.text()
        for kind in ('frame','difference','trend'):
            fig=dialog.send_to_figure(kind)
            assert fig and fig.sweep_source_hash==dialog.bundle['source_hash']
            assert fig.spec.title and len(fig.assets)==1
        grid=dialog.open_grid();grid.x_points.setValue(2);grid.y_points.setValue(2);grid.start()
        end=time.monotonic()+20
        while grid._work and time.monotonic()<end:app.processEvents();time.sleep(.005)
        assert not grid._work and len(grid.grid.records)==4
        grid.table.setCurrentCell(1,1)
        assert grid.grid.selected==3 and len(grid.ec.getData()[0])>1
        context=grid.selected_band_provider()
        assert context()['analysis_region']['key']=='bands'
        assert context()['input']==__import__('backend.app.performance.region_context',fromlist=['project_input']).project_input(grid.grid.frame(3)['input_snapshot'])
        grid.table.setCurrentCell(0,0)
        with pytest.raises(ValueError,match='切换'):context()
        grid.table.setCurrentCell(1,1)
        path=tmp_path/'demo.epigrid.zip';grid.grid.save(path)
        revived=SweepGridDialog.from_archive(owner,path);assert revived.table.currentRow()==1 and revived.table.currentColumn()==1
        assert len(revived.ec.getData()[0])>1
        revived.close();grid.close();dialog.close()
    finally:owner.force_close=True;owner.close();app.processEvents()
