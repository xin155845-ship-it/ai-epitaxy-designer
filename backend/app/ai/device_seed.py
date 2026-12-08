"""A runnable InP telecom DFB candidate for an underspecified design intent."""
import re
import unicodedata

from backend.app.physics.exploration import FIELD_LABELS, FieldEvidence


ACTIVE_REFERENCE = 'https://doi.org/10.1364/OE.23.008489'
GRATING_REFERENCE = 'https://patents.google.com/patent/JP4652765B2/en'
DFB = re.compile(r'(?:(?<![A-Za-z])|(?<=nm)|(?<=μm)|(?<=um))dfb(?![A-Za-z])|分布(?:式)?(?:布拉格)?反馈', re.I)
LENGTH = r'(\d+(?:\.\d+)?)\s*(nm|纳米|[μµu]m|微米)'


def _nm(value, unit):
    return float(value) * (1 if unit.lower() in ('nm', '纳米') else 1000)


def _intent(prompt):
    text = unicodedata.normalize('NFKC', prompt).replace('**', ' ')
    if not DFB.search(text):
        return None
    wave = re.search(r'(?:目标波长|中心波长|激射波长|发射波长|波长|wavelength)\s*[:=为约]?\s*' + LENGTH, text, re.I)
    if wave is None:
        # An unlabeled telecom wavelength may precede the device name. Do not
        # consume a well width or the longitudinal grating pitch as a wavelength.
        for match in re.finditer(LENGTH, text, re.I):
            if _nm(*match.groups()) >= 600 and not re.search(
                r'(?:层厚|腔长|包层|厚度|缓冲层|周期)\s*(?:为|约|=)?\s*$', text[:match.start()]
            ):
                wave = match
                break
    wavelength = _nm(*wave.groups()) if wave else 1310.
    return text, wavelength


def _named_width(text, label, default):
    match = re.search(label + r'\s*(?:为|约|=|:)?\s*' + LENGTH, text, re.I)
    return _nm(*match.groups()) if match else default


def _well_count(text, default=8):
    from .sentence import COUNT, _integer
    match = re.search(rf'({COUNT})\s*(?:个|层|对)?\s*(?:量子阱|QWs?)', text, re.I)
    if not match:
        match = re.search(rf'(?:有源区|多量子阱|MQW)\s*[,，(（]?\s*({COUNT})\s*个?周期', text, re.I)
    if not match:
        return default
    return _integer(match[1])


def device_fallback(prompt, reason):
    intent = _intent(prompt)
    if intent is None:
        return None
    text, wavelength = intent
    # This material set represents an InP telecom device. Other explicitly
    # requested families remain available to the general material parser.
    from .sentence import parse_sentence
    explicit = parse_sentence(text)
    other_materials = set(explicit.explicit_materials) - {'InP', 'InGaAsP', 'InGaAs'}
    if not 1200 <= wavelength <= 1650 or other_materials or re.search(r'量子级联|QCL', text, re.I):
        return None
    from .complete import complete_generation
    count = _well_count(text)
    if not 1 <= count <= 10000:
        return None
    width = _named_width(text, r'(?:量子阱厚度|[阱井]厚度?|[阱井]宽)', 8.)
    barrier_width = _named_width(text, r'(?:势垒厚度|垒厚度?|垒宽)', 10.)
    # Mole fractions are candidate III/V sublattice fractions, not measured
    # stoichiometry. The longer-wavelength design uses a different well alloy.
    longwave = wavelength >= 1450
    well_fraction = {'In': .60, 'As': .87} if longwave else {'In': .71, 'As': .62}
    barrier_fraction = {'In': .85, 'As': .32}
    contact_fraction = {'In': .53}
    def layer(role, material, thickness, composition=None, doping_note='本征近似'):
        return dict(role=role, material=material, thickness_nm=thickness, composition=composition or {},
                    donors_cm3=0., acceptors_cm3=0.,
                    notes=f'{role}。{doping_note}。层厚和组分为可编辑候选。')

    well = layer('有源量子阱', 'InGaAsP', width, well_fraction)
    barrier = layer('有源势垒', 'InGaAsP', barrier_width, barrier_fraction)
    blocks = [dict(label='衬底侧包层与波导', repeat=1, layers=[
        layer('下包层', 'InP', 800., doping_note='名义n型建议ND约1×10¹⁸cm⁻³；带边预览净电荷设零'),
        layer('下限制波导', 'InGaAsP', 100., barrier_fraction)])]
    if count > 1:
        blocks.append(dict(label='量子阱和内部势垒', repeat=count-1, layers=[well, barrier]))
    blocks.append(dict(label='末阱与表面侧', repeat=1, layers=[
        well, layer('上限制波导', 'InGaAsP', 100., barrier_fraction),
        layer('光栅隔离层', 'InP', 100.),
        layer('光栅耦合材料层', 'InGaAsP', 40., barrier_fraction),
        layer('上包层', 'InP', 1500., doping_note='名义p型建议NA约1×10¹⁸cm⁻³；带边预览净电荷设零'),
        layer('接触层', 'InGaAs', 100., contact_fraction,
              doping_note='名义p⁺接触建议NA约1×10¹⁹cm⁻³；带边预览净电荷设零')]))
    # All band edges use the same approximate vacuum reference. Materials
    # are keyed per alloy composition so wells and barriers stay distinct.
    def material(formula, composition, ec, eg, me, mh, eps):
        suffix = ','.join(f'{key}={composition[key]:g}' for key in sorted(composition))
        name = formula + (f' [{suffix}]' if suffix else '')
        return dict(material=name, ec_ev=ec, gap_ev=eg, electron_mass=me, hole_mass=mh, dielectric=eps,
                    basis='DFB初始材料表，真空能级约为0eV，300K近似。有效质量、带阶和介电常数为工程估值。', source_ids=[])
    parameters = [material('InP', {}, -4.38, 1.34, .08, .6, 12.5),
                  material('InGaAsP', well_fraction, -4.60 if longwave else -4.54,
                           .81 if longwave else .95, .05, .5, 13.8),
                  material('InGaAsP', barrier_fraction, -4.47, 1.13, .07, .55, 13.),
                  material('InGaAs', contact_fraction, -4.67, .75, .043, .45, 13.9)]
    pitch = _named_width(text, r'(?:光栅周期|grating\s+pitch)', wavelength/(2*3.25))
    name = f'{wavelength:g}nm DFB · InP/InGaAsP多量子阱'
    assumptions = [
        f'{wavelength:g}nm为设计目标。一维生长方向能带计算不能验证激射波长、阈值或单模性能。',
        f'采用InP(001)、{count}个量子阱、{count-1}个内部势垒。名义掺杂在层备注中；此带边预览采用电中性近似（净电荷输入为0）。',
        f'光栅沿腔长方向，一阶布拉格关系λ=2n_effΛ。候选周期{pitch:.2f}nm；未指定时按n_eff=3.25估算。光栅齿不计为外延层。',
        '有源层几何起点参考Duprez等的1310nm混合集成结构表1。此处改用InP基埋入光栅结构；外延组分、上下包层和光栅几何为设计假设。'+ACTIVE_REFERENCE,
        'p侧光栅材料层和隔离层的排列参考JP4652765B2。耦合强度和有效折射率需另行计算。'+GRATING_REFERENCE,
        '组分分别表示III族中的In与V族中的As，另一组元取补数。全结构有限域基态可能位于接触层，激光增益需要有源区及注入模型。',
    ]
    temp = re.search(r'(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)\s*K(?![A-Za-z])', text, re.I)
    payload = dict(name=name, family='InP基', device='DFB激光器', substrate='InP (001)',
                   description='用于参数编辑和一维带边计算的DFB外延候选', blocks=blocks,
                   material_parameters=parameters, assumptions=assumptions,
                   simulation=dict(dz_nm=.5, states=4, temperature_k=float(temp[1]) if temp else 300.,
                                   left_potential_v=0., right_potential_v=0.))
    result = complete_generation(payload, prompt)
    if result.exploration:
        for item in result.exploration.materials:
            item.basis = '内置DFB候选参数，300K附近工程估值；真空能级取0eV，待实测或材料数据校准。'
            item.field_evidence = {field: FieldEvidence(kind='estimate', source='内置DFB工程初值',
                                  conditions='共用近似真空参考；材料常数与带阶均待校准') for field in FIELD_LABELS}
    result.notice = '已采用本地DFB器件候选。' + reason + ('。'+result.notice if result.notice else '')
    return result


def qualify_device_candidate(result, prompt):
    intent = _intent(prompt)
    if intent is None:
        return result
    text, target = intent
    bp = result.blueprint
    layers = [layer for block in bp.blocks for layer in block.layers]
    roles = ' '.join(layer.role + ' ' + layer.notes for layer in layers)
    design = ' '.join((bp.name, bp.device, bp.description, roles))
    # Raw user text is always appended to assumptions. It cannot be evidence
    # that the generated stack actually describes an active DFB device.
    if (not result.exploration or len(result.exploration.layers) < 4 or
        not re.search(r'量子阱|有源|增益|active|quantum well|\bMQW\b|\bQW\b', roles, re.I) or
        not re.search(r'光栅|grating|corrugat', design, re.I)):
        raise ValueError('云端层序未给出可运行的DFB有源区和反馈结构')
    from .sentence import parse_sentence
    specified = parse_sentence(text)
    if set(specified.explicit_materials) - {layer.material for layer in layers}:
        raise ValueError('DFB候选缺少所指定的材料')
    expanded_layers = [layer for block in bp.blocks for _ in range(block.repeat) for layer in block.layers]
    wells = [l for l in expanded_layers if re.search(r'量子阱|有源阱|quantum well|\bQW\b', l.role, re.I)]
    wanted_count = _well_count(text, None)
    wanted_width = _named_width(text, r'(?:量子阱厚度|[阱井]厚度?|[阱井]宽)', None)
    if wanted_count is not None and len(wells) != wanted_count:
        raise ValueError('DFB候选与指定的阱数不同')
    if wanted_width is not None and (not wells or any(abs(l.thickness_nm - wanted_width) > 1e-6 for l in wells)):
        raise ValueError('DFB候选与指定的阱厚不同')
    named_target = re.search(LENGTH, bp.name, re.I)
    if named_target and _nm(*named_target.groups()) >= 600 and abs(_nm(*named_target.groups()) - target) > 1.:
        raise ValueError('云端器件名称与输入的目标波长不同')
    for layer, entry in zip(result.exploration.layers, expanded_layers, strict=True):
        role = entry.role
        if role not in layer.notes:
            layer.notes = (role + '。' + layer.notes)[:4000]
    note = f'{target:g}nm为设计目标。能带求解未验证实际激射波长、阈值或光栅反馈。'
    result.exploration.assumptions.insert(0, note)
    result.assumptions.insert(0, note)
    if 'DFB' not in bp.name.upper() or f'{target:g}' not in bp.name:
        result.exploration.name = f'{target:g}nm DFB · {bp.name}'[:250]
    return result
