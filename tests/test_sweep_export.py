import csv,io,json,zipfile
import numpy as np
import pytest
from PIL import Image
from backend.app.design.search import template
from backend.app.design.band_sweep import run_band_sweep,SweepOptions


def test_collection_contains_exact_arrays_images_and_animation(tmp_path):
    from backend.app.design.sweep_export import export_sweep,load_sweep
    p=template();p.config.refine_check=False
    bundle=run_band_sweep('project',p,SweepOptions(parameter='thickness_nm',layer_indices=[1],start=6,stop=10,points=3))
    path=tmp_path/'bands.zip';export_sweep(bundle,path)
    with zipfile.ZipFile(path) as z:
        saved=json.loads(z.read('sweep.json'));assert saved==json.loads(json.dumps(bundle))
        assert len([n for n in z.namelist() if n.endswith('.png')])==3
        rows=list(csv.DictReader(io.StringIO(z.read('data/frame-0001.csv').decode('utf-8-sig'))))
        assert np.array_equal([float(x['Ec_eV']) for x in rows],bundle['frames'][0]['result']['ec_ev'])
        with Image.open(io.BytesIO(z.read('animation.gif'))) as img:assert img.n_frames==3 and img.size==(960,600)
    assert load_sweep(path)['frames'][1]['input_hash']==bundle['frames'][1]['input_hash']


def test_export_cancellation_keeps_existing_file(tmp_path):
    from backend.app.design.sweep_export import export_sweep
    from backend.app.design.search import Cancelled
    p=template();p.config.refine_check=False;b=run_band_sweep('project',p,SweepOptions(parameter='thickness_nm',layer_indices=[1],start=6,stop=7,points=2))
    dest=tmp_path/'old.zip';dest.write_bytes(b'original')
    with pytest.raises(Cancelled):export_sweep(b,dest,cancel=lambda:True)
    assert dest.read_bytes()==b'original'


def test_import_rejects_mismatched_frame_source(tmp_path):
    from backend.app.design.sweep_export import load_sweep
    p=template();p.config.refine_check=False;b=run_band_sweep('project',p,SweepOptions(parameter='thickness_nm',layer_indices=[1],start=6,stop=7,points=2))
    b['frames'][0]['input_snapshot']['structure']['layers'][1]['thickness_nm']=40
    path=tmp_path/'tampered.json';path.write_text(json.dumps(b),encoding='utf-8')
    with pytest.raises(ValueError):load_sweep(path)


def test_import_rejects_parameter_label_mismatch(tmp_path):
    from backend.app.design.sweep_export import load_sweep
    p=template();p.config.refine_check=False;b=run_band_sweep('project',p,SweepOptions(parameter='thickness_nm',layer_indices=[1],start=6,stop=7,points=2))
    b['frames'][0]['value']=18
    path=tmp_path/'wrong-label.json';path.write_text(json.dumps(b),encoding='utf-8')
    with pytest.raises(ValueError):load_sweep(path)
