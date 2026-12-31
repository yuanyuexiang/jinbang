"""本地附件文字证据。保留原始页码，仅对缺少文字的页面调用本地 MinerU。"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageOps

from . import mineru_ocr, ocr_quality
from .mineru_ocr import MinerUError

_IMAGES = {'.png', '.jpg', '.jpeg', '.tif', '.tiff', '.webp', '.bmp'}
_DEFAULT_PAGES = 12


def _pdf_text(source: Path, limit: int) -> list[str]:
    try:
        result = subprocess.run(['pdftotext', '-f', '1', '-l', str(limit), '-layout', str(source), '-'],
                                capture_output=True, text=True, check=True, timeout=25)
    except FileNotFoundError:
        # 本地开发环境可使用与扫描页预览相同的可选后端。
        import pymupdf
        with pymupdf.open(source) as pdf:
            return [pdf[i].get_text(sort=True) for i in range(min(len(pdf), limit))]
    texts = result.stdout.split('\f')
    if len(texts) > 1 and not texts[-1].strip():
        texts.pop()
    return texts


def _header_time(source: Path, number: int) -> str:
    """单独复读下页顶部，避免跨页时刻被整页版面分析当成页眉忽略。"""
    with tempfile.TemporaryDirectory(prefix='jb-header-') as folder:
        target = Path(folder) / 'header.png'
        try:
            subprocess.run(['pdftoppm', '-f', str(number), '-l', str(number), '-singlefile',
                            '-scale-to', '1800', '-png', str(source), str(target.with_suffix(''))],
                           capture_output=True, check=True, timeout=20)
        except FileNotFoundError:
            import pymupdf
            with pymupdf.open(source) as doc:
                page = doc[number - 1]
                zoom = 1800 / max(page.rect.width, page.rect.height)
                page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).save(target)
        with Image.open(target) as image:
            strip = image.crop((0, 0, image.width, round(image.height * .12)))
        ImageOps.expand(strip, border=30, fill='white').save(target)
        text = mineru_ocr.recognize(target, [1], 'standard').get(1, '')
        return ocr_quality.first_time(text)


def review_conflict(page: dict, number: int, candidate: str, notes: list[str]) -> bool:
    """只保留原证据。未经确认的主体冲突不能用于导入，冲突页也不能写回缓存。"""
    lost = ocr_quality.conflicts(page['text'], candidate)
    if not lost:
        return False
    if candidate:
        if '主体' in lost or '信用代码' in lost:
            page['identity_conflict'] = True
        if '页首时刻' in lost:
            before = ocr_quality.first_time(page['text'])
            after = ocr_quality.first_time(candidate) or '未读出时刻'
            notes.append(f'第{number}页页首时刻 {before} 与复核结果 {after} 不一致，已保留原文，请核对原件')
        else:
            notes.append(f'第{number}页{"、".join(lost)}存在冲突或缺失，已保留原文，请核对原件')
    return True


def _recognize(source: Path, texts: list[str], numbers: list[int], notes: list[str]) -> tuple[dict, bool]:
    scans = {}
    complete = True
    try:
        basic = mineru_ocr.recognize(source, numbers, 'basic')
    except MinerUError as exc:
        basic = {}
        complete = False
        notes.append(str(exc))
    retry = []
    for n in numbers:
        text = basic.get(n, '')
        scans[n] = {'text': text, 'method': 'ocr', 'tier': 'basic'}
        native = texts[n - 1].strip()
        original = {'text': native, 'method': 'text'}
        # 乱码只影响不可辨认的片段，不能取消同页正常金额和主体的保护。
        if native and review_conflict(original, n, text, notes):
            scans[n] = original
            complete = False
            retry.append(n)
        elif ocr_quality.issues(text):
            retry.append(n)

    # 只检查实际相邻页。即使复读成功，时刻也只能归在下一页。
    headers = {}
    for n in retry.copy():
        if (n >= len(texts) or scans[n]['method'] != 'ocr'
                or not ocr_quality.ends_with_deadline(basic.get(n, ''))):
            continue
        following = (scans.get(n + 1, {}).get('text') or texts[n]).strip()
        clock = ocr_quality.first_time(following)
        if not clock and n + 1 in scans:
            try:
                clock = _header_time(source, n + 1)
            except (ImportError, OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                clock = ''
                complete = False
            if clock:
                headers[n + 1] = clock
        if clock and not ocr_quality.issues(basic[n] + clock):
            retry.remove(n)

    if retry:
        try:
            standard = mineru_ocr.recognize(source, retry, 'standard')
        except MinerUError as exc:
            standard = {}
            notes.append(str(exc))
            complete = False
        for n in retry:
            page = scans[n]
            candidate = standard.get(n, '')
            if candidate and review_conflict(page, n, candidate, notes):
                complete = False
                if page['method'] == 'ocr':
                    page['reviewed'] = True
                continue
            if page['method'] == 'text':
                if not ocr_quality.issues(candidate):
                    page.update(text=candidate, method='ocr', tier='standard', reviewed=True)
                else:
                    notes.append(f'第{n}页 OCR 未能确认原有字段，已保留 PDF 文字层，请核对原件')
                if not candidate:
                    complete = False
                continue
            page['reviewed'] = True
            if ocr_quality.choose(page['text'], candidate) == 'standard':
                page.update(text=candidate, tier='standard')
            reasons = ocr_quality.issues(page['text'])
            if reasons:
                notes.append(f"第{n}页{'、'.join(reasons)}，请核对原件")
            if not candidate:
                complete = False
    for n, clock in headers.items():
        page = scans[n]
        body = (page['text'] or texts[n - 1]).strip()
        existing = ocr_quality.first_time(body)
        if existing and ocr_quality.normalized_time(existing) != ocr_quality.normalized_time(clock):
            notes.append(f'第{n}页页首复读的 {clock} 与整页识别的 {existing} 不一致，请核对原件')
            complete = False
            continue
        if not existing:
            page['text'] = f'{clock}\n{body}'.strip()
            page['header_tier'] = 'standard'
        notes.append(f'第{n}页页首经 MinerU Standard 复读得到 {clock.rstrip("。，.,")}，请与第{n - 1}页截止日期一起核对')
    return scans, complete


def _cache_path(source: Path, max_pages: int, limit: int) -> Path:
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    backend = os.getenv('MINERU_MODEL_SMALL_BACKEND', 'auto')
    model = hashlib.sha256(backend.encode()).hexdigest()[:12]
    suffix = source.suffix.lower()[1:]
    key = f'v5-mineru-{mineru_ocr.VERSION}-{model}-{digest}-{suffix}-{max_pages}-{limit}.json'
    return source.parent / '.text-evidence' / key


def _save_cache(target: Path, result: dict) -> None:
    try:
        target.parent.mkdir(exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w', dir=target.parent, delete=False, encoding='utf-8') as output:
            json.dump(result, output, ensure_ascii=False)
        os.replace(output.name, target)
    except OSError:
        pass


def cache_review(path: str, original: dict, reviewed: dict) -> None:
    """仅提升已完整缓存的同一份证据。不能把超时、冲突或原件变更后的结果当作成功。"""
    try:
        target = _cache_path(Path(path).resolve(), _DEFAULT_PAGES, _DEFAULT_PAGES)
        if json.loads(target.read_text(encoding='utf-8')) == original:
            _save_cache(target, reviewed)
    except (OSError, ValueError):
        pass


@mineru_ocr.document_timeout
def read_evidence(path: str, max_pages: int = _DEFAULT_PAGES, ocr_pages: int | None = None) -> dict:
    source = Path(path).resolve()
    suffix = source.suffix.lower()
    if suffix not in _IMAGES and suffix != '.pdf':
        return {'pages': [], 'notes': ['此格式尚未自动读取，请查看原件']}
    limit = max_pages if ocr_pages is None else min(max_pages, ocr_pages)
    try:
        target = _cache_path(source, max_pages, limit)
    except OSError:
        return {'pages': [], 'notes': ['原件不存在或不可读取']}
    try:
        return json.loads(target.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        pass

    pages, notes = [], []
    try:
        texts = _pdf_text(source, max_pages + 1) if suffix == '.pdf' else ['']
    except (OSError, ImportError, ValueError, RuntimeError, subprocess.SubprocessError):
        return {'pages': [], 'notes': ['PDF 文字层读取失败，请检查原件及本地 PDF 工具']}
    if len(texts) > max_pages:
        notes.append(f'仅处理前{max_pages}页，后续页未核验')
    texts = texts[:max_pages]
    numbers = [n for n, text in enumerate(texts, 1)
               if n <= limit and (len(text.strip()) < 25 or ocr_quality.garbled(text))]
    scans, complete = _recognize(source, texts, numbers, notes) if numbers else ({}, True)
    for n, text in enumerate(texts, 1):
        page = scans.get(n, {})
        if not page.get('text') and text.strip():
            page = {'text': text, 'method': 'text'}
        if not page.get('text'):
            if n not in scans:
                notes.append(f'第{n}页超出 OCR 范围，未核验')
            continue
        if len(page['text']) > 12000:
            notes.append(f'第{n}页仅保留前 12000 字，请核对原件')
        pages.append({**page, 'page': n, 'text': page['text'].strip()[:12000]})
    result = {'pages': pages, 'notes': notes}
    if pages and complete:
        _save_cache(target, result)
    return result
