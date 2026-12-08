import pytest

from backend.app.ai.complete import fallback_generation


@pytest.mark.parametrize("description", [
    "砷化铟/锑化镓超晶格，十个周期，厚度分别为4纳米和6纳米",
    "4 nm InAs / 6 nm GaSb，重复10次",
    "InAs(40 Å) / GaSb(6nm) × 10",
    "inas 4nm/gasb 6nm，10 periods",
    "InAs/GaSb超晶格，厚度分别为4和6nm，十周期",
])
def test_bilayer_shorthand_keeps_materials_period_and_thickness(description):
    model = fallback_generation(description, "离线测试").exploration
    assert [(layer.material, layer.thickness_nm) for layer in model.layers] == [("InAs", 4), ("GaSb", 6)] * 10


def test_gaas_single_well_and_fraction_with_actual_solve():
    from backend.app.ai.complete import compile_numerical
    from backend.app.schemas import Project
    from backend.app.physics.core import simulate
    result = fallback_generation("GaAs/AlGaAs 单量子阱，井宽9nm，势垒18nm，Al组分25%", "离线测试")
    project = compile_numerical(Project(), result, "test").candidate
    assert [(r.material, r.thickness_nm, r.al_fraction) for r in project.structure.layers] == [
        ("AlGaAs", 18, .25), ("GaAs", 9, 0), ("AlGaAs", 18, .25)]
    assert simulate(project)["electrons"]


def test_temperature_and_explicit_doping_stay_on_requested_layer():
    model = fallback_generation("InAs 4nm ND=1e17 cm^-3 / GaSb 6nm NA=2e16 cm^-3，重复三次，温度77K", "离线测试").exploration
    assert model.temperature_k == 77
    assert [(l.donors_cm3, l.acceptors_cm3) for l in model.layers] == [(1e17, 0), (0, 2e16)] * 3


def test_low_temperature_gaas_stays_exploratory():
    result = fallback_generation("GaAs 单量子阱，仿真温度77K", "离线测试")
    assert result.exploration.temperature_k == 77
    assert not result.numerical_compatible


def test_thickness_is_not_reused_for_next_layer_or_taken_from_target_wavelength():
    result = fallback_generation("InAs 4nm GaSb，目标波长1310nm", "离线测试")
    assert [l.thickness_nm for l in result.exploration.layers] == [4, 5]


@pytest.mark.parametrize(("sentence", "expected", "role"), [
    ("搭建PIN探测器", "GaAs", "本征吸收区"),
    ("InP PIN探测器", "InGaAs", "吸收"),
    ("做一个LED", "InGaN", "发光阱"),
])
def test_device_only_requests_get_catalog_functional_regions(sentence, expected, role):
    result = fallback_generation(sentence, "离线测试")
    assert any(l.material == expected or l.material.startswith(expected + " [") for l in result.exploration.layers)
    assert any(role in l.notes for l in result.exploration.layers)
    assert any("内置结构库" in a for a in result.assumptions)


@pytest.mark.parametrize(("sentence", "response"), [
    ("InAs 4nm/GaSb 6nm，十周期", {"layers": [{"material": "GaAs"}]}),
    ("InAs 4nm/GaSb 6nm，十周期", {"blocks": [{"repeat": 11, "layers": [
        {"material": "InAs", "thickness_nm": 4}, {"material": "GaSb", "thickness_nm": 6}]}]}),
    ("InAs 4nm/GaSb 6nm，十周期", {"blocks": [{"repeat": 10, "layers": [
        {"material": "InAs", "thickness_nm": 9}, {"material": "GaSb", "thickness_nm": 6}]}]}),
    ("InAs 4nm/GaSb 6nm，十周期", {"layers": [], "invented": 123}),
    ("InAs 4nm/GaSb 6nm，十周期", {"layers": [{"material": "InAs"}], "simulation": {"states": -2}}),
])
def test_bad_cloud_draft_is_repaired_without_another_request(sentence, response):
    from types import SimpleNamespace
    from backend.app.ai.assistant import Assistant
    from backend.app.schemas import Project
    calls = []
    def generate(*args, **kwargs):
        calls.append(1)
        return SimpleNamespace(data=response)
    result = Assistant(SimpleNamespace(generate=generate)).generate_complete(None, Project(), sentence)
    assert len(calls) == 1
    assert "本地候选" in result.notice
    assert [(r.material, r.thickness_nm) for r in result.exploration.layers] == [("InAs", 4), ("GaSb", 6)] * 10


def test_substrate_is_metadata_and_alloy_keeps_composition():
    repeated = fallback_generation("GaAs(001)衬底，砷化铟/锑化镓超晶格十个周期", "离线测试")
    assert repeated.blueprint.substrate == "GaAs (001)"
    assert [r.material for r in repeated.exploration.layers] == ["InAs", "GaSb"] * 10
    well = fallback_generation("Al0.25Ga0.75As 18nm/GaAs 8nm/Al0.25Ga0.75As 18nm", "离线测试")
    assert well.numerical_compatible
    assert [r.composition for r in well.blueprint.blocks[0].layers] == [{"Al": .25}, {}, {"Al": .25}]


def test_periodic_multiquantum_well_does_not_double_barriers():
    result = fallback_generation("5个周期GaAs/AlGaAs多量子阱", "离线测试")
    assert len(result.exploration.layers) == 11
    assert sum(l.material == "GaAs" for l in result.exploration.layers) == 5


def test_invalid_zero_thickness_returns_reviewable_assumption():
    result = fallback_generation("GaAs 0nm", "离线测试")
    assert result.exploration.layers[1].thickness_nm > 0
    assert any("原文层厚超出" in note for note in result.assumptions)
