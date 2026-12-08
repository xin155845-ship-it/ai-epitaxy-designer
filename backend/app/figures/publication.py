"""Shared publication appearance; never transforms or smooths numerical data."""
PALETTE={'black':'#303030','red':'#a24d43','green':'#426e60','purple':'#796089','orange':'#a37e35','blue':'#4d6a80'}


def font_families(primary='Arial'):
    return list(dict.fromkeys([primary,'Microsoft YaHei','DejaVu Sans']))


def style_axes(ax,*,grid=False):
    ax.set_facecolor('white');ax.set_axisbelow(True)
    for spine in ax.spines.values():
        spine.set_visible(True);spine.set_color('#303030');spine.set_linewidth(.65)
    ax.tick_params(which='both',direction='in',top=True,right=True,colors='#303030',width=.65,length=3.5)
    ax.grid(grid,**({'color':'#deded9','linewidth':.5,'alpha':.6} if grid else {}))
