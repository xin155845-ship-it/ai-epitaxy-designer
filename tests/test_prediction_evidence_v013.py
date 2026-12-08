from types import SimpleNamespace
import pytest
from backend.app.performance.evidence import compare_claims, passive_mode, quantities


def test_metric_claims_use_label_and_convertible_units():
    data = {"kind":"project", "simulation":{"transition":{"energy_ev":1.5}},
            "derived":{"layer_count":3, "total_thickness_nm":48}}
    rows = quantities(data)
    def metric(name, value, unit):
        return SimpleNamespace(name=name, value=value, unit=unit)
    report = SimpleNamespace(metrics=[metric("总厚度", .048, "μm"), metric("总层数", 4, "层"),
                                      metric("实测激射波长", 826.56, "nm")])
    assert [v["status"] for v in compare_claims(report,rows)] == ["与本机值一致","与本机值有差异","待核对"]
    checks = compare_claims(None, rows, "目标总厚度：60nm\n- 总厚度：48nm\n总层数：3～8层")
    assert len(checks)==1 and checks[0]["status"]=="与本机值一致"
    data["derived"]["crossband_overlap"] = True
    assert len(quantities(data)) == 2
    assert passive_mode(300,3.5,2500)["value"] == pytest.approx(840)
    with pytest.raises(ValueError):
        passive_mode(300, 0, 2500)


def test_idle_skips_full_snapshot_but_export_rechecks(tmp_path, monkeypatch):
    from native_app.window import MainWindow, create_app
    from native_app.dialogs.device_prediction import DevicePredictionDialog
    app=create_app()
    monkeypatch.setenv("EPITAXY_DATA_DIR",str(tmp_path))
    w=MainWindow(recovery_prompt=False)
    state={"calls":0, "fingerprint":"old"}
    initial=w.performance_context()
    def provider():
        state["calls"]+=1
        return dict(initial, fingerprint=state["fingerprint"])
    provider.revision=lambda:1
    d=DevicePredictionDialog(w,provider)
    try:
        before=state["calls"]
        for _ in range(40): d.poll_revision()
        assert state["calls"]==before
        state["fingerprint"]="changed-outside-sampling"
        with pytest.raises(ValueError): d.export_to(tmp_path/"stale.json")
        assert not (tmp_path/"stale.json").exists()
    finally:
        d.close()
        w.force_close=True
        w.close()
        app.processEvents()
