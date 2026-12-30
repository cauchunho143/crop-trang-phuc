"""Hỏi GitHub xem có bản phát hành mới hơn không."""
import json
import re
import ssl
import urllib.error
import urllib.request

VERSION = "1.0.0"
REPO = "cauchunho143/crop-trang-phuc"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
PAGE = f"https://github.com/{REPO}/releases/latest"


def parse(tag):
    nums = [int(n) for n in re.findall(r"\d+", tag.split("-")[0])[:3]]
    return tuple(nums + [0] * (3 - len(nums)))


def check(url=None):
    """Trả về (phiên bản mới, ghi chú) hoặc None nếu đang dùng bản mới nhất."""
    req = urllib.request.Request(url or API, headers={
        "User-Agent": "CropTrangPhuc", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=10, context=ssl.create_default_context()) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404:  # chưa có bản phát hành nào
            return None
        raise
    tag = data["tag_name"]
    if parse(tag) <= parse(VERSION):
        return None
    return tag.lstrip("vV"), (data.get("body") or "").strip()
