"""Dispose explicitly owned pyqtgraph scenes at final window/dialog shutdown."""
from shiboken6 import isValid


def close_plot_widgets(*plots):
    # QWidget.close() on a parent only hides its children. PlotWidget.close()
    # dismantles axes/proxies before cyclic GC can delete them inside a later
    # Qt graphics virtual callback. It also detaches the widget from its parent,
    # so arrange deletion explicitly and tolerate repeated owner shutdown.
    for plot in plots:
        if not isValid(plot):
            continue
        if plot.plotItem is not None:
            plot.close()
        plot.deleteLater()
