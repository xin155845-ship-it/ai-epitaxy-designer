"""Local vector structure schematic. Unknown thickness is always shown as unknown."""
from dataclasses import dataclass
from html import escape


@dataclass(frozen=True)
class VectorScene:
    svg: str
    scale_mode: str
    layer_count: int


def render_structure(blueprint,style=None):
    rows=[];total=0
    if hasattr(blueprint,'structure'):
        for layer in blueprint.structure.layers:
            rows.append((layer.material,layer.thickness_nm,''));total+=1
    else:
        for block in blueprint.blocks:
            if block.repeat>1:rows.append((block.label+' ×'+str(block.repeat),None,'周期块折叠；下列为单周期'))
            for layer in block.layers:
                rows.append((layer.material,layer.thickness_nm,layer.role));total+=block.repeat
    height=110+len(rows)*42
    body=[f'<svg xmlns="http://www.w3.org/2000/svg" width="900" height="{height}" viewBox="0 0 900 {height}">',
          '<rect width="100%" height="100%" fill="white"/>',
          '<g font-family="Arial, Microsoft YaHei, sans-serif" fill="#303030">',f'<text x="30" y="32" font-size="17">{escape(blueprint.name)}</text>',
          '<text x="30" y="60" font-size="14">生长方向↓；非比例结构示意；未知厚度保留待填</text>']
    colors=['#e3e3dc','#e0e7e1','#eddfd9','#e7e0e9']
    for i,(material,thickness,role) in enumerate(rows):
        y=80+i*42;label='待填写厚度' if thickness is None else f'{thickness:g}nm'
        body.extend([f'<rect x="30" y="{y}" width="250" height="36" fill="{colors[i%len(colors)]}" stroke="#60605a" stroke-width="0.8"/>',
                     f'<text x="42" y="{y+24}" font-size="14">{escape(material)}</text>',
                     f'<text x="300" y="{y+24}" font-size="14">{escape(label+"  "+role)}</text>'])
    body.append('</g></svg>')
    return VectorScene(''.join(body),'not_to_scale',total)
