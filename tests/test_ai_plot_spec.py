import pytest
from backend.app.figures.assets import make_asset
from backend.app.figures.contracts import Column,PlotSpec,PlotSeries
from backend.app.figures.assistant import validate_plot
from backend.app.figures.transforms import energy_to_wavelength


def test_plot_spec_cannot_add_values_code_or_unselected_data():
    a=make_asset(name='test',source_kind='measured',columns=[Column(key='x',unit='nm'),Column(key='y',unit='eV')],values={'x':[0,1],'y':[1,2]},conditions={})
    with pytest.raises(ValueError):PlotSpec.model_validate({'series':[],'code':'exec(...)'})
    with pytest.raises(ValueError):validate_plot(PlotSpec(series=[PlotSeries(data_id='unselected',x='x',y='y')]),{a.id:a})
    with pytest.raises(ValueError):validate_plot(PlotSpec(series=[PlotSeries(data_id=a.id,x='x',y='y',kind='errorbar')]),{a.id:a})
    assert validate_plot(PlotSpec(series=[PlotSeries(data_id=a.id,x='x',y='y')]),{a.id:a})
    b=make_asset(name='not uncertainty',source_kind='measured',columns=[Column(key='x',unit='nm'),Column(key='y',unit='eV'),Column(key='other_value',unit='eV')],values={'x':[0,1],'y':[1,2],'other_value':[3,4]},conditions={})
    with pytest.raises(ValueError):validate_plot(PlotSpec(series=[PlotSeries(data_id=b.id,x='x',y='y',kind='errorbar',error='other_value')]),{b.id:b})


def test_energy_conversion_is_nonlinear_and_sorted():
    wavelength,order=energy_to_wavelength([1,2,4])
    assert order==[2,1,0] and wavelength==pytest.approx([309.960496083,619.920992166,1239.841984332])
    with pytest.raises(ValueError):energy_to_wavelength([0,1])
