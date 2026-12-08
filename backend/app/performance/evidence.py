"""Auditable local quantities. No provider calls or arbitrary formula evaluation."""
from math import isclose, isfinite
import re
from backend.app.optics.cavity import fp_modes


def quantities(context):
    if context.get("kind") == "figure":
        return []
    derived = context.get("derived", {})
    simulation = context.get("simulation") or {}
    rows = []
    def record(name, number, unit, source, scope):
        if isinstance(number, (float, int)) and isfinite(number):
            rows.append(dict(name=name, value=number, unit=unit, source=source, scope=scope))
    record("层数", derived.get("layer_count"), "层", "derived.layer_count", "输入层表")
    record("总厚度", derived.get("total_thickness_nm"), "nm", "derived.total_thickness_nm", "输入层厚求和")
    transition = simulation.get("transition") or {}
    energy = transition.get("energy_ev")
    if energy and energy > 0 and not derived.get("crossband_overlap") and not context.get("result_is_diagnostic"):
        record("基态跃迁能量", energy, "eV", "simulation.transition.energy_ev", "当前模型能级差")
        record("候选跃迁波长", 1239.841984 / energy, "nm", "1239.841984 / simulation.transition.energy_ev", "能级差的真空波长换算")
    return rows


def compare_claims(report, rows, text=""):
    """Only compare unambiguous metric names with convertible units, never interpret prose."""
    aliases = {"总层数":"层数", "结构总厚度":"总厚度", "跃迁能量":"基态跃迁能量",
               "基态能量差的真空波长换算":"候选跃迁波长", "基态跃迁波长":"候选跃迁波长"}
    scales = {("μm","nm"):1000, ("µm","nm"):1000, ("um","nm"):1000, ("meV","eV"):0.001}
    refs = {row["name"]:row for row in rows}
    claims = [(m.name, m.value, m.unit) for m in report.metrics] if report else []
    if text:
        # Accept only independently labelled values. A target, range, or figure
        # mentioned in prose cannot be substituted for a physical observation.
        names = "|".join(map(re.escape, sorted(set(refs) | set(aliases), key=len, reverse=True)))
        pattern = re.compile(rf"({names})\s*[：:=]\s*([0-9]+(?:\.[0-9]+)?)\s*(nm|μm|µm|um|meV|eV|层)")
        for line in text[:100000].splitlines():
            match = pattern.fullmatch(line.replace("**", "").strip().lstrip("-• ").strip().rstrip("。"))
            if match:
                name, number, unit = match.groups()
                value = float(number)
                if isfinite(value):
                    claims.append((name, value, unit))
    checked = []
    for name, value, unit in claims:
        ref = refs.get(aliases.get(name, name))
        scale = None if not ref else (1 if unit == ref["unit"] else scales.get((unit, ref["unit"])))
        result = dict(name=name, value=value, unit=unit, status="待核对")
        if scale and value is not None:
            close = isclose(value*scale, ref["value"], rel_tol=0 if ref["unit"]=="层" else 0.001, abs_tol=1e-9)
            result.update(status="与本机值一致" if close else "与本机值有差异", reference=ref)
        checked.append(result)
    return checked


def passive_mode(length_um, phase_index, order):
    if not all(isfinite(v) and v > 0 for v in (length_um, phase_index, order)) or int(order) != order:
        raise ValueError("请输入正腔长、相位折射率和正整数纵模阶数")
    optical = 2 * length_um * 1000 * phase_index
    lo, hi = optical/(order+0.25), optical/(order-0.25)
    result = fp_modes(length_m=length_um*1e-6, phase_index=phase_index, group_index=phase_index,
                      wavelength_min_nm=lo, wavelength_max_nm=hi)
    if result["orders"] != [int(order)]:
        raise ValueError("该组输入超出纵模计算精度")
    return dict(name="无源FP纵模", value=result["wavelength_nm"][0], unit="nm",
                length_um=length_um, phase_index=phase_index, order=int(order),
                source="2nL/m", scope="常数相位折射率，忽略镜面反射相位")
