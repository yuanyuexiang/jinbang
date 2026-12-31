"""按页决定是否复读，原始证据不做猜测、改写或跨引擎拼接。"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter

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
_AMOUNT = r"-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:亿元|万元|元|%)"
_CREDIT = re.compile(r"统一社会信用代码(?=[:|A-Za-z0-9]|$)[:|]*([A-Za-z0-9]*)", re.MULTILINE)
_GARBLED_TEXT = re.compile(r"[\ufffd\x00-\x1f\ue000-\uf8ff]|[?□]{3,}|(?:\(cid:\d+\)){2,}")
_SUBJECT_LABELS = ("名称", "企业名称", "市场主体名称", "乙方名称", "乙方", "供应商", "卖方",
                   "中标单位", "中标供应商名称", "成交供应商名称", "中标成交供应商名称")
_SUBJECT = re.compile(r"(?:" + "|".join(r"\s*".join(s) for s in _SUBJECT_LABELS) + r")(?:\s*:|\s+)(.*)")
_NUMERIC_CELL = re.compile(r"-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")


def garbled(text: str) -> bool:
    return bool(_GARBLED_TEXT.search(_compact(text)))


def _codes(text: str) -> list[str]:
    # 标签可与代码分行，但下一行的英文、编号不能成为代码的一部分。
    value = '\n'.join(_compact(line) for line in text.splitlines() if line.strip())
    value = re.sub(r'(统一社会信用代码[:|]*)\n(?=[A-Za-z0-9])', r'\1', value)
    codes = []
    for raw in _CREDIT.findall(value):
        try:
            codes.append(credit_code(raw))
        except ValueError:
            codes.append("")
    return codes


def _protected(text: str) -> Counter[str]:
    """核对金额与日期的完整值，避免把 152 万误认为保留了 52 万。"""
    value = _compact(text)
    tokens = Counter(s.replace(',', '') for s in re.findall(rf"(?<![\d.])(?:{_DATE}|{_AMOUNT})", value))
    money_table = re.search(r'限价|金额|总价|单价|报价|[亿万]元', value)
    for line in unicodedata.normalize('NFKC', text).splitlines():
        cells = re.split(r'\s{2,}|[\t|]', line.strip())
        for i, cell in enumerate(cells):
            match = _SUBJECT.fullmatch(cell.strip())
            if match or _compact(cell) in _SUBJECT_LABELS:
                raw = match[1] if match else ''
                if not raw.strip() and i + 1 < len(cells):
                    raw = cells[i + 1]
                if raw.strip() and not garbled(raw):
                    tokens['主体' + _compact(raw)] += 1
            # 以表头标单位的金额在数据行里只有数字，保留单元格边界。
            if money_table and _NUMERIC_CELL.fullmatch(cell.strip()):
                tokens['数值' + cell.strip().replace(',', '')] += 1
    for label in _DEADLINE_LABEL.finditer(value):
        tokens["截止时间"] += 1
        if match := _DEADLINE_VALUE.match(value, label.end()):
            tokens[f"截止时间{match[1]} {match[2]}"] += 1
    for start, end in _SCORE_RANGE.findall(value):
        tokens[f"评分起点{start}"] += 1
        if end:
            tokens[f"评分区间{start}至{end}"] += 1
    codes = _codes(text)
    tokens["统一社会信用代码"] = len(codes)
    tokens.update(code for code in codes if code)
    return tokens


def _compact(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).split())


def preserves_evidence(original: str, candidate: str) -> bool:
    return not (_protected(original) - _protected(candidate))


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
