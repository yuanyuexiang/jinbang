"""按页决定是否复读，原始证据不做猜测、改写或跨引擎拼接。"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter

from . import evidence_fields as fields
from .company_sources import credit_code

DEADLINE = "截止时间缺少日期或时刻"
_CODE = "统一社会信用代码缺失或校验失败"
_UNREADABLE = "可辨认文字过少"
_GARBLED = "存在乱码或连续缺字符号"
_SCORE = "评分区间缺少数值"
_SCORE_RANGE = re.compile(r"(?<![\d.])(-?\d+(?:\.\d+)?)[-~至–—](-?\d+(?:\.\d+)?)?分")

# 只检查带日期或显式分隔符的字段，略过“截止时间前提交”等正文。
_DEADLINE_LABEL = re.compile(r"截止时间(?:\([^()]{1,24}\))?(?:为|是)?(?=[:|]|\d{4}[年./-]|$)[:|]*")
_DATE = r"\d{4}[年./-]\d{1,2}[月./-]\d{1,2}日?"
_TIME = r"(?:(?:[01]?\d|2[0-3])(?::[0-5]\d(?::[0-5]\d)?|[时点](?:[0-5]?\d分?|整)?)|24:00(?::00)?)(?![\d:])"
_DEADLINE_VALUE = re.compile(rf"(?:\(北京时间\))?({_DATE})[,|T]?(?:\(北京时间\))?((?:上午|下午)?{_TIME})")
_NUMBER = r"-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_UNIT = r"(?:亿元|万元|元|%)"
_AMOUNT = _NUMBER + _UNIT
_MONEY_LABELS = (*fields.CONTRACT_AMOUNTS, *fields.AWARD_AMOUNTS, *fields.FINANCIAL_AMOUNTS.values(),
                 '注册资本', '质保金', '履约保证金', '投标保证金', '保证金', '预付款', '尾款',
                 '不含税最高限价', '含税最高限价', '最高限价', '限价', '金额', '总价', '单价', '报价')
_MONEY_LABEL = '(?:' + '|'.join(sorted(_MONEY_LABELS, key=len, reverse=True)) + ')'
_MONEY_HEADER = re.compile(rf'{_MONEY_LABEL}(?:\((?:单位:?)?{_UNIT}\))?')
_MONEY_FIELD = re.compile(rf'({_MONEY_HEADER.pattern})(?:为|是)?[:|]*(?:(?:人民币|¥)\|*)?'
                          rf'({_NUMBER})(?:\|*({_UNIT}))?')
_MONEY_CELL = re.compile(rf'(?:人民币|¥)?({_NUMBER}{_UNIT}?)')
_CREDIT_LABEL = '(?:' + '|'.join(fields.CREDIT_LABELS) + ')'
_CREDIT = re.compile(rf"{_CREDIT_LABEL}(?=[:|A-Za-z0-9]|$)[:|]*([A-Za-z0-9]*)", re.MULTILINE)
_GARBLED_TEXT = re.compile(r"[\ufffd\x00-\x1f\ue000-\uf8ff]|[?□]{3,}|(?:\(cid:\d+\)){2,}")
_SUBJECT_LABELS = (*fields.REGISTRY_NAMES, *fields.ORGANIZATION_NAMES,
                   *(label for labels in fields.PARTY_NAMES.values() for label in labels))
_SUBJECT = re.compile(r"(" + "|".join(r"\s*".join(s) for s in sorted(_SUBJECT_LABELS, key=len, reverse=True))
                      + r")(?:\s*:|\s+|$)(.*)")
_NUMERIC_CELL = re.compile(_NUMBER)


def garbled(text: str) -> bool:
    return bool(_GARBLED_TEXT.search(_compact(text)))


def _codes(text: str) -> list[str]:
    # 标签可与代码分行，但下一行的英文、编号不能成为代码的一部分。
    value = '\n'.join(_compact(line) for line in text.splitlines() if line.strip())
    value = re.sub(rf'({_CREDIT_LABEL}[:|]*)\n(?=[A-Za-z0-9])', r'\1', value)
    codes = []
    for raw in _CREDIT.findall(value):
        try:
            codes.append(credit_code(raw))
        except ValueError:
            codes.append("")
    return codes


def _protected(text: str) -> Counter[tuple[str, str]]:
    """保留完整值和业务字段的对应关系，不能用同页另一个字段的值抵消冲突。"""
    value = _compact(text)
    tokens = Counter()
    for match in re.finditer(rf"(?<![\d.])(?P<日期>{_DATE})|(?<![\d.])(?P<金额>{_AMOUNT})", value):
        tokens[match.lastgroup, match[0].replace(',', '')] += 1
    money_table = re.search(r'限价|金额|总价|单价|报价|[亿万]元', value)
    columns = {}
    for line in unicodedata.normalize('NFKC', text).splitlines():
        cells = re.split(r'\s{2,}|[\t|]', line.strip().strip('|'))
        compact = [_compact(c) for c in cells]
        inline = _MONEY_FIELD.findall('|'.join(compact))
        for label, number, unit in inline:
            tokens['金额', label + ':' + number.replace(',', '') + unit] += 1
        # 表头可标单位，也可能是单独一行的“合同金额：”。不能把横排键值对当成表头。
        headers = {i: c.rstrip(':') for i, c in enumerate(compact) if _MONEY_HEADER.fullmatch(c.rstrip(':'))}
        amounts = {i: m[1] for i, c in enumerate(compact) if (m := _MONEY_CELL.fullmatch(c))}
        if headers and not amounts and not inline:
            columns = headers
        elif inline or (not amounts and not re.fullmatch(r'[|:\s-]*', line)):
            columns = {}
        for i in columns.keys() & amounts.keys():
            tokens['金额', columns[i] + ':' + amounts[i].replace(',', '')] += 1
        for i, cell in enumerate(cells):
            match = _SUBJECT.fullmatch(cell.strip())
            if match:
                raw = match[2]
                if not raw.strip() and i + 1 < len(cells):
                    raw = cells[i + 1]
                if raw.strip() and not garbled(raw):
                    tokens['主体', _compact(match[1]) + ':' + _compact(raw)] += 1
            if money_table and _NUMERIC_CELL.fullmatch(cell.strip()):
                tokens['金额', cell.strip().replace(',', '')] += 1
    for label in _DEADLINE_LABEL.finditer(value):
        tokens['截止时间', '标签'] += 1
        if match := _DEADLINE_VALUE.match(value, label.end()):
            tokens['截止时间', f'{match[1]} {match[2]}'] += 1
    if clock := first_time(text):
        tokens['页首时刻', normalized_time(clock)] += 1
    for start, end in _SCORE_RANGE.findall(value):
        tokens['评分区间', start] += 1
        if end:
            tokens['评分区间', f'{start}至{end}'] += 1
    codes = _codes(text)
    tokens['信用代码', '标签'] = len(codes)
    tokens.update(('信用代码', code) for code in codes if code)
    return tokens


def _compact(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).split())


def preserves_evidence(original: str, candidate: str) -> bool:
    return not conflicts(original, candidate)


def conflicts(original: str, candidate: str) -> list[str]:
    missing = _protected(original) - _protected(candidate)
    return sorted({kind for kind, _ in missing})


def issues(text: str) -> list[str]:
    """仅对明确的识别缺陷或疑似残缺的字段升级，短标题和时间也可独立成页。"""
    value = _compact(text)
    if not value:
        return ["未识别到文字"]
    reasons = []
    if sum(c.isalnum() for c in value) < 2:
        reasons.append(_UNREADABLE)
    if _GARBLED_TEXT.search(value):
        reasons.append(_GARBLED)
    if "" in _codes(text):
        reasons.append(_CODE)
    if any(not end for _, end in _SCORE_RANGE.findall(value)):
        reasons.append(_SCORE)
    if any(not _DEADLINE_VALUE.match(value, m.end()) for m in _DEADLINE_LABEL.finditer(value)):
        reasons.append(DEADLINE)
    return reasons


def choose(basic: str, standard: str) -> str:
    """优先保留 Basic。Standard 需要改善质量，同时保留可用的原有关键证据。"""
    original, candidate = _compact(basic), _compact(standard)
    before, after = set(issues(basic)), set(issues(standard))
    if not before or not candidate or _UNREADABLE in after or _GARBLED in after:
        return "basic"
    if not original or _UNREADABLE in before:
        return "standard"
    if not after < before:
        return "basic"
    # 少量孤立字符或删掉问题字段可能看似更干净，不能据此替换原页。
    if sum(c.isalnum() for c in candidate) * 2 < sum(c.isalnum() for c in original):
        return "basic"
    if not preserves_evidence(basic, standard):
        return "basic"
    return "standard"


# 仅当上页以截止日期结尾，下页首行才有可能是跨页的时刻。
_SPLIT = re.compile(rf'(?:\(北京时间\))?{_DATE}[,。]?$')
_HEAD_TIME = re.compile(rf'^(?:上午|下午)?{_TIME}(?:\(北京时间\))?[。.,]?$')


def ends_with_deadline(text: str) -> bool:
    value = _compact(text)
    return any(_SPLIT.fullmatch(value, m.end()) for m in _DEADLINE_LABEL.finditer(value))


def first_time(text: str) -> str:
    first = text.strip().partition('\n')[0].strip()
    return first if _HEAD_TIME.fullmatch(_compact(first)) else ''


def normalized_time(text: str) -> str:
    return _compact(text).rstrip('。.,')
