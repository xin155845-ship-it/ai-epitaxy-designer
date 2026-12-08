"""Resolve the visible document before any tool reads calculation results."""
from dataclasses import dataclass
from copy import deepcopy
from backend.app.fingerprints import digest, result_matches


@dataclass(frozen=True)
class ActiveWorkspaceContext:
    kind: str
    identity: str
    value: object
    result: dict | None


def active_context(window):
    page = window.active_exploration()
    if page is not None:
        value = page.read_value().model_copy(deep=True)
        result = page.result
        if result and result.get('input_hash') != digest(value.model_dump(mode='json')):
            result = None
        return ActiveWorkspaceContext('exploration', page.workspace_id, value, deepcopy(result))
    value = window.doc.project.model_copy(deep=True)
    result = window.doc.result
    if result and not result_matches(value, result):
        result = None
    return ActiveWorkspaceContext('project', window.doc.session_id, value, deepcopy(result))


def project_result_context(window):
    context = active_context(window)
    if context.kind != 'project':
        raise ValueError('当前为通用材料探索项目；此工具尚不支持该模型，请使用当前项目的探索结果导出或AI性能预测。')
    return context


def figure_assets(window):
    from backend.app.figures.assets import asset_from_result,asset_from_exploration
    context=active_context(window)
    if not context.result:return []
    adapter=asset_from_exploration if context.kind=='exploration' else asset_from_result
    return adapter(context.value,context.result,['ec_ev','ev_ev'])
