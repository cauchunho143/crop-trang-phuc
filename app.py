"""Crop Trang Phục - kéo thả ảnh, tự nhận diện và crop hàng loạt."""
import os
import queue
import sys
import threading

from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFileDialog, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
                               QProgressBar, QPushButton, QVBoxLayout, QWidget)

import core
import updater
from core import OUTFIT, OUTFIT_SHOES

STYLE = """
* { font-family: 'Segoe UI'; font-size: 14px; }
QMainWindow, QWidget#root { background: #f4f3f0; }
QLabel { color: #2b2a27; }
QLabel#hint { color: #6d6a63; }
QListWidget { background: white; border: 1px solid #d9d6cf; border-radius: 8px; padding: 6px; color: #2b2a27; }
QListWidget::item { padding: 6px; border-radius: 6px; }
QListWidget::item:selected { background: #dcebe6; color: #14342b; }
QPushButton { background: white; color: #2b2a27; border: 1px solid #cfcbc2; border-radius: 8px; padding: 8px 14px; }
QPushButton:hover { border-color: #1f6f5c; }
QPushButton:focus { border: 2px solid #1f6f5c; padding: 7px 13px; }
QPushButton:disabled { color: #a5a29a; }
QPushButton[mode="true"] { text-align: left; padding: 12px 16px; }
QPushButton[mode="true"]:checked { background: #dcebe6; border: 2px solid #1f6f5c; color: #14342b; font-weight: 600; }
QPushButton#go { background: #1f6f5c; color: white; border: none; font-weight: 600; padding: 11px 22px; }
QPushButton#go:hover { background: #185a4a; }
QPushButton#go:disabled { background: #b9c9c4; }
QProgressBar { background: #e2dfd8; border: none; border-radius: 3px; max-height: 6px; }
QProgressBar::chunk { background: #1f6f5c; border-radius: 3px; }
"""


def pixmap(im):
    im = im.convert("RGB")
    q = QImage(im.tobytes(), im.width, im.height, im.width * 3, QImage.Format_RGB888)
    return QPixmap.fromImage(q.copy())


class Item:
    def __init__(self, path):
        self.path, self.preview, self.size = path, None, None
        self.lines, self.auto, self.warn, self.error = {}, {}, {}, None


class Signals(QObject):
    detected = Signal(object, object, object, object)  # item, ảnh nhỏ, kích thước, Result | lỗi
    device = Signal(str)
    update = Signal(object, object, bool)  # bản mới | None, lỗi | None, người dùng tự bấm
    saved = Signal(object, object)  # item, lỗi | None
    export_done = Signal(str)


class Preview(QWidget):
    """Xem trước; kéo 2 đường xanh để chỉnh tay."""
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.item, self.mode, self.drag = None, OUTFIT, None
        self.setMouseTracking(True)
        self.setMinimumSize(380, 420)

    def show_item(self, item, mode):
        self.item, self.mode, self.drag = item, mode, None
        self.update()

    def ready(self):
        return self.item and self.item.preview and self.mode in self.item.lines

    def image_rect(self):
        s = self.item.preview.size().scaled(self.size() - QSize(16, 16), Qt.KeepAspectRatio)
        return QRectF((self.width() - s.width()) / 2, (self.height() - s.height()) / 2, s.width(), s.height())

    def line_y(self):
        r, h = self.image_rect(), self.item.size[1]
        return [r.top() + v / h * r.height() for v in self.item.lines[self.mode]]

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.SmoothPixmapTransform | QPainter.Antialiasing)
        if not self.ready():
            text = "Kéo thả ảnh hoặc cả thư mục vào đây"
            if self.item:
                text = self.item.error or "Đang nhận diện..."
            else:
                p.setPen(QPen(QColor("#b4b0a6"), 2, Qt.DashLine))
                p.drawRoundedRect(QRectF(self.rect()).adjusted(8, 8, -8, -8), 12, 12)
            p.setPen(QColor("#6d6a63"))
            p.drawText(self.rect().adjusted(24, 24, -24, -24), Qt.AlignCenter | Qt.TextWordWrap, text)
            return
        r = self.image_rect()
        p.drawPixmap(r, self.item.preview, QRectF(self.item.preview.rect()))
        a, b = self.line_y()
        shade = QColor(25, 24, 22, 165)
        p.fillRect(QRectF(r.left(), r.top(), r.width(), a - r.top()), shade)
        p.fillRect(QRectF(r.left(), b, r.width(), r.bottom() - b), shade)
        for y in (a, b):
            p.setPen(QPen(QColor("#2fb893"), 2))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#2fb893"))
            p.drawRoundedRect(QRectF(r.center().x() - 24, y - 5, 48, 10), 5, 5)

    def nearest(self, y):
        d = [abs(y - v) for v in self.line_y()]
        i = d.index(min(d))
        return i if d[i] <= 14 else None

    def mousePressEvent(self, e):
        if self.ready() and e.button() == Qt.LeftButton:
            self.drag = self.nearest(e.position().y())

    def mouseMoveEvent(self, e):
        if not self.ready():
            return self.setCursor(Qt.ArrowCursor)
        y = e.position().y()
        if self.drag is None:
            return self.setCursor(Qt.ArrowCursor if self.nearest(y) is None else Qt.SizeVerCursor)
        r, h = self.image_rect(), self.item.size[1]
        v = round((y - r.top()) / r.height() * h)
        lines, gap = self.item.lines[self.mode], max(1, h // 50)
        if self.drag == 0:
            lines[0] = max(0, min(v, lines[1] - gap))
        else:
            lines[1] = min(h, max(v, lines[0] + gap))
        self.update()
        self.changed.emit()

    def mouseReleaseEvent(self, _):
        self.drag = None


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Crop Trang Phục {updater.VERSION}")
        self.resize(1080, 780)
        self.setAcceptDrops(True)
        self.items, self.mode, self.out_dir, self.exporting = [], OUTFIT, None, False
        self.last_folder = None
        self.jobs = queue.Queue()
        self.sig = Signals()
        self.sig.detected.connect(self.on_detected)
        self.sig.saved.connect(self.on_saved)
        self.sig.device.connect(self.on_device)
        self.sig.update.connect(self.on_update)
        self.sig.export_done.connect(self.on_export_done)
        self.build()
        self.refresh()
        threading.Thread(target=self.detect_loop, daemon=True).start()
        self.check_update(False)

    def build(self):
        root = QWidget(objectName="root")
        self.setCentralWidget(root)
        main = QVBoxLayout(root)
        main.setContentsMargins(18, 16, 18, 16)
        main.setSpacing(12)

        head = QHBoxLayout()
        self.update_btn = QPushButton("Kiểm tra phiên bản mới")
        self.update_btn.setMinimumWidth(210)
        self.update_btn.clicked.connect(lambda: self.check_update(True))
        head.addWidget(QLabel(f"Phiên bản {updater.VERSION}", objectName="hint"), 1)
        head.addWidget(self.update_btn)
        main.addLayout(head)

        modes, group = QHBoxLayout(), QButtonGroup(self)
        self.mode_btn = {}
        for m, text in ((OUTFIT, "1. Chỉ trang phục\nCắt đầu và chân"),
                        (OUTFIT_SHOES, "2. Trang phục + giày\nChỉ cắt đầu")):
            b = QPushButton(text, checkable=True)
            b.setProperty("mode", True)
            b.clicked.connect(lambda _=False, m=m: self.set_mode(m))
            group.addButton(b)
            modes.addWidget(b, 1)
            self.mode_btn[m] = b
        self.mode_btn[OUTFIT].setChecked(True)
        main.addLayout(modes)

        body = QHBoxLayout()
        left = QVBoxLayout()
        self.list = QListWidget()
        self.list.setIconSize(QSize(54, 72))
        self.list.setFixedWidth(330)
        self.list.currentRowChanged.connect(lambda _: self.refresh())
        left.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.add_btn, self.del_btn, self.clear_btn = (QPushButton(t) for t in ("Thêm ảnh", "Bỏ ảnh này", "Xoá hết"))
        self.add_btn.clicked.connect(self.pick_files)
        self.del_btn.clicked.connect(self.remove_current)
        self.clear_btn.clicked.connect(self.clear)
        for b in (self.add_btn, self.del_btn, self.clear_btn):
            row.addWidget(b)
        left.addLayout(row)
        body.addLayout(left)
        right = QVBoxLayout()
        self.preview = Preview()
        self.preview.changed.connect(self.refresh_info)
        right.addWidget(self.preview, 1)
        info = QHBoxLayout()
        self.info = QLabel(objectName="hint")
        self.reset_btn = QPushButton("Về vị trí tự động")
        self.reset_btn.clicked.connect(self.reset_lines)
        info.addWidget(self.info, 1)
        info.addWidget(self.reset_btn)
        right.addLayout(info)
        body.addLayout(right, 1)
        main.addLayout(body, 1)

        self.bar = QProgressBar(textVisible=False)
        main.addWidget(self.bar)
        foot = QHBoxLayout()
        self.status = QLabel()
        self.dir_btn = QPushButton("Chọn nơi lưu")
        self.dir_btn.clicked.connect(self.pick_dir)
        self.open_btn = QPushButton("Mở thư mục đã lưu")
        self.open_btn.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.last_folder)))
        self.go = QPushButton("Crop tất cả", objectName="go")
        self.go.clicked.connect(self.export)
        foot.addWidget(self.status, 1)
        for b in (self.dir_btn, self.open_btn, self.go):
            foot.addWidget(b)
        main.addLayout(foot)

    # ---- thêm ảnh
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and not self.exporting:
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.add_paths([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])
        e.acceptProposedAction()

    def pick_files(self):
        pat = " ".join("*" + x for x in sorted(core.EXTS))
        self.add_paths(QFileDialog.getOpenFileNames(self, "Chọn ảnh", "", f"Ảnh ({pat})")[0])

    def add_paths(self, paths):
        have, skipped = {os.path.normcase(i.path) for i in self.items}, 0
        for p in paths:
            if os.path.isdir(p):
                files = [os.path.join(p, n) for n in sorted(os.listdir(p))]
                files = [f for f in files if os.path.splitext(f)[1].lower() in core.EXTS]
            else:
                files = [p]
            for f in files:
                f = os.path.abspath(f)
                if os.path.splitext(f)[1].lower() not in core.EXTS:
                    skipped += 1
                    continue
                if os.path.normcase(f) in have:
                    continue
                have.add(os.path.normcase(f))
                it = Item(f)
                self.items.append(it)
                self.list.addItem(QListWidgetItem(os.path.basename(f) + "\nĐang nhận diện..."))
                self.jobs.put(it)
        if self.list.currentRow() < 0 and self.items:
            self.list.setCurrentRow(0)
        self.refresh()
        if skipped:
            self.status.setText(f"Bỏ qua {skipped} file không phải ảnh hỗ trợ")

    def detect_loop(self):
        det, shown = None, None
        try:
            det = core.Detector()  # nạp sẵn để ảnh đầu tiên không phải chờ
        except Exception:
            pass  # thử lại khi có ảnh, lỗi sẽ hiện ở từng ảnh
        while True:
            if det and det.device != shown:
                shown = det.device
                self.sig.device.emit(shown)
            it = self.jobs.get()
            if it not in self.items:
                continue
            try:
                det = det or core.Detector()
                im = core.to_rgb(core.load_image(it.path))
                res = det.detect(im)
                size = im.size
                im.thumbnail((1400, 1400))
                self.sig.detected.emit(it, im, size, res)
            except Exception as e:
                self.sig.detected.emit(it, None, None, f"Không đọc được ảnh: {e}")

    # ---- phiên bản mới
    def check_update(self, asked):
        self.update_btn.setEnabled(False)
        self.update_btn.setText("Đang kiểm tra...")

        def work():
            try:
                self.sig.update.emit(updater.check(), None, asked)
            except Exception as e:
                self.sig.update.emit(None, str(e), asked)
        threading.Thread(target=work, daemon=True).start()

    def on_update(self, new, err, asked):
        self.update_btn.setEnabled(True)
        self.update_btn.setText(f"Có bản mới {new[0]}" if new else "Kiểm tra phiên bản mới")
        box = QMessageBox(self)
        box.setWindowTitle("Phiên bản mới")
        if new:
            box.setText(f"Đã có phiên bản {new[0]}. Bạn đang dùng {updater.VERSION}.")
            box.setInformativeText(new[1][:1500])
            get = box.addButton("Mở trang tải", QMessageBox.AcceptRole)
            box.addButton("Để sau", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is get:
                QDesktopServices.openUrl(QUrl(updater.PAGE))
        elif asked:  # tự kiểm tra lúc mở tool thì không làm phiền
            if err:
                box.setIcon(QMessageBox.Warning)
                box.setText("Chưa kiểm tra được phiên bản mới.")
                box.setInformativeText(f"Hãy xem lại kết nối mạng rồi thử lại.\n{err}")
            else:
                box.setText(f"Bạn đang dùng bản mới nhất ({updater.VERSION}).")
            box.exec()

    def on_device(self, name):
        self.setWindowTitle(f"Crop Trang Phục {updater.VERSION} - đang chạy bằng {name}")

    def on_detected(self, it, im, size, res):
        if it not in self.items:
            return
        row = self.items.index(it)
        if im is None:
            it.error = res
        else:
            it.preview, it.size, it.warn = pixmap(im), size, res.warnings
            it.auto = {m: (res.top, b) for m, b in res.bottoms.items()}
            it.lines = {m: list(v) for m, v in it.auto.items()}
            self.list.item(row).setIcon(QIcon(it.preview.scaled(108, 144, Qt.KeepAspectRatio, Qt.SmoothTransformation)))
        self.label(it)
        self.refresh()

    # ---- hiển thị
    def current(self):
        r = self.list.currentRow()
        return self.items[r] if 0 <= r < len(self.items) else None

    def label(self, it, text=None):
        if text is None:
            text = "Lỗi, không đọc được" if it.error else "Đang nhận diện..."
            if it.lines:
                w = it.warn.get(self.mode)
                text = "⚠ " + w if w else "Sẵn sàng"
        self.list.item(self.items.index(it)).setText(os.path.basename(it.path) + "\n" + text)

    def set_mode(self, m):
        self.mode = m
        for it in self.items:
            self.label(it)
        self.refresh()

    def refresh_info(self):
        it = self.current()
        ok = bool(it and it.lines)
        self.reset_btn.setEnabled(ok and tuple(it.lines[self.mode]) != it.auto[self.mode])
        if ok:
            a, b = it.lines[self.mode]
            self.info.setText(f"Kết quả {it.size[0]} × {b - a} px. Kéo đường xanh để chỉnh tay.")
        else:
            self.info.setText("")

    def refresh(self):
        self.preview.show_item(self.current(), self.mode)
        self.refresh_info()
        done = sum(bool(i.lines or i.error) for i in self.items)
        ready = sum(bool(i.lines) for i in self.items)
        busy = done < len(self.items)
        for b in (self.add_btn, self.dir_btn, *self.mode_btn.values()):
            b.setEnabled(not self.exporting)
        for b in (self.del_btn, self.clear_btn):
            b.setEnabled(bool(self.items) and not self.exporting)
        self.preview.setEnabled(not self.exporting)
        self.open_btn.setVisible(bool(self.last_folder))
        self.go.setEnabled(ready > 0 and not busy and not self.exporting)
        self.go.setText(f"Crop {ready} ảnh" if ready else "Crop tất cả")
        if not self.exporting:
            self.bar.setMaximum(max(1, len(self.items)))
            self.bar.setValue(done if busy else 0)
            if busy:
                self.status.setText(f"Đang nhận diện {done}/{len(self.items)}")
            else:
                it = self.current()
                where = self.out_dir or (core.default_folder(it.path) if it else "“tên thư mục gốc _crop”, cạnh thư mục gốc")
                self.status.setText(f"Lưu vào: {where}")
                self.status.setToolTip(where)

    def reset_lines(self):
        it = self.current()
        it.lines[self.mode] = list(it.auto[self.mode])
        self.refresh()

    def remove_current(self):
        r = self.list.currentRow()
        if r >= 0:
            del self.items[r]
            self.list.takeItem(r)
            self.refresh()

    def clear(self):
        self.items = []
        self.list.clear()
        self.refresh()

    # ---- lưu
    def pick_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Chọn nơi lưu", self.out_dir or "")
        if d:
            self.out_dir = os.path.normpath(d)
            self.refresh()

    def export(self):
        jobs = [(i, *i.lines[self.mode]) for i in self.items if i.lines]
        self.exporting, self.errors, self.count = True, [], 0
        self.refresh()
        self.bar.setMaximum(len(jobs))
        self.bar.setValue(0)
        threading.Thread(target=self.export_loop, args=(jobs, self.mode, self.out_dir), daemon=True).start()

    def export_loop(self, jobs, mode, out_dir):
        folder = ""
        for it, a, b in jobs:
            target = out_dir or core.default_folder(it.path)
            try:
                core.save_crop(it.path, a, b, mode, target)
                folder = folder or target
                self.sig.saved.emit(it, None)
            except Exception as e:
                self.sig.saved.emit(it, str(e))
        self.sig.export_done.emit(folder)

    def on_saved(self, it, err):
        self.count += 1
        self.bar.setValue(self.count)
        self.status.setText(f"Đang lưu {self.count}/{self.bar.maximum()}")
        self.label(it, "Lỗi khi lưu" if err else "✓ Đã lưu")
        if err:
            self.errors.append(f"{os.path.basename(it.path)}: {err}")

    def on_export_done(self, folder):
        self.exporting = False
        self.last_folder = folder or self.last_folder
        self.refresh()
        self.status.setText(f"Đã lưu {self.count - len(self.errors)} ảnh" + (f" vào {folder}" if folder else ""))
        if self.errors:
            QMessageBox.warning(self, "Có ảnh không lưu được", "\n".join(self.errors[:15]))


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setWindowIcon(QIcon(core.resource("icon.ico")))
    app.setStyleSheet(STYLE)
    w = Window()
    w.show()
    w.add_paths(sys.argv[1:])  # thả ảnh lên biểu tượng exe cũng được
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
