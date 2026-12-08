from .contracts import PlotSpec,DataAsset


def validate_plot(spec,selected_assets):
    spec=PlotSpec.model_validate(spec.model_dump(mode='json') if isinstance(spec,PlotSpec) else spec)
    panels={};validated_assets={}
    for series in spec.series:
        if series.data_id not in selected_assets:raise ValueError('图表引用了未选中的数据')
        if series.data_id not in validated_assets:
            validated_assets[series.data_id]=DataAsset.model_validate(selected_assets[series.data_id])
        asset=validated_assets[series.data_id]
        units={c.key:c.unit for c in asset.columns}
        for key in (series.x,series.y,series.error,series.z):
            if key is not None and key not in units:raise ValueError('图表引用了不存在的列')
        pair=(units[series.x],units[series.y])
        if series.panel in panels and panels[series.panel]!=pair:raise ValueError('同一子图的单位不一致，请分开绘制')
        panels[series.panel]=pair
        if series.kind=='errorbar':
            if not series.error or units[series.error]!=units[series.y]:raise ValueError('误差棒需选择同单位的真实误差列')
            error_column=next(c for c in asset.columns if c.key==series.error)
            if error_column.role!='uncertainty' or error_column.uncertainty_for!=series.y or not error_column.uncertainty_basis:raise ValueError('误差列必须明确标记对应数值和误差依据，普通同单位列不能用作误差')
            if any(v is not None and v<0 for v in asset.values[series.error]):raise ValueError('误差必须非负')
        if series.kind=='heatmap' and series.z is None:raise ValueError('热图需要第三个数值列')
    for position,shared,low,high in [(0,spec.share_x,'x_min','x_max'),(1,spec.share_y,'y_min','y_max')]:
        if shared:
            if len({units[position] for units in panels.values()})>1:raise ValueError('关联坐标轴要求所有子图单位相同')
            ranges={(getattr(a,low),getattr(a,high)) for a in spec.axes}
            ranges.update((None,None) for panel in panels if not any(a.panel==panel for a in spec.axes))
            if len(ranges)>1:raise ValueError('关联坐标轴的范围必须一致；请清空冲突范围或逐图设置相同范围')
    return spec


def propose_plot(client,profile,prompt,asset_summaries,*,cancel=None):
    from backend.app.ai.assistant import model_schema
    response=client.generate(profile,'仅返回科学图表规格JSON。只能引用用户所选data_id及字段，不生成任何坐标数值、代码或外部URL。缺少误差列时不得选择errorbar。图注保持来源及工作条件。默认使用学术论文风格：白底、无网格、Arial字体、克制配色、细线、简明图例。用户明确指定时遵从用户样式。',
                             {'instruction':prompt,'selected_assets':asset_summaries},schema=model_schema(PlotSpec),cancel=cancel)
    return PlotSpec.model_validate(response.data)


def asset_summary(asset):
    return {'data_id':asset.id,'name':asset.name,'source_kind':asset.source_kind,'conditions':asset.conditions.model_dump(mode='json'),
            'columns':[c.model_dump(mode='json') for c in asset.columns],'rows':len(next(iter(asset.values.values()))),'provenance':list(asset.provenance)}


def appearance_only(before,after):
    """An appearance request cannot select different data, hide traces or crop axes."""
    protected=('data_id','x','y','error','z','kind','visible')
    if len(before.series)!=len(after.series) or any(any(getattr(a,k)!=getattr(b,k) for k in protected) for a,b in zip(before.series,after.series)):
        raise ValueError('仅外观模式禁止替换数据、图形类型或隐藏曲线')
    if before.x_scale!=after.x_scale or before.y_scale!=after.y_scale:
        raise ValueError('仅外观模式禁止改变坐标尺度')
    if (before.share_x,before.share_y,before.annotations)!=(after.share_x,after.share_y,after.annotations):raise ValueError('仅外观模式禁止改变关联坐标或数值参考标注')
    limits=lambda spec:{a.panel:(a.x_min,a.x_max,a.y_min,a.y_max) for a in spec.axes if any(v is not None for v in (a.x_min,a.x_max,a.y_min,a.y_max))}
    if limits(before)!=limits(after):raise ValueError('仅外观模式禁止裁剪坐标范围')
    previous,current=limits(before),limits(after)
    for old,new in zip(before.series,after.series):
        if previous.get(old.panel)!=current.get(new.panel):raise ValueError('仅外观模式禁止通过移动曲线改变其坐标范围')
    return after
