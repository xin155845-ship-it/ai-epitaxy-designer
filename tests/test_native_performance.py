from PySide6 import QtWidgets as W
from native_app.dialogs.performance import PerformanceDialog


def test_native_formula_missing_inputs_and_real_sensitivity(tmp_path):
    from native_app.window import create_app
    app=create_app()
    dialog=PerformanceDialog();dialog.show()
    dialog.formula.setCurrentIndex(dialog.formula.findData('responsivity'))
    dialog.fields['wavelength_nm'].setText('980');dialog.calculate()
    assert dialog.result.value is None and 'quantum_efficiency' in dialog.result.missing_inputs
    dialog.fields['quantum_efficiency'].setText('.8');dialog.calculate()
    assert dialog.result.value>0 and dialog.result.kind=='analytic'
    asset=dialog.sensitivity_asset('wavelength_nm',900,1100,5)
    assert asset.values['wavelength_nm']==(900.,950.,1000.,1050.,1100.)
    assert len(asset.values['responsivity'])==5
    dialog.close();app.processEvents()
