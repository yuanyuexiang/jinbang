"""企业原件的只读预览。按页读取扫描件，不触发 OCR，也不写入生成标书用的页图缓存。"""
from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from jb_kb.attachment_import import MAX_ORIGINAL_BYTES, check_word_size
from PIL import Image, ImageOps

from .traceability import read_blocks

_MAX_EDGE = 2200
_IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.bmp', '.gif', '.tif', '.tiff'}


@dataclass(frozen=True)
class PageImage:
    png: bytes
    pages: int


class UnsupportedPreview(ValueError):
    pass


def _check_page(page: int, total: int) -> None:
    if not 1 <= page <= total:
        raise ValueError('附件中没有这一页，请核对页码')


def _local_pdf(path: Path, page: int) -> PageImage | Path:
    # 本地开发环境与扫描件识别共用可选的 PyMuPDF。都未安装时交给浏览器内置阅读器。
    try:
        import pymupdf
    except ImportError:
        if path.stat().st_size > MAX_ORIGINAL_BYTES:
            raise ValueError('当前环境无法分页预览此大文件，请下载原件查看') from None
        return path
    with pymupdf.open(str(path)) as pdf:
        _check_page(page, len(pdf))
        sheet = pdf[page - 1]
        scale = _MAX_EDGE / max(sheet.rect.width, sheet.rect.height)
        pixmap = sheet.get_pixmap(matrix=pymupdf.Matrix(scale, scale))
        return PageImage(pixmap.tobytes('png'), len(pdf))


def _pdf(path: Path, page: int) -> PageImage | Path:
    with path.open('rb') as file:
        if not file.read(1024).lstrip().startswith(b'%PDF-'):
            raise ValueError('无法识别 PDF 文件，请核对原件')
    if not shutil.which('pdfinfo') or not shutil.which('pdftoppm'):
        return _local_pdf(path, page)
    info = subprocess.run(['pdfinfo', str(path)], capture_output=True, check=True, timeout=10)
    counts = re.findall(rb'^Pages:[ \t]*(\d+)[ \t]*$', info.stdout, re.MULTILINE)
    if len(counts) != 1:
        raise ValueError('无法读取 PDF 页数，请核对原件')
    total = int(counts[0])
    _check_page(page, total)
    result = subprocess.run(
        ['pdftoppm', '-f', str(page), '-l', str(page), '-singlefile', '-scale-to', str(_MAX_EDGE),
         '-png', str(path)], capture_output=True, check=True, timeout=20,
    )
    if not result.stdout.startswith(b'\x89PNG\r\n\x1a\n'):
        raise ValueError('无法读取此页，请下载原件查看')
    return PageImage(result.stdout, total)


def _image(path: Path, page: int) -> PageImage:
    with Image.open(path, formats=['JPEG', 'PNG', 'WEBP', 'BMP', 'GIF', 'TIFF']) as image:
        total = image.n_frames if image.format == 'TIFF' else 1
        _check_page(page, total)
        image.seek(page - 1)
        if image.width * image.height > 40_000_000:
            raise ValueError('图片分辨率过高，请下载原件查看')
        image.thumbnail((_MAX_EDGE, _MAX_EDGE))
        output = BytesIO()
        ImageOps.exif_transpose(image).convert('RGBA').save(output, 'PNG', compress_level=2)
        return PageImage(output.getvalue(), total)


def render(path: Path, page: int) -> PageImage | Path | dict:
    """只返回重新编码的页图、验证过文件头的 PDF 或 Word 内容，绝不回显上传的 MIME。"""
    suffix = path.suffix.lower()
    try:
        if suffix == '.pdf':
            return _pdf(path, page)
        if suffix in _IMAGE_EXTENSIONS:
            return _image(path, page)
        if suffix == '.docx':
            _check_page(page, 1)
            check_word_size(str(path))
            return {'blocks': read_blocks(path)}
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError('附件可能已损坏或加密，请下载原件核对') from exc
    raise UnsupportedPreview('暂不支持此格式在线预览，请下载原件查看')
