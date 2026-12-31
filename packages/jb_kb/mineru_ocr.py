"""本地 MinerU 进程适配器。一次提交同一档位需要的所有页，保留 PDF 物理页码。"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
import time
from contextvars import ContextVar
from functools import wraps
from pathlib import Path

from lxml import etree, html

VERSION = '4.5.7'
_RUNTIME = Path(__file__).resolve().parents[2] / '.venv-mineru'
_SLOT = threading.BoundedSemaphore(1)
_DEADLINE: ContextVar[float | None] = ContextVar('mineru_deadline', default=None)


class MinerUError(RuntimeError):
    """可向用户报告的异常，不含原文、路径或进程输出。"""


def document_timeout(func):
    """整份原件的 Basic、跨页复读和字段复核共用时限，给网关和文件处理留出时间。"""
    @wraps(func)
    def run(*args, **kwargs):
        if _DEADLINE.get() is not None:
            return func(*args, **kwargs)
        token = _DEADLINE.set(time.monotonic() + 510)
        try:
            return func(*args, **kwargs)
        finally:
            _DEADLINE.reset(token)

    return run


def _remaining(limit: float) -> float:
    deadline = _DEADLINE.get()
    if deadline is None:
        return limit
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise MinerUError('本次原件识别已超时，请分段上传待核对页面')
    return min(limit, remaining)


def _runtime() -> tuple[str, dict[str, str]]:
    executable = os.getenv('JB_MINERU_BIN')
    env = os.environ.copy()
    if not executable:
        local = _RUNTIME / ('Scripts/mineru-kit.exe' if os.name == 'nt' else 'bin/mineru-kit')
        if local.is_file():
            executable = str(local)
            env.setdefault('MINERU_HOME', str(_RUNTIME / 'models-home'))
    # 不继承可能指向远端推理服务的个人配置。OCR 不需要业务密钥。
    env.update(MINERU_MODEL_SOURCE='local', MINERU_MODEL_VLM_SERVER_URL='',
               MINERU_MODEL_VLM_ENGINE='llama-cpp', MINERU_TELEMETRY_DISABLED='1',
               MINERU_UPDATE_CHECK_ENABLED='false', MINERU_LLM_AIDED_FEATURES_TITLE_LEVELING='false',
               MINERU_LLM_AIDED_FEATURES_CROSS_PAGE_TABLE_CELL_MERGE='false',
               HF_HUB_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1')
    for key in ('MINERU_CONFIG', 'MINERU_API_KEY', 'MINERU_API_URL', 'MINERU_VL_API_KEY', 'MINERU_MODEL_VLM_API_KEY',
                'LLM_API_KEY', 'OPENAI_API_KEY', 'JB_SECRET_KEY', 'JB_ADMIN_PASSWORD',
                'DATABASE_URL', 'POSTGRES_PASSWORD', 'PYTHONPATH'):
        env.pop(key, None)
    return executable or 'mineru-kit', env


def _table(value: str) -> str:
    if '<table' not in value.lower():
        return value
    root = html.fromstring(value, parser=html.HTMLParser(no_network=True))
    for br in root.iter('br'):
        br.tail = ' ' + (br.tail or '')
    rows = []
    for tr in root.iter('tr'):
        cells = [' '.join(c.text_content().split()) for c in tr if c.tag in ('td', 'th')]
        # 两个空格沿用原件字段读取器的列边界，保留每一行的顺序。
        rows.append('  '.join(cells))
    return '\n'.join(rows)


def _content(block: dict) -> str:
    content = block.get('content', '')
    kind = block.get('type')
    if isinstance(content, str):
        if kind in ('page_number', 'image_body'):
            return ''
        return _table(content) if kind == 'table_body' else content
    separator = '\n' if kind in ('list', 'index', 'table', 'image', 'chart', 'code') else ''
    return separator.join(_content(child) for child in content)


def _pages(data: dict, requested: list[int], pdf: bool) -> dict[int, str]:
    result = {}
    for page in data['pages']:
        number = page['page_idx'] + 1
        if (pdf and number not in requested) or number in result:
            raise ValueError('invalid physical page')
        result[number] = '\n'.join(_content(b) for b in page['blocks'] if b['type'] != 'page_number').strip()
    if not pdf and result:
        # 长图可能被 MinerU 自动切段，来源始终是同一张图片。
        return {1: '\n'.join(result.values())}
    return result


def recognize(source: Path, numbers: list[int], tier: str) -> dict[int, str]:
    if not numbers:
        return {}
    if tier not in ('basic', 'standard'):
        raise ValueError('不支持的 MinerU 档位')
    binary, env = _runtime()
    pdf = source.suffix.lower() == '.pdf'
    name = f'MinerU {tier.title()}'
    if not _SLOT.acquire(timeout=_remaining(30)):
        raise MinerUError('本地 OCR 正忙，请稍后重试')
    try:
        with tempfile.TemporaryDirectory(prefix='jb-mineru-') as folder:
            output = Path(folder) / 'pages.json'
            cmd = [binary, 'parse', str(source.resolve()), '--tier', tier, '--ocr-mode', 'ocr',
                   '--format', 'middle_json', '-o', str(output)]
            if pdf:
                cmd.extend(['--pages', ','.join(map(str, numbers))])
            subprocess.run(cmd, env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=_remaining(120 if tier == 'basic' else 300))
            return _pages(json.loads(output.read_text(encoding='utf-8')), numbers, pdf)
    except subprocess.TimeoutExpired as exc:
        raise MinerUError(f'{name} 识别超时') from exc
    except FileNotFoundError as exc:
        raise MinerUError(f'{name} 程序或结果缺失，请检查本地安装') from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise MinerUError(f'{name} 运行失败，请检查原件和本地模型') from exc
    except (ValueError, KeyError, TypeError, AttributeError, etree.Error) as exc:
        raise MinerUError(f'{name} 输出无法解析') from exc
    finally:
        _SLOT.release()
