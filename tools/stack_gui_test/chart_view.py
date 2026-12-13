from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QPainter
from PySide6.QtWidgets import QGraphicsView


class ChartView(QGraphicsView):
    def __init__(self, scene):
        super().__init__(scene)

        self.setBackgroundBrush(
            QBrush(QColor("#202020"))
        )

        self.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )

        # Увеличенный график выше окна: прокрутка по вертикали
        self.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )

        self.setDragMode(
            QGraphicsView.DragMode.RubberBandDrag
        )

        self.setTransformationAnchor(
            QGraphicsView.ViewportAnchor.AnchorUnderMouse
        )

        self.setRenderHint(
            QPainter.RenderHint.Antialiasing,
            False,
        )

    def wheelEvent(self, event):
        # Колесо - прокрутка по вертикали, Ctrl + колесо - масштаб вида
        if not (
            event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            super().wheelEvent(event)
            return

        if event.angleDelta().y() > 0:
            factor = 1.15
        else:
            factor = 1 / 1.15

        self.scale(factor, factor)

