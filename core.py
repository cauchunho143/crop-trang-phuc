"""Nhận diện trang phục và tính vùng crop (không phụ thuộc giao diện)."""
import os
import sys
import time
from dataclasses import dataclass, field

import numpy as np
import onnxruntime as ort
from PIL import Image, ImageOps

EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
OUTFIT, OUTFIT_SHOES = "trangphuc", "trangphuc_giay"

GARMENT = (4, 5, 6, 7, 8)  # áo, chân váy, quần, đầm, thắt lưng
SHOES = (9, 10)
FACE = 11

# Khoảng chừa, tính theo chiều cao ảnh (đo từ ảnh mẫu)
PAD_CHIN, PAD_HEM, PAD_SHOES = 0.004, 0.016, 0.031


def resource(*parts):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, *parts)


@dataclass
class Result:
    top: int
    bottoms: dict
    warnings: dict = field(default_factory=dict)  # mode -> nội dung cảnh báo


def load_image(path):
    im = Image.open(path)
    im.load()
    return ImageOps.exif_transpose(im)


def to_rgb(im):
    if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
        im = im.convert("RGBA")
        bg = Image.new("RGBA", im.size, "white")
        return Image.alpha_composite(bg, im).convert("RGB")
    return im.convert("RGB")


def components(mask):
    """Tách mask thành các vùng liền nhau (8 hướng), gộp theo từng đoạn ngang."""
    parent, runs, prev = [], [], []
    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for y, row in enumerate(mask):
        edge = np.flatnonzero(np.diff(np.concatenate(([0], row.astype(np.int8), [0]))))
        cur = []
        for a, b in edge.reshape(-1, 2).tolist():
            k = len(parent)
            parent.append(k)
            for pa, pb, pk in prev:
                if pa <= b and a <= pb:
                    parent[find(pk)] = find(k)
            cur.append((a, b, k))
            runs.append((y, a, b, k))
        prev = cur
    labels, ids = np.zeros(mask.shape, np.int32), {}
    for y, a, b, k in runs:
        labels[y, a:b] = ids.setdefault(find(k), len(ids) + 1)
    return labels, len(ids)


def extent(mask, min_px):
    """Dòng đầu và cuối của mask, bỏ qua các dòng chỉ có vài pixel nhiễu."""
    rows = np.nonzero(mask.sum(1) >= min_px)[0]
    return (int(rows[0]), int(rows[-1]) + 1) if len(rows) else None


class Detector:
    def __init__(self, gpu=True):
        self.s, self.device = None, "CPU"
        if gpu and "DmlExecutionProvider" in ort.get_available_providers():
            try:
                self._open_gpu()
            except Exception:
                self.s = None
        if self.s is None:
            self._open_cpu()
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 4
        self.face = ort.InferenceSession(resource("model", "face.onnx"), opts,
                                         providers=["CPUExecutionProvider"])
        self.face_out = [o.name for o in self.face.get_outputs()]

    def _open_gpu(self):
        opts = ort.SessionOptions()
        opts.enable_mem_pattern = False  # DirectML yêu cầu
        opts.log_severity_level = 3
        s = ort.InferenceSession(resource("model", "clothes.onnx"), opts,
                                 providers=["DmlExecutionProvider", "CPUExecutionProvider"])
        if "DmlExecutionProvider" not in s.get_providers():
            return
        # Lượt đầu GPU phải khởi động; đo lượt sau, quá chậm (card giả lập) thì dùng CPU
        x = {s.get_inputs()[0].name: np.zeros((1, 3, 512, 512), np.float32)}
        s.run(None, x)
        t = time.perf_counter()
        s.run(None, x)
        if time.perf_counter() - t < 1:
            self.s, self.device = s, "GPU"

    def _open_cpu(self):
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = max(1, (os.cpu_count() or 4) // 2)
        self.s = ort.InferenceSession(resource("model", "clothes.onnx"), opts,
                                      providers=["CPUExecutionProvider"])
        self.device = "CPU"

    def _run(self, x):
        try:
            return self.s.run(None, {self.s.get_inputs()[0].name: x})[0][0]
        except Exception:
            if self.device != "GPU":
                raise
            self._open_cpu()  # GPU lỗi giữa chừng (hết bộ nhớ, driver...): chạy tiếp bằng CPU
            return self._run(x)

    def _chin(self, im):
        """Vị trí cằm (y) của khuôn mặt lớn nhất, None nếu không thấy mặt (YuNet)."""
        k = 640 / max(im.size)
        canvas = Image.new("RGB", (640, 640))
        canvas.paste(im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.BILINEAR))
        x = np.asarray(canvas, np.float32)[:, :, ::-1].transpose(2, 0, 1)[None].copy()
        out = dict(zip(self.face_out, self.face.run(None, {self.face.get_inputs()[0].name: x})))
        best = None
        for s in (8, 16, 32):
            score = np.sqrt(np.clip(out[f"cls_{s}"][0, :, 0], 0, 1) * np.clip(out[f"obj_{s}"][0, :, 0], 0, 1))
            for i in np.nonzero(score > 0.7)[0]:
                _, dy, w, h = out[f"bbox_{s}"][0, i]
                cy, w, h = (i // (640 // s) + dy) * s, np.exp(w) * s, np.exp(h) * s
                rank = score[i] * w * h
                if best is None or rank > best[0]:
                    best = (rank, (cy + h / 2) / k)
        return None if best is None else float(best[1])

    def _segment(self, im):
        x = np.asarray(im.resize((512, 512), Image.BILINEAR), np.float32) / 255
        x = (x - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
        x = x.transpose(2, 0, 1)[None].astype(np.float32)
        logits = self._run(x)
        up = [np.asarray(Image.fromarray(c).resize((512, 512), Image.BILINEAR)) for c in logits]
        return np.argmax(up, axis=0)

    @staticmethod
    def _main_person(seg):
        """Giữ người chính: vùng lớn nhất, ưu tiên vùng có mặt (bỏ bóng trong gương)."""
        small = seg[::4, ::4]
        labels, n = components(small > 0)
        if not n:
            return None
        def score(i):
            m = labels == i
            return m.sum() + 8 * (small[m] == FACE).sum()
        best = max(range(1, n + 1), key=score)
        keep = np.kron(labels == best, np.ones((4, 4), bool))
        return np.where(keep, seg, 0)

    def detect(self, im):
        W, H = im.size
        fail = lambda msg: Result(0, {OUTFIT: H, OUTFIT_SHOES: H}, {OUTFIT: msg, OUTFIT_SHOES: msg})

        seg = self._main_person(self._segment(im))
        if seg is None:
            return fail("Không thấy người trong ảnh")
        ys, xs = np.nonzero(seg)
        x0, x1 = xs.min() * W / 512, (xs.max() + 1) * W / 512
        y0, y1 = ys.min() * H / 512, (ys.max() + 1) * H / 512
        px, py = (x1 - x0) * 0.12, (y1 - y0) * 0.05
        box = (int(max(0, x0 - px)), int(max(0, y0 - py)),
               int(min(W, x1 + px)), int(min(H, y1 + py)))

        # Lần 2: phóng to đúng vùng người để đường cắt chính xác hơn
        seg = self._main_person(self._segment(im.crop(box)))
        if seg is None:
            return fail("Không thấy người trong ảnh")
        ky = (box[3] - box[1]) / 512
        to_y = lambda v: box[1] + v * ky

        clothes = extent(np.isin(seg, GARMENT), 8)
        if not clothes:
            return fail("Không thấy trang phục")
        # Chỉ dò mặt ở nửa trên của người chính
        chin = self._chin(im.crop((box[0], box[1], box[2], (box[1] + box[3]) // 2 + 1)))
        shoes = extent(np.isin(seg, SHOES), 5)
        warn = {}

        if chin is not None and box[1] + chin < to_y(clothes[1]):
            top = box[1] + chin + PAD_CHIN * H
        else:  # chụp từ sau lưng hoặc ảnh đã mất đầu
            top = to_y(clothes[0]) - PAD_HEM * H
        top = int(min(max(0, top), H - 2))

        hem = to_y(clothes[1])
        cut = hem + PAD_HEM * H
        if shoes:  # quần/váy dài: không để lộ thêm giày
            cut = min(cut, max(hem, to_y(shoes[0])))
        if shoes:
            foot = to_y(shoes[1]) + PAD_SHOES * H
        else:
            foot = H
            warn[OUTFIT_SHOES] = "Không thấy giày, lấy tới đáy ảnh"
        clamp = lambda v: int(min(H, max(top + 1, round(v))))
        return Result(top, {OUTFIT: clamp(cut), OUTFIT_SHOES: clamp(foot)}, warn)


def default_folder(src):
    """D:\\Ảnh\\Bộ 1\\a.jpg -> D:\\Ảnh\\Bộ 1 _crop"""
    folder = os.path.dirname(os.path.abspath(src))
    if os.path.dirname(folder) == folder:  # ảnh nằm ngay gốc ổ đĩa
        return os.path.join(folder, "_crop")
    return folder + " _crop"


def unique_path(folder, stem, ext):
    p, i = os.path.join(folder, stem + ext), 2
    while os.path.exists(p):
        p, i = os.path.join(folder, f"{stem}_{i}{ext}"), i + 1
    return p


def save_crop(src, top, bottom, mode, folder):
    """Cắt từ ảnh gốc, giữ nguyên chiều ngang, định dạng và độ phân giải."""
    im = load_image(src)
    icc = im.info.get("icc_profile")
    out = im.crop((0, top, im.width, bottom))
    stem, ext = os.path.splitext(os.path.basename(src))
    ext = ext.lower()
    if ext not in EXTS:
        ext = ".jpg"
    kw = {"icc_profile": icc} if icc and ext != ".bmp" else {}
    if ext in (".jpg", ".jpeg"):
        if out.mode not in ("RGB", "L", "CMYK"):
            out = to_rgb(out)
        kw.update(quality=95, subsampling=0)
    elif ext == ".webp":
        kw.update(quality=95, method=4)
    os.makedirs(folder, exist_ok=True)
    path = unique_path(folder, f"{stem}_{mode}", ext)
    try:
        out.save(path, **kw)
    except BaseException:
        if os.path.exists(path):
            os.remove(path)
        raise
    return path
