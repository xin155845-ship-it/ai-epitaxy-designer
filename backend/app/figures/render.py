"""Pure Figure creation; embedding and all canvas operations belong to GUI thread."""
import math
import numpy as np
import matplotlib as mpl
from matplotlib.figure import Figure
from matplotlib import font_manager
from .assistant import validate_plot
from .publication import PALETTE,font_families,style_axes


def render_figure(spec,assets):
    spec=validate_plot(spec,assets)
    font=font_manager.FontProperties(family=spec.font)
    actual=font_manager.findfont(font,fallback_to_default=True)
    resolved=font_manager.FontProperties(fname=actual).get_name()
    figure=Figure(figsize=(spec.width_mm/25.4,spec.height_mm/25.4),dpi=120,layout='constrained')
    count=max(s.panel for s in spec.series)+1;cols=min(spec.columns,count)
    axes=[]
    for i in range(count):
        axis=figure.add_subplot(math.ceil(count/cols),cols,i+1,sharex=axes[0] if axes and spec.share_x else None,sharey=axes[0] if axes and spec.share_y else None);axis._epitaxy_panel=i;axes.append(axis)
    families=font_families(resolved)
    with mpl.rc_context({'font.family':families,'font.size':spec.font_size,'axes.unicode_minus':False}):
        figure.set_facecolor('white')
        figure.suptitle(spec.title,fontfamily=families,fontsize=spec.font_size+1,wrap=True)
        for series in spec.series:
            if not series.visible:continue
            a=assets[series.data_id];ax=axes[series.panel];units={c.key:c.unit for c in a.columns}
            x=np.array(a.values[series.x],dtype=float);y=np.array(a.values[series.y],dtype=float)
            if spec.x_scale=='log' and np.any(x[np.isfinite(x)]<=0):raise ValueError('对数横轴包含非正值，请改用线性轴')
            if spec.y_scale=='log' and np.any(y[np.isfinite(y)]<=0):raise ValueError('对数纵轴包含非正值，请改用线性轴')
            kw={'label':series.label or series.y}
            palette=PALETTE
            kw['color']=palette.get(series.color,list(palette.values())[spec.series.index(series)%len(palette)])
            marker={'none':'','circle':'o','square':'s','triangle':'^','cross':'x','point':'.'}[series.marker]
            if series.kind=='scatter':artist=ax.scatter(x,y,s=series.marker_size**2,marker=marker or 'o',**kw)
            elif series.kind=='errorbar':artist=ax.errorbar(x,y,yerr=np.array(a.values[series.error],dtype=float),capsize=3,marker=marker,markersize=series.marker_size,linewidth=series.linewidth,**kw).lines[0]
            elif series.kind=='heatmap':
                z=np.array(a.values[series.z],dtype=float);xs=np.unique(x);ys=np.unique(y)
                if not np.all(np.isfinite(x)) or not np.all(np.isfinite(y)) or len(xs)*len(ys)!=len(z):raise ValueError('热图要求完整的矩形数值网格')
                grid=np.full((len(ys),len(xs)),np.nan);seen=set()
                for xx,yy,zz in zip(x,y,z):
                    key=(float(xx),float(yy))
                    if key in seen:raise ValueError('热图存在重复坐标')
                    seen.add(key);grid[np.searchsorted(ys,yy),np.searchsorted(xs,xx)]=zz
                image=ax.pcolormesh(xs,ys,grid,shading='auto');figure.colorbar(image,ax=ax,label=series.z+' ('+units[series.z]+')')
                artist=image
            else:artist=ax.plot(x,y,linewidth=series.linewidth,linestyle={'solid':'-','dashed':'--','dotted':':','dashdot':'-.'}[series.linestyle],marker=marker,markersize=series.marker_size,**kw)[0]
            artist.set_picker(5);artist._epitaxy_series_index=spec.series.index(series)
            names={'z_nm':'生长方向 z','ec_ev':'能量 E','ev_ev':'能量 E','phi_v':'电势 φ'}
            labels={c.key:c.label or names.get(c.key,c.key) for c in a.columns}
            ax.set(xlabel=labels[series.x]+' ('+units[series.x]+')',ylabel=labels[series.y]+' ('+units[series.y]+')',xscale=spec.x_scale,yscale=spec.y_scale)
            if spec.grid:ax.grid(True,alpha=.2)
            else:ax.grid(False)
        for ax in axes:
            style_axes(ax,grid=spec.grid)
            for label in [*ax.get_xticklabels(),*ax.get_yticklabels(),ax.xaxis.label,ax.yaxis.label]:label.set_fontfamily(families);label.set_fontsize(spec.font_size)
            if spec.legend and ax.get_legend_handles_labels()[0]:ax.legend(prop={'family':families,'size':spec.font_size},frameon=False,handlelength=2.2)
        for axis in spec.axes:
            ax=axes[axis.panel];series=next(s for s in spec.series if s.panel==axis.panel);asset=assets[series.data_id]
            units={c.key:c.unit for c in asset.columns}
            if axis.x_label:ax.set_xlabel(axis.x_label+' ('+units[series.x]+')',fontfamily=families,fontsize=spec.font_size)
            if axis.y_label:ax.set_ylabel(axis.y_label+' ('+units[series.y]+')',fontfamily=families,fontsize=spec.font_size)
            ax.set_xlim(left=axis.x_min,right=axis.x_max);ax.set_ylim(bottom=axis.y_min,top=axis.y_max)
        for annotation in spec.annotations:
            ax=axes[annotation.panel]
            if annotation.kind=='hline':ax.axhline(annotation.y,color='#777770',linestyle='--',linewidth=.8)
            elif annotation.kind=='vline':ax.axvline(annotation.x,color='#777770',linestyle='--',linewidth=.8)
            if annotation.text:ax.annotate(annotation.text,(annotation.x,annotation.y),xytext=(4,4),textcoords='offset points',fontfamily=families,fontsize=spec.font_size,color='#555550')
        if spec.caption:figure.supxlabel(spec.caption,fontfamily=families,fontsize=max(7,spec.font_size-1))
    figure.epitaxy_metadata={'requested_font':spec.font,'resolved_font':resolved,'font_path':actual,'font_substituted':resolved!=spec.font,
                             'data_hashes':[a.content_hash for a in assets.values()]}
    return figure


def export_figure(figure,format,path,*,metadata=None,dpi=300):
    if format not in {'svg','pdf','png','tiff'}:raise ValueError('Unsupported export format')
    if not 72<=dpi<=1200:raise ValueError('DPI must be between 72 and 1200')
    with mpl.rc_context({'svg.fonttype':'none','pdf.fonttype':42,'text.usetex':False}):
        figure.savefig(path,format=format,dpi=dpi)
    if metadata is not None:
        import json
        from pathlib import Path
        Path(str(path)+'.metadata.json').write_text(json.dumps(dict(metadata,render=getattr(figure,'epitaxy_metadata',{})),ensure_ascii=False,allow_nan=False,indent=2),encoding='utf-8')
