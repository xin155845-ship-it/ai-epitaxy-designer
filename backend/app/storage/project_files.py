"""Identify persisted inputs by their content before choosing a strict model."""
from pathlib import Path
from pydantic import ValidationError
from backend.app.catalog.service import _read_json

MAX_PROJECT_FILE_BYTES=32_000_000


def read_project_file(path):
    path=Path(path)
    if path.stat().st_size>MAX_PROJECT_FILE_BYTES:raise ValueError('项目文件超过32MB，未打开；原文件保持不变')
    try:
        raw=_read_json(path.read_bytes(),limit=MAX_PROJECT_FILE_BYTES)
    except ValueError as error:
        raise ValueError('项目JSON无法读取，请检查文件是否完整：'+str(error).splitlines()[0]) from None
    if not isinstance(raw,dict):raise ValueError('项目JSON需要包含一个完整项目对象')
    kind=raw.get('format')
    if 'format' in raw and kind not in ('epitaxy-exploration-1','epitaxy-exploration-result-1'):
        raise ValueError('暂不支持此项目格式：'+str(kind)[:100]+'；请使用与文件版本对应的软件')
    exploration=kind in ('epitaxy-exploration-1','epitaxy-exploration-result-1')
    if kind=='epitaxy-exploration-result-1':
        raw=raw.get('input_snapshot')
        if not isinstance(raw,dict):raise ValueError('探索结果文件缺少完整输入快照，无法恢复项目')
    try:
        if exploration:
            from backend.app.physics.exploration import ExplorationInput
            return 'exploration',ExplorationInput.model_validate(raw)
        from backend.app.schemas import Project
        return 'project',Project.model_validate(raw)
    except ValidationError as error:
        first=error.errors(include_url=False,include_input=False)[0]
        labels={'layers':'外延层','materials':'材料参数','thickness_nm':'厚度','gap_ev':'带隙',
                'electron_mass':'电子有效质量','hole_mass':'空穴有效质量','dielectric':'介电常数'}
        location='／'.join(labels.get(str(part),str(part)) for part in first['loc']) or '项目内容'
        title='探索项目' if exploration else '普通项目'
        raise ValueError(f'{title}参数不完整或无效（{location}）。请检查文件是否完整，或使用原保存版本重新导出。') from None
