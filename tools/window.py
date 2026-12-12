"""The window for make-sheet.py and make-art.py. Run either without arguments to open it."""
import importlib.util
import queue
import sys
import threading
import time
import zlib
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QPointF, QProcess, QProcessEnvironment, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor, QDesktopServices, QIcon, QKeySequence, QPainter, QPainterPath, QPen, QPixmap, QShortcut,
)
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPlainTextEdit, QPushButton, QSizePolicy, QTabWidget, QVBoxLayout, QWidget,
)

ROOT = Path(__file__).resolve().parent.parent
PREVIEWS = ROOT / "work" / "previews"
SIZE = 900                        # pixels of a preview, for 120 mm
LABEL, HOLE = 58.74, 7.5          # radius of the label and its hole in mm
PAGE_W, PAGE_H = 215.9, 279.4     # US Letter in mm
CENTRES = [QPointF(107.95, 76.2), QPointF(107.95, 203.2)]


def script(name):
    """Load make-sheet.py or make-art.py as a module."""
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), ROOT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def title(name):
    """skies-of-arcadia-disc-1 -> Skies of Arcadia Disc 1"""
    words = [w if w in ("of", "the", "and") else w.upper() if w == "cd" else w.capitalize() for w in name.split("-")]
    return " ".join(words)


def label_shape(centre, scale=1.0):
    """The label as it comes off the sheet, hole included."""
    path = QPainterPath()
    path.addEllipse(centre, LABEL * scale, LABEL * scale)
    path.addEllipse(centre, HOLE * scale, HOLE * scale)
    return path


def icon(art, size=256):
    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    shape = label_shape(QPointF(size / 2, size / 2), size / 120)
    if art:
        p.setClipPath(shape)
        p.drawPixmap(QRectF(0, 0, size, size), art, QRectF(art.rect()))
        p.setClipping(False)
    p.setPen(QPen(QColor(128, 128, 128, 150), 1.5))
    p.drawPath(shape)
    p.end()
    result = QIcon(out)
    result.addPixmap(out, QIcon.Mode.Selected)     # no tint
    return result


class Sheet(QWidget):
    """The label sheet. Click a label to choose where the next disc goes, or drop a disc on it."""
    dropped = Signal(int, object)

    def __init__(self, tab):
        super().__init__()
        self.tab, self.slots, self.chosen = tab, [None, None], 0
        self.setAcceptDrops(True)
        self.setMinimumSize(330, 427)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def layout_(self):
        k = min((self.width() - 4) / PAGE_W, (self.height() - 4) / PAGE_H)
        return k, (self.width() - k * PAGE_W) / 2, (self.height() - k * PAGE_H) / 2

    def slot_at(self, pos):
        return int(pos.y() > self.height() / 2)

    def choose(self, i):
        self.chosen = i
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        k, x, y = self.layout_()
        p.translate(x, y)
        p.scale(k, k)
        p.setPen(QPen(QColor(128, 128, 128), 0.3))
        p.setBrush(QColor("white"))
        p.drawRect(QRectF(0, 0, PAGE_W, PAGE_H))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i, centre in enumerate(CENTRES):
            art = self.tab.art.get(self.slots[i])
            shape = label_shape(centre)
            if art:
                p.save()
                p.setClipPath(shape)
                p.drawPixmap(QRectF(centre.x() - 60, centre.y() - 60, 120, 120), art, QRectF(art.rect()))
                p.restore()
            p.setPen(QPen(QColor(190, 190, 190), 0.3))
            p.drawPath(shape)
            if i == self.chosen:
                p.setPen(QPen(self.palette().highlight().color(), 1.2))
                p.drawEllipse(centre, LABEL + 1.6, LABEL + 1.6)

    def mousePressEvent(self, e):
        self.choose(self.slot_at(e.position()))

    def dragEnterEvent(self, e):
        files = [u.toLocalFile() for u in e.mimeData().urls()]
        if e.source() is self.tab.list or any(f.lower().endswith(".svg") for f in files):
            e.setDropAction(Qt.DropAction.CopyAction)
            e.accept()

    def dragMoveEvent(self, e):
        self.choose(self.slot_at(e.position()))
        e.setDropAction(Qt.DropAction.CopyAction)
        e.accept()

    def dropEvent(self, e):
        if e.source() is self.tab.list:
            svg = self.tab.list.currentItem().data(Qt.ItemDataRole.UserRole)
        else:
            svg = next(u.toLocalFile() for u in e.mimeData().urls() if u.toLocalFile().lower().endswith(".svg"))
        e.setDropAction(Qt.DropAction.CopyAction)
        e.accept()
        self.dropped.emit(self.slot_at(e.position()), svg)


class SheetTab(QWidget):
    rendered = Signal(str, object, str)     # svg, version, problem
    saved = Signal(str, str)                # pdf, problem

    def __init__(self):
        super().__init__()
        self.maker = script("make-sheet")
        self.art, self.versions, self.extra = {}, {}, []     # art and versions by SVG path
        self.jobs = queue.Queue()

        self.list = QListWidget()
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setIconSize(QSize(130, 130))
        self.list.setGridSize(QSize(164, 190))
        self.list.setWordWrap(True)
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setDragEnabled(True)
        self.list.setMinimumWidth(360)
        self.list.itemClicked.connect(lambda item: self.put(item.data(Qt.ItemDataRole.UserRole)))
        enter = QShortcut(QKeySequence(Qt.Key.Key_Return), self.list, context=Qt.ShortcutContext.WidgetShortcut)
        enter.activated.connect(lambda: self.list.currentItem() and self.put(
            self.list.currentItem().data(Qt.ItemDataRole.UserRole)))
        self.sheet = Sheet(self)
        self.sheet.dropped.connect(lambda i, svg: self.put(svg, i))
        other = QPushButton(QIcon.fromTheme("document-open"), "Other SVG...")
        other.clicked.connect(self.open_other)
        self.save = QPushButton(QIcon.fromTheme("document-save"), "Make sheet")
        self.save.setEnabled(False)
        self.save.clicked.connect(self.make)

        left, right, row = QVBoxLayout(), QVBoxLayout(), QHBoxLayout(self)
        left.addWidget(self.list)
        left.addWidget(other, 0, Qt.AlignmentFlag.AlignLeft)
        right.addWidget(self.sheet)
        right.addWidget(self.save)
        row.addLayout(left, 3)
        row.addLayout(right, 2)

        self.rendered.connect(self.show_art)
        self.saved.connect(self.show_saved)
        QApplication.instance().applicationStateChanged.connect(
            lambda state: state == Qt.ApplicationState.ApplicationActive and self.refresh())
        self.worker = threading.Thread(target=self.work, daemon=True)
        self.worker.start()
        self.refresh()

    def refresh(self):
        """Pick up new, changed and deleted discs. Runs whenever you come back to the window."""
        known = {str(p): title(n) for n, p in self.maker.discs().items()}
        known |= {p: Path(p).stem for p in self.extra if p not in known and Path(p).is_file()}
        rows = {self.list.item(i).data(Qt.ItemDataRole.UserRole): i for i in range(self.list.count())}
        for svg in sorted(set(rows) - set(known), key=rows.get, reverse=True):
            self.list.takeItem(rows[svg])
            self.art.pop(svg, None)
            self.versions.pop(svg, None)
            self.sheet.slots = [None if s == svg else s for s in self.sheet.slots]
        for svg, name in known.items():
            if svg not in rows:
                item = QListWidgetItem(icon(None), name)
                item.setData(Qt.ItemDataRole.UserRole, svg)
                self.list.addItem(item)
            s = Path(svg).stat()
            version = (s.st_mtime_ns, s.st_size)
            if self.versions.get(svg) != version:
                self.versions[svg] = version
                self.jobs.put(("preview", svg, version))
        self.sheet_changed()

    def sheet_changed(self):
        self.save.setEnabled(all(self.sheet.slots) and self.save.text() == "Make sheet")
        self.sheet.update()

    def put(self, svg, slot=None):
        """Put a disc on a label. The first one goes on both."""
        if svg not in self.versions:
            if svg not in self.extra:
                self.extra.append(svg)
            self.refresh()
        slot = self.sheet.chosen if slot is None else slot
        if not any(self.sheet.slots):
            self.sheet.slots = [svg, svg]
            self.sheet.choose(1)
        else:
            self.sheet.slots[slot] = svg
            self.sheet.choose(1 - slot)
        self.sheet_changed()

    def open_other(self):
        svg, _ = QFileDialog.getOpenFileName(self, "Open a 120 mm disc SVG", str(ROOT / "output"), "SVG (*.svg)")
        if svg:
            self.put(svg)

    def make(self):
        self.save.setText("Making sheet...")
        self.save.setEnabled(False)
        self.jobs.put(("sheet", list(self.sheet.slots), None))

    # These run in the background, one at a time. Firefox needs a few seconds per disc.

    def work(self):
        while (job := self.jobs.get()) is not None:
            kind, what, version = job
            problem, out = "", ""
            try:
                if kind == "sheet":
                    out = str(self.maker.make([self.maker.find(svg) for svg in what]))
                else:
                    self.preview(what, version)
            except (Exception, SystemExit) as e:
                problem = str(e) or type(e).__name__
            if kind == "sheet":
                self.saved.emit(out, problem)
            else:
                self.rendered.emit(what, version, problem)

    def preview_file(self, svg, version):
        return PREVIEWS / f"{zlib.crc32(svg.encode()):08x}-{version[0]}-{version[1]}.png"

    def preview(self, svg, version):
        file = self.preview_file(svg, version)
        if not file.exists():
            art, _ = self.maker.render(Path(svg))
            PREVIEWS.mkdir(parents=True, exist_ok=True)
            for old in PREVIEWS.glob(f"{file.name[:8]}-*.png"):
                old.unlink()
            Image.fromarray(art).resize((SIZE, SIZE), Image.LANCZOS).save(file)

    def show_art(self, svg, version, problem):
        if self.versions.get(svg) != version:
            return
        if problem:
            QMessageBox.warning(self, "Can't show this disc", problem)
            return
        self.art[svg] = QPixmap(str(self.preview_file(svg, version)))
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.ItemDataRole.UserRole) == svg:
                self.list.item(i).setIcon(icon(self.art[svg]))
        self.sheet.update()

    def show_saved(self, pdf, problem):
        self.save.setText("Make sheet")
        self.sheet_changed()
        if problem:
            QMessageBox.warning(self, "No sheet made", problem)
        elif not QDesktopServices.openUrl(QUrl.fromLocalFile(pdf)):
            QMessageBox.information(self, "Sheet saved", pdf)

    def finish(self):
        """Finish a sheet that's being made, but skip the previews."""
        todo = []
        while True:
            try:
                todo.append(self.jobs.get_nowait())
            except queue.Empty:
                break
        for job in todo:
            if job[0] == "sheet":
                self.jobs.put(job)
        self.jobs.put(None)
        self.worker.join()


class Picture(QWidget):
    """Shows a picture as large as fits."""

    def __init__(self):
        super().__init__()
        self.pixmap = None

    def paintEvent(self, _):
        if self.pixmap:
            size = QSize(self.pixmap.size()).scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawPixmap(QRectF((self.width() - size.width()) / 2, (self.height() - size.height()) / 2,
                                size.width(), size.height()), self.pixmap, QRectF(self.pixmap.rect()))


class ScanField(QLineEdit):
    """The scan to give the agent: a picture dropped here or anywhere on the tab, or a typed path or link."""

    def __init__(self, pictures):
        super().__init__(placeholderText="Drop a picture of the disc here, or leave it empty and the agent finds one")
        self.pictures = pictures
        self.setClearButtonEnabled(True)

    def found(self, mime):
        """A picture file or a web link in what's being dragged, or None."""
        for url in mime.urls():
            if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in self.pictures:
                return url.toLocalFile()
            if url.scheme() in ("http", "https"):
                return url.toString()
        return None

    def dragEnterEvent(self, e):
        if self.isEnabled() and self.found(e.mimeData()):
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        self.dragEnterEvent(e)

    def dropEvent(self, e):
        if self.isEnabled() and (found := self.found(e.mimeData())):
            self.setText(found)
            e.acceptProposedAction()


class ArtTab(QWidget):
    """Runs make-art.py and shows the art while the agent works on it."""
    done = Signal()

    def __init__(self):
        super().__init__()
        self.maker = script("make-art")
        self.line, self.began, self.shown = "", 0, None
        self.game = QLineEdit(placeholderText="Name of the game")
        self.game.setClearButtonEnabled(True)
        self.game.textChanged.connect(self.update_buttons)
        self.game.returnPressed.connect(self.start)
        self.model, self.effort = QComboBox(), QComboBox()
        for name, model in self.maker.MODELS.items():
            self.model.addItem(name, model)
        self.model.setCurrentIndex(self.model.findData(self.maker.MODEL))
        self.effort.addItems(self.maker.EFFORTS)
        self.effort.setCurrentText(self.maker.EFFORT)
        self.go = QPushButton(QIcon.fromTheme("media-playback-start"), "Make art")
        self.go.clicked.connect(self.start)
        self.stop = QPushButton(QIcon.fromTheme("media-playback-stop"), "Stop")
        self.stop.clicked.connect(self.ask_stop)
        self.scan = ScanField(self.maker.PICTURES)
        self.scan.textChanged.connect(self.show_scan)
        self.scan.returnPressed.connect(self.start)
        self.picture, self.status = Picture(), QLabel(textFormat=Qt.TextFormat.PlainText)
        self.log = QPlainTextEdit(readOnly=True)
        self.setAcceptDrops(True)     # a picture dropped anywhere on the tab goes in the scan field

        row, col = QHBoxLayout(), QVBoxLayout(self)
        row.addWidget(self.game, 1)
        for text, box in (("Model:", self.model), ("Effort:", self.effort)):
            row.addWidget(QLabel(text))
            row.addWidget(box)
        row.addWidget(self.go)
        row.addWidget(self.stop)
        col.addLayout(row)
        scan_row = QHBoxLayout()
        scan_row.addWidget(QLabel("Scan:"))
        scan_row.addWidget(self.scan, 1)
        col.addLayout(scan_row)
        col.addWidget(self.picture, 3)
        col.addWidget(self.log, 2)
        col.addWidget(self.status)

        self.process = QProcess(self)
        self.process.setWorkingDirectory(str(ROOT))
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("MAKE_ART_STATUS", "1")
        env.insert("PYTHONUNBUFFERED", "1")
        env.insert("PYTHONIOENCODING", "utf-8")
        self.process.setProcessEnvironment(env)
        self.process.readyReadStandardOutput.connect(self.read)
        self.process.finished.connect(self.finished)
        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self.tick)
        self.update_buttons()

    def running(self):
        return self.process.state() != QProcess.ProcessState.NotRunning

    def update_buttons(self):
        busy = self.running()
        self.go.setEnabled(not busy and bool(self.game.text().strip()))
        self.stop.setEnabled(busy)
        for box in (self.game, self.model, self.effort, self.scan):
            box.setEnabled(not busy)

    def start(self):
        game = self.game.text().strip()
        if self.running() or not game:
            return
        self.log.clear()
        self.output, self.line, self.began, self.shown = b"", "", time.time(), None
        self.picture.pixmap = None
        self.picture.update()
        scan = self.scan_given()
        self.process.start(sys.executable, [str(ROOT / "make-art.py"), "--model", self.model.currentData(),
                                            "--effort", self.effort.currentText(),
                                            *(["--scan", scan] if scan else []), "--", game])
        self.timer.start()
        self.update_buttons()
        self.tick()

    def read(self):
        """Whole lines go in the log. The last, unfinished one is the status: it keeps replacing itself."""
        self.output += bytes(self.process.readAllStandardOutput())
        *lines, rest = self.output.split(b"\n")
        self.output = rest
        for text in lines:
            self.log.appendPlainText(text.decode(errors="replace").split("\r\033[K")[-1])
        self.line = rest.decode(errors="replace").split("\r\033[K")[-1].strip()
        self.tick()

    def tick(self):
        s = int(time.time() - self.began)
        self.status.setText(f"{s // 60}:{s % 60:02}  {self.line}")
        # The agent names its own work folder, so show the newest picture of this run.
        found = [(p.stat().st_mtime, p.stat().st_size, p) for p in (ROOT / "work").glob("*/compare.png")]
        newest = max((f for f in found if f[0] >= self.began), default=None)
        if newest and newest != self.shown:
            pixmap = QPixmap(str(newest[2]))
            if not pixmap.isNull():
                self.shown, self.picture.pixmap = newest, pixmap
                self.picture.update()

    def scan_given(self):
        """A link as it is, or the file's full path: make-art.py runs in the repo folder, and must get
        the same file the preview shows."""
        text = self.scan.text().strip()
        if not text or text.startswith(("http://", "https://")):
            return text
        return str(Path(text).expanduser().resolve())

    def show_scan(self, text):
        """Show a scan file before the run starts. During a run the art takes its place."""
        if self.running():
            return
        path = Path(text.strip()).expanduser()
        pixmap = QPixmap(str(path)) if text.strip() and path.is_file() else None
        self.picture.pixmap = pixmap if pixmap and not pixmap.isNull() else None
        self.picture.update()

    def dragEnterEvent(self, e):
        self.scan.dragEnterEvent(e)

    def dragMoveEvent(self, e):
        self.scan.dragMoveEvent(e)

    def dropEvent(self, e):
        self.scan.dropEvent(e)

    def ask_stop(self):
        """Returns True if the agent is stopped."""
        if self.running() and QMessageBox.question(
                self, "Stop the agent?", "The agent is still working. Stop it?") == QMessageBox.StandardButton.Yes:
            self.process.terminate()     # make-art.py passes it on to the agent
            self.process.waitForFinished(15000)
        return not self.running()

    def finished(self):
        self.read()
        if self.output:
            self.log.appendPlainText(self.output.decode(errors="replace").split("\r\033[K")[-1])
        self.timer.stop()
        self.status.clear()
        self.update_buttons()
        QApplication.alert(self)
        self.done.emit()


class Window(QTabWidget):
    def __init__(self, tab):
        super().__init__()
        self.setWindowTitle("Dreamcast art")
        self.sheet, self.art = SheetTab(), ArtTab()
        self.addTab(self.sheet, "Label sheet")
        self.addTab(self.art, "New art")
        self.art.done.connect(self.sheet.refresh)
        self.setCurrentIndex(tab)
        self.resize(1040, 780)

    def closeEvent(self, e):
        if not self.art.ask_stop():
            e.ignore()
            return
        self.hide()
        self.sheet.finish()
        e.accept()


def run(tab=0):
    (ROOT / "output").mkdir(exist_ok=True)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Dreamcast art")
    app.setWindowIcon(QIcon(str(ROOT / "tools" / "logos" / "dreamcast-swirl.svg")))
    window = Window(tab)
    window.show()
    return app.exec()
