import pytest
from backend.app.schemas import Project
from backend.app.ai import recipes, proposals

def test_three_well_exact_seven_layers_seventy_nm():
    p=Project(); value=recipes.build_recipe(p,'multiple_well',dict(well_count=3,width_nm=8,inner_barrier_nm=3,outer_barrier_nm=20,al_fraction=.3))
    c=proposals.compile_proposal(p,value,'s'); layers=c.candidate.structure.layers
    assert len(layers)==7 and sum(l.thickness_nm for l in layers)==70
    assert [l.material for l in layers]==['AlGaAs','GaAs','AlGaAs','GaAs','AlGaAs','GaAs','AlGaAs']

def test_table_mixed_units_and_surface_order():
    rows=recipes.parse_layer_table('材料\t厚度\tAl组分\nAlGaAs\t200Å\t0.3\nGaAs\t0.008um\t0\nAlGaAs\t20nm\t0.3',order='surface')
    assert [r['thickness_nm'] for r in rows]==[20,8,20]
    assert rows[1]['material']=='GaAs'

@pytest.mark.parametrize('text', ['材料,厚度\nGaAs,8','材料,厚度\nGaAs,8mm','材料,厚度(nm)\nGaAs,nan','材料,厚度(nm)\nGaAs,8\n'*82])
def test_table_rejects_ambiguous_invalid_or_oversized(text):
    with pytest.raises(ValueError): recipes.parse_layer_table(text)

def test_header_units_and_dopants_are_preserved():
    rows=recipes.parse_layer_table('material,thickness(nm),donors(cm-3),acceptors(cm-3)\nGaAs,8,1e17,2e16')
    assert rows[0]['donors_cm3']==1e17 and rows[0]['acceptors_cm3']==2e16

def test_period_recipe_and_unknown_recipe():
    value=recipes.build_recipe(Project(),'period_block',dict(layers=[dict(material='GaAs',thickness_nm=8),dict(material='AlGaAs',al_fraction=.3,thickness_nm=3)],count=3))
    assert len(value['operations'][0]['layers'])==6
    with pytest.raises(ValueError): recipes.build_recipe(Project(),'growth_process',{})

def test_offline_parser_only_explicit_labels():
    value=recipes.parse_recipe('3个GaAs量子阱，阱宽8nm，内垒3nm，外垒20nm，Al组分=0.3',Project())
    assert len(value['operations'][0]['layers'])==7
    with pytest.raises(ValueError):recipes.parse_recipe('请设计一个性能最好的量子阱',Project())

def test_alloy_formula_and_explicit_table_size():
    rows=recipes.parse_layer_table('material,thickness(nm)\nAl0.3Ga0.7As,20\nGaAs,8')
    assert rows[0]['al_fraction']==.3
    with pytest.raises(ValueError):recipes.parse_layer_table('material,thickness(nm)\n'+'GaAs,8\n'*82)
