"""Fit the figure's physical aspect inside a native viewport without stretching."""
from PySide6 import QtWidgets as W


class FigureViewport(W.QWidget):
    def __init__(self,canvas,parent=None):
        super().__init__(parent);self.canvas=canvas;canvas.setParent(self);self.ratio=1.5;self.setMinimumSize(180,140)
        self.setStyleSheet('background:#eeeee9;')

    def fit(self,width_mm=None,height_mm=None):
        if width_mm is not None:self.ratio=width_mm/height_mm
        width=max(1,self.width());height=max(1,self.height())
        if width/height>self.ratio:width=max(1,round(height*self.ratio))
        else:height=max(1,round(width/self.ratio))
        self.canvas.setGeometry((self.width()-width)//2,(self.height()-height)//2,width,height)
        figure=self.canvas.figure;ratio=self.canvas.device_pixel_ratio
        # Replacing a Figure may leave the same QWidget geometry, so Qt emits no
        # resize event. Explicitly synchronize Agg pixels with the backing surface.
        figure.set_size_inches(width*ratio/figure.dpi,height*ratio/figure.dpi,forward=False)

    def resizeEvent(self,event):
        super().resizeEvent(event);self.fit();self.canvas.draw_idle()
