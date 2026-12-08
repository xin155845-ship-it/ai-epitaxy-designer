import pytest
from backend.app.figures.assets import make_asset
from backend.app.figures.contracts import Column,PlotSpec,PlotSeries
from backend.app.figures.render import render_figure,export_figure


def test_ai_plot_grid_false_really_disables_grid():
    a=make_asset(name='test',source_kind='simulation',columns=[Column(key='x',unit='nm'),Column(key='y',unit='eV')],values={'x':[0,1],'y':[1,2]},conditions={})
    spec=PlotSpec(grid=False,series=[PlotSeries(data_id=a.id,x='x',y='y')])
    f=render_figure(spec,{a.id:a})
    assert not any(line.get_visible() for line in [*f.axes[0].get_xgridlines(),*f.axes[0].get_ygridlines()])


def test_real_arrays_gaps_vector_text_and_log_rejection(tmp_path):
    a=make_asset(name='physical',source_kind='measured',columns=[Column(key='x',unit='nm'),Column(key='y',unit='eV')],values={'x':[0,1,2],'y':[1,None,-2]},conditions={})
    spec=PlotSpec(title='Verified data',series=[PlotSeries(data_id=a.id,x='x',y='y',label='Measured')])
    f=render_figure(spec,{a.id:a});line=f.axes[0].lines[0]
    assert list(line.get_xdata())==[0,1,2]
    import numpy as np
    assert np.isnan(line.get_ydata()[1]) and line.get_ydata()[2]==-2
    path=tmp_path/'plot.svg';export_figure(f,'svg',path,metadata={'data_hash':a.content_hash})
    assert '<text' in path.read_text(encoding='utf-8') and 'Verified data' in path.read_text(encoding='utf-8')
    with pytest.raises(ValueError):render_figure(spec.model_copy(update={'y_scale':'log'}),{a.id:a})
