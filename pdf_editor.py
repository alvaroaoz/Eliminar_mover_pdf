#!/usr/bin/env python3
"""
Editor PDF - Organizador de Expedientes y Demandas
"""

import sys
import os
from pathlib import Path
from typing import Optional

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QHBoxLayout, QVBoxLayout,
    QSplitter, QListWidget, QListWidgetItem, QAbstractItemView,
    QScrollArea, QLabel, QToolBar, QAction, QStatusBar,
    QMenu, QFileDialog, QMessageBox, QProgressBar, QShortcut,
    QStyle,
)
from PyQt5.QtCore import (
    Qt, QSize, QRunnable, QThreadPool, pyqtSignal, QObject, QTimer,
)
from PyQt5.QtGui import (
    QPixmap, QIcon, QKeySequence, QFont, QColor, QPalette, QPainter,
)

import fitz       # PyMuPDF
import pikepdf

THUMB_W = 160
THUMB_H = 210
RENDER_SCALE_THUMB = 1.2
RENDER_SCALE_VIEW  = 2.0


# ──────────────────────────────────────────────────────────────
# Background thumbnail renderer
# ──────────────────────────────────────────────────────────────

class ThumbSignals(QObject):
    ready = pyqtSignal(int, QPixmap)


class ThumbWorker(QRunnable):
    def __init__(self, pdf_path: str, page_index: int, extra_rotation: int):
        super().__init__()
        self.pdf_path     = pdf_path
        self.page_index   = page_index
        self.extra_rotation = extra_rotation
        self.signals      = ThumbSignals()
        self.setAutoDelete(True)

    def run(self):
        try:
            doc = fitz.open(self.pdf_path)
            if self.page_index < len(doc):
                page = doc[self.page_index]
                mat  = fitz.Matrix(RENDER_SCALE_THUMB, RENDER_SCALE_THUMB)
                if self.extra_rotation:
                    mat = mat.prerotate(self.extra_rotation)
                pix    = page.get_pixmap(matrix=mat, alpha=False)
                pixmap = QPixmap()
                pixmap.loadFromData(pix.tobytes("png"))
                self.signals.ready.emit(self.page_index, pixmap)
            doc.close()
        except Exception as e:
            print(f"[ThumbWorker] page {self.page_index}: {e}")


# ──────────────────────────────────────────────────────────────
# Thumbnail list item  —  number drawn on image
# ──────────────────────────────────────────────────────────────

class PageItem(QListWidgetItem):
    def __init__(self, source_index: int):
        super().__init__()
        self.source_index    = source_index
        self.extra_rotation  = 0
        self._raw_pixmap: Optional[QPixmap] = None
        self._display_number = source_index + 1

        self.setText("")   # number is rendered on the icon itself
        self.setTextAlignment(Qt.AlignCenter)
        self.setSizeHint(QSize(THUMB_W + 16, THUMB_H + 16))

        # show placeholder while thumbnail loads
        self._draw_placeholder()

    # ── public API ───────────────────────────────────────────

    def set_pixmap(self, pixmap: QPixmap):
        self._raw_pixmap = pixmap
        self._render_icon()

    def set_number(self, n: int):
        self._display_number = n
        self._render_icon()

    # ── internal rendering ───────────────────────────────────

    def _draw_placeholder(self):
        canvas = QPixmap(THUMB_W, THUMB_H)
        canvas.fill(QColor("#d0d0d0"))
        p = QPainter(canvas)
        p.setPen(QColor("#888"))
        f = QFont()
        f.setPointSize(9)
        p.setFont(f)
        p.drawText(canvas.rect(), Qt.AlignCenter, "Cargando…")
        p.end()
        self.setIcon(QIcon(canvas))

    def _render_icon(self):
        if self._raw_pixmap is None or self._raw_pixmap.isNull():
            return

        # scale page image to fit thumbnail area (leave 24 px for number strip)
        img_area_h = THUMB_H - 24
        scaled = self._raw_pixmap.scaled(
            THUMB_W, img_area_h,
            Qt.KeepAspectRatio, Qt.SmoothTransformation
        )

        canvas = QPixmap(THUMB_W, THUMB_H)
        canvas.fill(QColor("#f0f0f0"))
        p = QPainter(canvas)

        # center page image horizontally, top-aligned with small margin
        x = (THUMB_W - scaled.width()) // 2
        p.drawPixmap(x, 4, scaled)

        # number strip at bottom
        strip_y = THUMB_H - 24
        p.fillRect(0, strip_y, THUMB_W, 24, QColor(30, 41, 59, 220))   # dark blue
        p.setPen(QColor("white"))
        f = QFont()
        f.setBold(True)
        f.setPointSize(10)
        p.setFont(f)
        p.drawText(0, strip_y, THUMB_W, 24,
                   Qt.AlignCenter, f"Pág. {self._display_number}")
        p.end()

        self.setIcon(QIcon(canvas))


# ──────────────────────────────────────────────────────────────
# Thumbnail panel (left)  —  handles both file drops and internal reorder
# ──────────────────────────────────────────────────────────────

class ThumbnailPanel(QListWidget):
    reordered    = pyqtSignal()
    file_dropped = pyqtSignal(str)   # path to a PDF dropped from outside

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setViewMode(QListWidget.IconMode)
        self.setIconSize(QSize(THUMB_W, THUMB_H))
        self.setGridSize(QSize(THUMB_W + 20, THUMB_H + 20))
        self.setMovement(QListWidget.Snap)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setResizeMode(QListWidget.Adjust)
        self.setWrapping(True)
        self.setSpacing(6)
        self.setUniformItemSizes(True)
        self.setAcceptDrops(True)       # needed to receive external file drops
        self.setStyleSheet("""
            QListWidget {
                background: #3c3c3c;
                border: none;
                padding: 8px;
            }
            QListWidget::item {
                background: #ffffff;
                border: 2px solid #555;
                border-radius: 4px;
                margin: 3px;
            }
            QListWidget::item:selected {
                background: #dbeafe;
                border: 2px solid #2563eb;
            }
            QListWidget::item:hover:!selected {
                border: 2px solid #93c5fd;
            }
        """)

    # ── drag-enter: accept PDF files from outside ─────────────

    def dragEnterEvent(self, event):
        if self._has_pdf_url(event):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)   # internal item drag

    def dragMoveEvent(self, event):
        if self._has_pdf_url(event):
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        if self._has_pdf_url(event):
            pdfs = [u.toLocalFile() for u in event.mimeData().urls()
                    if u.toLocalFile().lower().endswith(".pdf")]
            if pdfs:
                event.acceptProposedAction()
                self.file_dropped.emit(pdfs[0])
        else:
            # internal item reorder
            super().dropEvent(event)
            self._renumber()
            self.reordered.emit()

    # ── helpers ───────────────────────────────────────────────

    @staticmethod
    def _has_pdf_url(event) -> bool:
        if not event.mimeData().hasUrls():
            return False
        return any(u.toLocalFile().lower().endswith(".pdf")
                   for u in event.mimeData().urls())

    def _renumber(self):
        for i in range(self.count()):
            item = self.item(i)
            if isinstance(item, PageItem):
                item.set_number(i + 1)


# ──────────────────────────────────────────────────────────────
# Page viewer (right)
# ──────────────────────────────────────────────────────────────

class PageViewer(QScrollArea):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignCenter)
        self.setStyleSheet("background: #606060; border: none;")
        self._zoom: float = 1.0
        self._pixmap: Optional[QPixmap] = None

        self._label = QLabel()
        self._label.setAlignment(Qt.AlignCenter)
        self._label.setStyleSheet("background: transparent;")
        self.setWidget(self._label)
        self.setWidgetResizable(False)

        self._hint = QLabel(
            "Arrastre un PDF aquí\no use Ctrl+O para abrirlo", self
        )
        self._hint.setAlignment(Qt.AlignCenter)
        self._hint.setStyleSheet(
            "color: #ccc; font-size: 17px; background: transparent;"
        )
        self._hint.setAttribute(Qt.WA_TransparentForMouseEvents)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._hint.setGeometry(self.viewport().rect())

    def set_page(self, pixmap: Optional[QPixmap]):
        self._pixmap = pixmap
        if pixmap and not pixmap.isNull():
            self._hint.hide()
            self._zoom = 1.0
            self._refresh()
        else:
            self._label.clear()
            self._hint.show()

    def _refresh(self):
        if not self._pixmap or self._pixmap.isNull():
            return
        w = int(self._pixmap.width()  * self._zoom)
        h = int(self._pixmap.height() * self._zoom)
        scaled = self._pixmap.scaled(w, h, Qt.KeepAspectRatio,
                                     Qt.SmoothTransformation)
        self._label.setPixmap(scaled)
        self._label.resize(scaled.size())

    def zoom_in(self):
        self._zoom = min(self._zoom * 1.25, 5.0)
        self._refresh()

    def zoom_out(self):
        self._zoom = max(self._zoom / 1.25, 0.15)
        self._refresh()

    def zoom_fit(self):
        if not self._pixmap or self._pixmap.isNull():
            return
        vw = self.viewport().width()  - 20
        vh = self.viewport().height() - 20
        self._zoom = min(vw / self._pixmap.width(), vh / self._pixmap.height())
        self._refresh()

    def zoom_reset(self):
        self._zoom = 1.0
        self._refresh()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            if event.angleDelta().y() > 0:
                self.zoom_in()
            else:
                self.zoom_out()
        else:
            super().wheelEvent(event)


# ──────────────────────────────────────────────────────────────
# Main window
# ──────────────────────────────────────────────────────────────

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.pdf_path: Optional[str] = None
        self.doc: Optional[fitz.Document] = None
        self._modified = False
        self._pool = QThreadPool()
        self._pool.setMaxThreadCount(4)
        self._pending_thumbs: set = set()
        self._loaded_count: int = 0

        self.setWindowTitle("Editor PDF — Expedientes")
        self.setMinimumSize(1100, 680)
        self.resize(1400, 820)
        self.setAcceptDrops(True)   # accept PDF files dropped on the window

        self._build_ui()
        self._build_menu()
        self._build_toolbar()
        self._build_shortcuts()

    # ── UI layout ────────────────────────────────────────────

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.splitter = QSplitter(Qt.Horizontal)

        # Left: thumbnail panel + header
        left = QWidget()
        left.setMinimumWidth(180)
        left.setMaximumWidth(520)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(0)

        self.info_bar = QLabel("Sin documento — arrastre un PDF aquí")
        self.info_bar.setAlignment(Qt.AlignCenter)
        self.info_bar.setFixedHeight(28)
        self.info_bar.setStyleSheet(
            "background:#2563eb; color:white; font-weight:bold; font-size:12px;"
        )

        self.panel = ThumbnailPanel()
        self.panel.currentItemChanged.connect(self._on_selection_changed)
        self.panel.reordered.connect(self._mark_modified)
        self.panel.file_dropped.connect(self._open_dropped_file)
        self.panel.setContextMenuPolicy(Qt.CustomContextMenu)
        self.panel.customContextMenuRequested.connect(self._context_menu)

        ll.addWidget(self.info_bar)
        ll.addWidget(self.panel)

        # Right: page viewer
        self.viewer = PageViewer()

        self.splitter.addWidget(left)
        self.splitter.addWidget(self.viewer)
        self.splitter.setSizes([290, 1110])
        self.splitter.setHandleWidth(4)

        root.addWidget(self.splitter)

        # Status bar
        self.status = QStatusBar()
        self.setStatusBar(self.status)
        self._progress = QProgressBar()
        self._progress.setFixedWidth(160)
        self._progress.setFixedHeight(16)
        self._progress.setTextVisible(False)
        self._progress.hide()
        self.status.addPermanentWidget(self._progress)
        self.status.showMessage("Listo. Abra un PDF con Ctrl+O o arrástrelo aquí.")

    # ── Menus ────────────────────────────────────────────────

    def _build_menu(self):
        mb = self.menuBar()

        fm = mb.addMenu("Archivo")
        self._act(fm, "Abrir PDF…",       "Ctrl+O",       self.open_pdf,
                  QStyle.SP_DialogOpenButton)
        fm.addSeparator()
        self._act(fm, "Guardar",          "Ctrl+S",       self.save_pdf,
                  QStyle.SP_DialogSaveButton)
        self._act(fm, "Guardar como…",    "Ctrl+Shift+S", self.save_pdf_as)
        fm.addSeparator()
        self._act(fm, "Cerrar documento", triggered=self.close_pdf)
        fm.addSeparator()
        self._act(fm, "Salir",            "Ctrl+Q",       self.close)

        em = mb.addMenu("Editar")
        self._act(em, "Seleccionar todo",    "Ctrl+A",    self.panel.selectAll)
        em.addSeparator()
        self._act(em, "Rotar izquierda 90°", "Ctrl+L",
                  lambda: self.rotate_selected(-90))
        self._act(em, "Rotar derecha 90°",   "Ctrl+R",
                  lambda: self.rotate_selected(90))
        em.addSeparator()
        self._act(em, "Eliminar página(s)",  "Delete",    self.delete_selected)
        em.addSeparator()
        self._act(em, "Mover arriba",        "Ctrl+Up",   self.move_up)
        self._act(em, "Mover abajo",         "Ctrl+Down", self.move_down)

        vm = mb.addMenu("Vista")
        self._act(vm, "Ampliar",            "Ctrl++",  self.viewer.zoom_in)
        self._act(vm, "Reducir",            "Ctrl+-",  self.viewer.zoom_out)
        self._act(vm, "Ajustar a ventana",  "Ctrl+0",  self.viewer.zoom_fit)
        self._act(vm, "Tamaño real",        "Ctrl+1",  self.viewer.zoom_reset)

    def _act(self, menu, label, shortcut=None, triggered=None, icon_style=None):
        a = QAction(label, self)
        if shortcut:
            a.setShortcut(shortcut)
        if triggered:
            a.triggered.connect(triggered)
        if icon_style is not None:
            a.setIcon(self.style().standardIcon(icon_style))
        menu.addAction(a)
        return a

    # ── Toolbar ──────────────────────────────────────────────

    def _build_toolbar(self):
        tb = QToolBar("Principal")
        tb.setMovable(False)
        tb.setIconSize(QSize(20, 20))
        tb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        tb.setStyleSheet("""
            QToolBar {
                background: #1e293b; border: none; padding: 4px; spacing: 4px;
            }
            QToolButton {
                color: white; background: #334155; border: none;
                border-radius: 4px; padding: 5px 10px; font-size: 13px;
            }
            QToolButton:hover   { background: #475569; }
            QToolButton:pressed { background: #0f172a; }
            QToolBar::separator { background: #475569; width: 1px; margin: 4px; }
        """)
        self.addToolBar(tb)
        s = self.style()

        def btn(label, tip, fn, icon=None):
            a = QAction(label, self)
            a.setToolTip(tip)
            if icon:
                a.setIcon(s.standardIcon(icon))
            a.triggered.connect(fn)
            tb.addAction(a)
            return a

        btn("Abrir",     "Abrir PDF  Ctrl+O",          self.open_pdf,
            QStyle.SP_DialogOpenButton)
        btn("Guardar",   "Guardar  Ctrl+S",             self.save_pdf,
            QStyle.SP_DialogSaveButton)
        tb.addSeparator()
        btn("↺ Rot. izq.", "Rotar -90°  Ctrl+L",       lambda: self.rotate_selected(-90))
        btn("↻ Rot. der.", "Rotar +90°  Ctrl+R",       lambda: self.rotate_selected(90))
        tb.addSeparator()
        btn("▲ Subir",   "Mover arriba  Ctrl+↑",       self.move_up)
        btn("▼ Bajar",   "Mover abajo  Ctrl+↓",        self.move_down)
        tb.addSeparator()
        btn("✕ Eliminar","Eliminar selección  Del",     self.delete_selected,
            QStyle.SP_TrashIcon)
        tb.addSeparator()
        btn("🔍+",       "Ampliar  Ctrl++",             self.viewer.zoom_in)
        btn("🔍−",       "Reducir  Ctrl+-",             self.viewer.zoom_out)
        btn("⊡ Ajustar", "Ajustar a ventana  Ctrl+0",  self.viewer.zoom_fit)

    def _build_shortcuts(self):
        QShortcut(QKeySequence("Ctrl+="),     self, self.viewer.zoom_in)
        QShortcut(QKeySequence("Ctrl+Equal"), self, self.viewer.zoom_in)

    # ── File drag & drop on the main window ──────────────────

    def dragEnterEvent(self, event):
        if self._mime_has_pdf(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if self._mime_has_pdf(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        pdfs = [u.toLocalFile() for u in event.mimeData().urls()
                if u.toLocalFile().lower().endswith(".pdf")]
        if pdfs:
            event.acceptProposedAction()
            self._open_dropped_file(pdfs[0])

    @staticmethod
    def _mime_has_pdf(event) -> bool:
        if not event.mimeData().hasUrls():
            return False
        return any(u.toLocalFile().lower().endswith(".pdf")
                   for u in event.mimeData().urls())

    def _open_dropped_file(self, path: str):
        if not self._confirm_discard():
            return
        self._load_pdf(path)

    # ── Open / Load ──────────────────────────────────────────

    def open_pdf(self):
        if not self._confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Abrir PDF", "",
            "Archivos PDF (*.pdf);;Todos (*)"
        )
        if path:
            self._load_pdf(path)

    def _load_pdf(self, path: str):
        self._close_doc()
        try:
            self.doc      = fitz.open(path)
            self.pdf_path = path
            n             = len(self.doc)

            self.panel.clear()
            self._pending_thumbs.clear()
            self._loaded_count = 0

            for i in range(n):
                self.panel.addItem(PageItem(i))

            self.info_bar.setText(f"{Path(path).name}  —  {n} páginas")
            self.setWindowTitle(f"Editor PDF — {Path(path).name}")
            self._modified = False

            self.status.showMessage(f"Cargando miniaturas de {n} páginas…")
            self._start_thumb_loading()

            if n > 0:
                self.panel.setCurrentRow(0)

        except Exception as e:
            QMessageBox.critical(self, "Error al abrir", str(e))

    def _start_thumb_loading(self):
        n = self.panel.count()
        if n == 0:
            return
        self._progress.setRange(0, n)
        self._progress.setValue(0)
        self._progress.show()
        self._loaded_count = 0
        for i in range(n):
            item = self.panel.item(i)
            if isinstance(item, PageItem):
                self._queue_thumb(item)

    def _queue_thumb(self, item: PageItem):
        key = item.source_index
        if key in self._pending_thumbs:
            return
        self._pending_thumbs.add(key)
        w = ThumbWorker(self.pdf_path, item.source_index, item.extra_rotation)
        w.signals.ready.connect(self._on_thumb_ready)
        self._pool.start(w)

    def _on_thumb_ready(self, source_index: int, pixmap: QPixmap):
        self._pending_thumbs.discard(source_index)
        for i in range(self.panel.count()):
            item = self.panel.item(i)
            if isinstance(item, PageItem) and item.source_index == source_index:
                item.set_pixmap(pixmap)

        self._loaded_count += 1
        self._progress.setValue(self._loaded_count)
        if self._loaded_count >= self._progress.maximum():
            self._progress.hide()
            self.status.showMessage(
                f"Listo — {self.panel.count()} páginas cargadas."
            )

    # ── Selection / page view ────────────────────────────────

    def _on_selection_changed(self, current: QListWidgetItem, _prev):
        if not current or not isinstance(current, PageItem):
            return
        row = self.panel.row(current)
        n   = self.panel.count()
        self.status.showMessage(f"Página {row + 1} de {n}")
        self._show_full_page(current)

    def _show_full_page(self, item: PageItem):
        if not self.doc:
            return
        try:
            page = self.doc[item.source_index]
            mat  = fitz.Matrix(RENDER_SCALE_VIEW, RENDER_SCALE_VIEW)
            if item.extra_rotation:
                mat = mat.prerotate(item.extra_rotation)
            pix    = page.get_pixmap(matrix=mat, alpha=False)
            pixmap = QPixmap()
            pixmap.loadFromData(pix.tobytes("png"))
            self.viewer.set_page(pixmap)
            QTimer.singleShot(50, self.viewer.zoom_fit)
        except Exception as e:
            print(f"[view] {e}")

    # ── Rotate ───────────────────────────────────────────────

    def rotate_selected(self, degrees: int):
        items = self.panel.selectedItems()
        if not items:
            self.status.showMessage("Seleccione páginas para rotar.")
            return

        for item in items:
            if not isinstance(item, PageItem):
                continue
            item.extra_rotation = (item.extra_rotation + degrees) % 360
            self._pending_thumbs.discard(item.source_index)
            w = ThumbWorker(self.pdf_path, item.source_index, item.extra_rotation)

            def make_cb(it):
                def cb(_idx, pix): it.set_pixmap(pix)
                return cb

            w.signals.ready.connect(make_cb(item))
            self._pool.start(w)

        cur = self.panel.currentItem()
        if cur and isinstance(cur, PageItem) and cur in items:
            self._show_full_page(cur)

        self._mark_modified()
        sign = "+" if degrees > 0 else ""
        self.status.showMessage(
            f"{len(items)} página(s) rotada(s) {sign}{degrees}°."
        )

    # ── Delete ───────────────────────────────────────────────

    def delete_selected(self):
        items = self.panel.selectedItems()
        if not items:
            self.status.showMessage("Seleccione páginas para eliminar.")
            return

        n     = len(items)
        reply = QMessageBox.question(
            self, "Confirmar eliminación",
            f"¿Eliminar {n} página(s) seleccionada(s)?\n"
            "Cierre sin guardar si desea deshacer.",
            QMessageBox.Yes | QMessageBox.No
        )
        if reply != QMessageBox.Yes:
            return

        rows = sorted([self.panel.row(it) for it in items], reverse=True)
        for r in rows:
            self.panel.takeItem(r)

        self.panel._renumber()
        remaining = self.panel.count()
        self.info_bar.setText(
            f"{Path(self.pdf_path).name}  —  {remaining} páginas"
        )
        self._mark_modified()
        self.status.showMessage(
            f"{n} página(s) eliminada(s). {remaining} restante(s)."
        )

        if remaining > 0:
            self.panel.setCurrentRow(min(rows[-1], remaining - 1))
        else:
            self.viewer.set_page(None)

    # ── Move up / down ───────────────────────────────────────

    def move_up(self):   self._move_items(-1)
    def move_down(self): self._move_items(1)

    def _move_items(self, direction: int):
        rows = sorted([self.panel.row(it) for it in self.panel.selectedItems()])
        if not rows:
            return
        n = self.panel.count()
        if direction == -1 and rows[0] == 0:
            return
        if direction == 1 and rows[-1] == n - 1:
            return

        traverse = rows if direction == 1 else reversed(rows)
        for row in traverse:
            new_row = row + direction
            item    = self.panel.takeItem(row)
            self.panel.insertItem(new_row, item)

        self.panel.clearSelection()
        for row in rows:
            self.panel.item(row + direction).setSelected(True)
        self.panel.setCurrentRow(rows[0] + direction)

        self.panel._renumber()
        self._mark_modified()

    # ── Context menu ─────────────────────────────────────────

    def _context_menu(self, pos):
        menu = QMenu(self)
        menu.addAction("↺ Rotar izquierda 90°",  lambda: self.rotate_selected(-90))
        menu.addAction("↻ Rotar derecha 90°",    lambda: self.rotate_selected(90))
        menu.addSeparator()
        menu.addAction("▲ Mover arriba",          self.move_up)
        menu.addAction("▼ Mover abajo",           self.move_down)
        menu.addSeparator()
        menu.addAction("✕ Eliminar",              self.delete_selected)
        menu.exec_(self.panel.mapToGlobal(pos))

    # ── Save ─────────────────────────────────────────────────

    def save_pdf(self):
        if not self.pdf_path:
            return
        self._write_pdf(self.pdf_path)

    def save_pdf_as(self):
        if not self.pdf_path:
            return
        default = str(Path(self.pdf_path).parent /
                      (Path(self.pdf_path).stem + "_editado.pdf"))
        path, _ = QFileDialog.getSaveFileName(
            self, "Guardar PDF como", default, "Archivos PDF (*.pdf)"
        )
        if path:
            self._write_pdf(path)

    def _write_pdf(self, dest: str):
        pages = []
        for i in range(self.panel.count()):
            item = self.panel.item(i)
            if isinstance(item, PageItem):
                pages.append((item.source_index, item.extra_rotation))

        if not pages:
            QMessageBox.warning(self, "Sin páginas",
                                "El documento no tiene páginas.")
            return

        try:
            self.status.showMessage("Guardando…")
            QApplication.processEvents()

            with pikepdf.open(self.pdf_path) as src:
                out = pikepdf.Pdf.new()
                for src_idx, extra_rot in pages:
                    out.pages.append(src.pages[src_idx])
                    if extra_rot:
                        page     = out.pages[-1]
                        existing = int(page.get("/Rotate", 0))
                        new_rot  = (existing + extra_rot) % 360
                        if new_rot:
                            page["/Rotate"] = pikepdf.Integer(new_rot)
                        elif "/Rotate" in page:
                            del page["/Rotate"]
                out.save(dest)

            self.pdf_path  = dest
            self._modified = False
            self.setWindowTitle(f"Editor PDF — {Path(dest).name}")
            self.info_bar.setText(f"{Path(dest).name}  —  {len(pages)} páginas")
            self.status.showMessage(f"Guardado: {dest}")

        except Exception as e:
            QMessageBox.critical(self, "Error al guardar", str(e))
            self.status.showMessage("Error al guardar.")

    # ── Close helpers ────────────────────────────────────────

    def close_pdf(self):
        if self._confirm_discard():
            self._close_doc()

    def _close_doc(self):
        self._pool.clear()
        self._pending_thumbs.clear()
        if self.doc:
            self.doc.close()
            self.doc = None
        self.pdf_path  = None
        self._modified = False
        self.panel.clear()
        self.viewer.set_page(None)
        self.info_bar.setText("Sin documento — arrastre un PDF aquí")
        self.setWindowTitle("Editor PDF — Expedientes")
        self.status.showMessage("Listo. Abra un PDF con Ctrl+O o arrástrelo aquí.")
        self._progress.hide()

    def _confirm_discard(self) -> bool:
        if not self._modified:
            return True
        reply = QMessageBox.question(
            self, "Cambios sin guardar",
            "Hay cambios sin guardar. ¿Guardar antes de continuar?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel
        )
        if reply == QMessageBox.Save:
            self.save_pdf()
            return True
        return reply == QMessageBox.Discard

    def _mark_modified(self):
        if not self._modified:
            self._modified = True
            t = self.windowTitle()
            if not t.startswith("*"):
                self.setWindowTitle("* " + t)

    def closeEvent(self, event):
        if self._modified:
            reply = QMessageBox.question(
                self, "Cambios sin guardar",
                "¿Guardar los cambios antes de salir?",
                QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel
            )
            if reply == QMessageBox.Save:
                self.save_pdf()
                event.accept()
            elif reply == QMessageBox.Discard:
                event.accept()
            else:
                event.ignore()
        else:
            event.accept()


# ──────────────────────────────────────────────────────────────
# Entry point
# ──────────────────────────────────────────────────────────────

def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Editor PDF")
    app.setStyle("Fusion")

    palette = QPalette()
    palette.setColor(QPalette.Window, QColor("#f0f4f8"))
    app.setPalette(palette)

    f = QFont()
    f.setPointSize(10)
    app.setFont(f)

    window = MainWindow()
    window.show()

    if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]):
        window._load_pdf(sys.argv[1])

    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
