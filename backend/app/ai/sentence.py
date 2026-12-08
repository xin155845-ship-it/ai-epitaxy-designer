"""Read explicit layer and simulation constraints in the local sentence fallback."""
from copy import deepcopy
from dataclasses import dataclass
import math
import re

from backend.app.catalog.service import load_catalog


ALIASES = {
    "砷化铝镓": "AlGaAs", "铝镓砷": "AlGaAs", "砷化铟镓": "InGaAs", "铟镓砷": "InGaAs",
    "砷化镓": "GaAs", "砷化铟": "InAs", "锑化镓": "GaSb", "锑化铟": "InSb",
    "磷化铟": "InP", "磷化镓": "GaP", "砷化铝": "AlAs", "锑化铝": "AlSb",
    "氮化铝镓": "AlGaN", "氮化铟镓": "InGaN", "氮化镓": "GaN", "氮化铝": "AlN",
}
ELEMENTS = set("H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og".split())
DECIMAL = r"(?:\d+(?:\.\d*)?|\.\d+)"
COUNT = r"(?:\d+|[零〇一二两三四五六七八九十百千]+)"
LENGTH = rf"(?P<number>{DECIMAL})\s*(?P<unit>纳米|微米|nm|[μµu]m|Å|埃)(?![a-z])"
UNIT_NM = {"nm": 1, "纳米": 1, "å": .1, "埃": .1, "μm": 1000, "µm": 1000, "um": 1000, "微米": 1000}
DIGITS = dict(zip("零〇一二两三四五六七八九", (0, 0, 1, 2, 2, 3, 4, 5, 6, 7, 8, 9)))


def _integer(token):
    if token.isdecimal():
        return int(token) if len(token) <= 8 else 10001
    total = digit = 0
    for char in token:
        if char in DIGITS:
            digit = DIGITS[char]
        else:
            total += (digit or 1) * {"十": 10, "百": 100, "千": 1000}[char]
            digit = 0
    return total + digit


def _count(text):
    for pattern in (rf"(?<!第)({COUNT})\s*(?:个?周期|periods?\b)", rf"(?:重复|循环)\s*({COUNT})\s*次",
                    rf"[×*]\s*({COUNT})(?=\s*(?:$|[,，。；;]))"):
        match = re.search(pattern, text, re.I)
        if match:
            return _integer(match[1])
    return None


def _nm(match):
    return float(match["number"]) * UNIT_NM[match["unit"].lower()]


def _materials(text):
    known = {l.material for entry in load_catalog().entries for b in entry.blocks for l in b.layers}
    known.update(ALIASES.values())
    known.update(("Si", "Ge", "SiGe", "SiC", "MoS2", "InP"))
    names = {s.lower(): s for s in known}
    names.update(ALIASES)
    literal = "|".join(re.escape(s) for s in sorted(names, key=len, reverse=True))
    matches = [(m, names[m[0].lower()]) for m in re.finditer(r"(?<![A-Za-z])(?:" + literal + r")(?![A-Za-z])", text, re.I)]
    # Allow an explicitly named, previously unknown compound to use labelled placeholder data.
    for m in re.finditer(r"(?<![A-Za-z])(?:[A-Z][a-z]?\d*(?:\.\d+)?){2,6}(?![A-Za-z])", text):
        if m[0] in {"SP", "CSV", "ND", "NA", "PIN", "MQW", "DFB", "DBR", "LED", "APD"} or not all(e in ELEMENTS for e in re.findall(r"[A-Z][a-z]?", m[0])):
            continue
        if any(t.start() == m.start() and t.end() < m.end() and
               re.match(r"\d+(?:\.\d+)?\s*(?:nm|纳米|个?周期|periods?)", text[t.end():], re.I) for t, _ in matches):
            continue
        matches.append((m, m[0]))
    tokens = []
    for match, material in sorted(matches, key=lambda item: (item[0].start(), -len(item[0][0]))):
        if not tokens or match.start() >= tokens[-1][0].end():
            tokens.append((match, material))
    return tokens


def _layer(material):
    return dict(material=material, role="势垒" if material == "AlGaAs" else "候选层", thickness_nm=None,
                composition=[], donors_cm3=None, acceptors_cm3=None, interface_after=None, notes="本地候选，需确认")


def _block(layers, repeat=1):
    return dict(label="候选层序", repeat=repeat, layers=layers)


@dataclass
class Sentence:
    blocks: list
    explicit_materials: list
    repeat: int | None
    temperature_k: float | None
    well_count: int | None
    assumptions: list
    substrate: str | None


def parse_sentence(text):
    text = text.translate(str.maketrans("０１２３４５６７８９．（）％", "0123456789.()%"))
    tokens = []
    substrate = None
    alloys = {}
    for token, material in _materials(text):
        after = re.match(r"\s*(?:\((\d{3})\)\s*)?(?:衬底|基底|substrate)", text[token.end():], re.I)
        before = re.search(r"(?:衬底|基底|substrate)\s*(?:为|用|选用|为?[:：=])?\s*$", text[:token.start()], re.I)
        if after or before:
            orientation = re.search(r"\s*\((\d{3})\)", text[token.end():])
            substrate = f"{material} ({orientation[1] if orientation else '001'})"
            continue
        alloy = re.fullmatch(rf"Al({DECIMAL})Ga({DECIMAL})As", material, re.I)
        if alloy and math.isclose(float(alloy[1]) + float(alloy[2]), 1, abs_tol=1e-8):
            material = "AlGaAs"
            alloys[token.start()] = float(alloy[1])
        tokens.append((token, material))
    explicit = [name for _, name in tokens]
    layers = []
    used_end = 0
    for index, (token, material) in enumerate(tokens):
        left = tokens[index-1][0].end() if index else 0
        right = tokens[index+1][0].start() if index+1 < len(tokens) else len(text)
        tail = text[token.end():right]
        row = _layer(material)
        if token.start() in alloys:
            row["composition"] = [dict(element="Al", fraction=alloys[token.start()])]
        after = re.match(r"\s*[(（]?\s*(?:层厚度?|层|厚度|厚)?\s*[=:：为]?\s*" + LENGTH, tail, re.I)
        before = re.search(LENGTH + r"\s*(?:厚的?|的)?\s*$", text[max(left, used_end):token.start()], re.I)
        if after or before:
            row["thickness_nm"] = _nm(after or before)
            if after:
                used_end = token.end() + after.end()
        for field, label in (("donors_cm3", "ND|施主浓度"), ("acceptors_cm3", "NA|受主浓度")):
            doping = re.search(rf"(?<![a-z])(?:{label})\s*[=:：为]?\s*({DECIMAL}(?:[eE][+-]?\d+)?)", tail, re.I)
            if doping:
                row[field] = float(doping[1])
        layers.append(row)
    # "层厚分别为4nm和6nm" binds to the material list only when its cardinality matches.
    ordered = re.search(r"(?:层厚度?|厚度)\s*分别(?:为|是)?\s*([^，。；;,]+)", text)
    if ordered:
        values = list(re.finditer(LENGTH, ordered[1], re.I))
        if len(values) == len(layers):
            for row, length in zip(layers, values):
                row["thickness_nm"] = _nm(length)
        elif len(values) == 1:
            parts = re.split(r"\s*(?:和|与|及|/|、)\s*", ordered[1][:values[0].end("number")].strip())
            if len(parts) == len(layers) and all(re.fullmatch(DECIMAL, part) for part in parts):
                for row, part in zip(layers, parts):
                    row["thickness_nm"] = float(part) * UNIT_NM[values[0]["unit"].lower()]
    repeat = _count(text)
    temperature = re.search(r"(?:仿真温度|计算温度|(?<!生长)温度|(?<![A-Za-z])T\s*=)\s*[为=:：]?\s*(" + DECIMAL + r")\s*K\b", text, re.I | re.ASCII)
    assumptions = []
    if repeat is not None and not 1 <= repeat <= 10000:
        assumptions.append("要求的周期数超出结构蓝图支持的1～10000范围，提供单周期单元供编辑。")
    count = repeat if repeat and repeat <= 10000 else 1
    gaas_system = set(explicit) <= {"GaAs", "AlGaAs"}
    well_request = re.search(r"(?:量子阱|单阱|双阱|多阱|井宽|阱宽)", text)
    well_count = None
    standalone_gaas = explicit == ["GaAs"] and not re.search("单层|薄膜|外延膜|均匀层", text)
    if gaas_system and (not layers or standalone_gaas or well_request and len(set(explicit)) == len(explicit)):
        count_match = re.search(rf"({COUNT})\s*个?(?:量子)?阱", text)
        well_count = _integer(count_match[1]) if count_match else 2 if re.search(r"双(?:量子)?阱", text) else 1
        if count > 1 and re.search(r"(?:多?量子阱|多阱)", text) and not re.search(r"超晶格|单(?:量子)?阱", text):
            well_count = count
            count = 1
        if not 1 <= well_count <= 10000:
            assumptions.append("请求阱数超过蓝图范围，暂提供单阱单元。")
            well_count = 1
        material_rows = {l["material"]: l for l in layers}
        well = material_rows.get("GaAs", _layer("GaAs"))
        barrier = material_rows.get("AlGaAs", _layer("AlGaAs"))
        well["role"] = "阱层"
        for row, label in ((well, "阱宽|井宽|阱厚"), (barrier, "势垒厚度|势垒厚|垒厚|势垒")):
            width = re.search(rf"(?:{label})\s*[=:：为]?\s*" + LENGTH, text, re.I)
            if width:
                row["thickness_nm"] = _nm(width)
        if well_count == 1:
            blocks = [_block([barrier, well, deepcopy(barrier)], count)]
        else:
            blocks = [_block([barrier]), _block([well, deepcopy(barrier)], well_count)]
        if not explicit:
            assumptions.append("未指定材料，采用GaAs阱与AlGaAs势垒作为可编辑起点。")
    else:
        blocks = [_block(layers, count)]
    al = re.search(rf"(?:Al组分|铝组分|铝摩尔分数)\s*[=：:为]?\s*({DECIMAL})\s*(%)?", text, re.I)
    if al:
        fraction = float(al[1]) / (100 if al[2] else 1)
        for b in blocks:
            for row in b["layers"]:
                if row["material"] == "AlGaAs":
                    if 0 <= fraction <= 1:
                        row["composition"] = [dict(element="Al", fraction=fraction)]
                    else:
                        issue = "原文Al组分超出0～1，候选暂用默认0.3，采用前请核对。"
                        if issue not in assumptions:
                            assumptions.append(issue)
    for block in blocks:
        for row in block["layers"]:
            width = row["thickness_nm"]
            if width is not None and not 0 < width <= 1e7:
                assumptions.append(f"{row['material']}原文层厚超出蓝图范围，候选暂用默认层厚。")
                row["thickness_nm"] = None
            for field in ("donors_cm3", "acceptors_cm3"):
                density = row[field]
                if density is not None and not 0 <= density <= 1e23:
                    assumptions.append(f"{row['material']}的{field}超出蓝图范围，候选暂按无该类掺杂处理。")
                    row[field] = None
    return Sentence(blocks, explicit, repeat, float(temperature[1]) if temperature else None, well_count, assumptions, substrate)


def catalog_start(text, sentence):
    """Choose a familiar functional stack only when the user hasn't specified layers."""
    if sentence.substrate or sentence.repeat is not None or re.search(LENGTH, text, re.I) or re.search(r"组分|掺杂|ND\s*=|NA\s*=", text, re.I):
        return None
    if re.search(r"(?<![a-z])p[-–]?i[-–]?n(?![a-z])", text, re.I):
        entry_id = "inp_graded_pd" if {"InAs", "InP", "InGaAs"} & set(sentence.explicit_materials) else "gaas_pin_detector"
    elif re.search(r"(?<![a-z])LED(?![a-z])|发光二极管", text, re.I):
        entry_id = "gan_ingan_led"
    else:
        return None
    entry = next(e for e in load_catalog().entries if e.id == entry_id)
    if set(sentence.explicit_materials) - {l.material for b in entry.blocks for l in b.layers}:
        return None
    blocks = []
    for block in entry.blocks:
        rows = []
        for layer in block.layers:
            row = layer.model_dump(exclude={"id"})
            row["composition"] = [{"element": k, "fraction": v} for k, v in layer.composition.items()]
            changes = []
            for prefix, field in (("n", "donors_cm3"), ("p", "acceptors_cm3")):
                if layer.role.startswith(prefix) and row[field] is None:
                    row[field] = 1e17
                    changes.append("掺杂1e17cm⁻³为演示估计，待确认")
            row["notes"] = "；".join([layer.role, *changes])
            rows.append(row)
        blocks.append(dict(label=block.label, repeat=block.repeat, layers=rows))
    return dict(name=entry.name, family=entry.family, device=entry.device, substrate=entry.substrate,
                blocks=blocks, description=entry.description)


def check_sentence_candidate(result, prompt):
    """Match the explicit repeating unit or well against the validated cloud layer rows."""
    # A fully specified device can include substrate, caps and claddings as well as the active stack.
    # The dedicated DFB checks handle this topology.
    from .device_seed import DFB
    if DFB.search(prompt) or re.search(r"衬底|基底|substrate", prompt, re.I):
        return
    sentence = parse_sentence(prompt)
    model = result.exploration
    if model is None:
        return
    if sentence.temperature_k is not None and sentence.temperature_k != model.temperature_k:
        raise ValueError("仿真温度与需求不符")
    template = catalog_start(prompt, sentence)
    if template:
        roles = " ".join(l.role + " " + l.notes for b in result.blueprint.blocks for l in b.layers)
        if template["device"] == "PIN" and not re.search("吸收|本征|intrinsic|absor", roles, re.I):
            raise ValueError("PIN候选缺少可识别的本征吸收区")
        if template["device"] == "LED" and not re.search("发光|有源|量子阱|active|emitt|well", roles, re.I):
            raise ValueError("LED候选缺少可识别的发光区")
        return
    if not sentence.explicit_materials:
        return
    actual = [row for block in result.blueprint.blocks for _ in range(block.repeat) for row in block.layers]
    if set(sentence.explicit_materials) - {row.material for row in actual}:
        raise ValueError("候选缺少原文材料")
    if sum(b["repeat"] * len(b["layers"]) for b in sentence.blocks) > len(actual):
        raise ValueError("返回的层数不足")
    wanted = [row for block in sentence.blocks for _ in range(block["repeat"]) for row in block["layers"]]
    strict_shape = sentence.repeat is not None or bool(sentence.well_count and re.search("量子阱|单阱|双阱", prompt))
    explicit_numbers = any(r["thickness_nm"] is not None or r["composition"] or
                           r["donors_cm3"] is not None or r["acceptors_cm3"] is not None for r in wanted)
    if not strict_shape and not explicit_numbers:
        return
    def matches(row, constraint):
        if row.material != constraint["material"]:
            return False
        for key in ("thickness_nm", "donors_cm3", "acceptors_cm3"):
            if constraint[key] is not None and not math.isclose(getattr(row, key), constraint[key], rel_tol=1e-8):
                return False
        return all(c["element"] in row.composition and math.isclose(row.composition[c["element"]], c["fraction"], abs_tol=1e-8)
                   for c in constraint["composition"])
    for start in range(len(actual) - len(wanted) + 1):
        if all(matches(actual[start + i], r) for i, r in enumerate(wanted)):
            if sentence.repeat and len(sentence.blocks) == 1:
                unit = sentence.blocks[0]["layers"]
                if start >= len(unit) and all(matches(r, c) for r, c in zip(actual[start-len(unit):start], unit)):
                    continue
                end = start + len(wanted)
                if end + len(unit) <= len(actual) and all(matches(actual[end+i], r) for i, r in enumerate(unit)):
                    continue
            return
    raise ValueError("返回的周期、层厚或材料顺序与原文不符")
