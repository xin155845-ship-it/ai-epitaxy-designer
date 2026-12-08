from backend.app.figures.structure_render import render_structure
from backend.app.design.search import template


def test_structure_svg_escapes_labels_and_never_invents_thickness():
    p=template();p.name='<unsafe>'
    scene=render_structure(p)
    assert '&lt;unsafe&gt;' in scene.svg and '<unsafe>' not in scene.svg and '非比例' in scene.svg
    assert scene.layer_count==3
