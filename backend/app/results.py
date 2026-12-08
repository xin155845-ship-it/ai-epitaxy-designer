"""Prediction validity is separate from input identity and discretization checks."""


def is_predictive_result(result):
    if not isinstance(result,dict) or not result:return False
    e=result.get('electrostatics') or {}
    mode=e.get('mode') or result.get('input_snapshot',{}).get('electrostatics',{}).get('mode','band_edges')
    if mode!='equilibrium_sp':return True
    sc=result.get('diagnostics',{}).get('self_consistency') or {}
    return e.get('converged') is True and sc.get('converged') is True and e.get('occupancy_complete',True) is True


def require_predictive_result(result):
    if not is_predictive_result(result):raise ValueError('自洽尚未收敛或占据态不完整；仅可保存/导出诊断包，不能作为有效预测')
    return result
