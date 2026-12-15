"""按采购年度和原表口径装配财务数据。"""

from __future__ import annotations

import re
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from docx.oxml.ns import qn

from . import master as M

FIELDS = {
    "负债总额": "liability_wan",
    "资产总额": "asset_wan",
    "流动资产": "current_asset_wan",
    "流动负债": "current_liability_wan",
    "平均所有者权益": "average_equity_wan",
    "营业利润": "operating_profit_wan",
    "营业收入": "revenue_wan",
    "净利润": "net_profit_wan",
    "注册资本": "capital_wan",
}
RATIOS = {
    "资产负债率": ("liability_wan", "asset_wan"),
    "流动比率": ("current_asset_wan", "current_liability_wan"),
    "速动比率": ("current_asset_wan", "current_liability_wan"),
    "营业利润率": ("operating_profit_wan", "revenue_wan"),
    "净资产收益率": ("net_profit_wan", "average_equity_wan"),
}


def reports(trm, profile):
    data = defaultdict(list)
    for f in profile.financials:
        data[f.year.rstrip("年")].append(f)
    years = sorted(map(str, trm.financial_years), reverse=True) or sorted(data, reverse=True)
    founded = re.match(r"^(\d{4})(?:年|-|/|$)", profile.founded)
    return [
        (
            y,
            data[y][0] if len(data[y]) == 1 else None,
            bool(trm.since_founded and founded and y.isdigit() and int(founded[1]) >= int(y)),
        )
        for y in years
    ]


def _number(f, key):
    raw = getattr(f, key)
    if raw is not None:
        value = Decimal(str(raw))
        if value.is_finite():
            return value
    return None


def _value(f, label, unit):
    ratio = next((r for r in RATIOS if label.startswith(r)), None)
    if not ratio:
        key = next((key for prefix, key in FIELDS.items() if label.startswith(prefix)), None)
        n = _number(f, key) if key else None
        return (n * (10000 if unit == "元" else 1) if n is not None else None, unit)
    a, b = (_number(f, k) for k in RATIOS[ratio])
    if ratio == "速动比率":
        stock = _number(f, "inventory_wan")
        a = a - stock if a is not None and stock is not None else None
    # 保留无公式的旧模板百分比口径。公式中明确只做除法时用倍数。
    multiple = "倍" in label or (
        "=" in label.replace("＝", "=")
        and not re.search("[%％]", label)
        and ratio in ("流动比率", "速动比率")
    )
    if a is None or b in (None, 0):
        return None, ""
    return (a / b, "") if multiple else (a / b * 100, "%")


def _display(n, suffix):
    n = n.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if suffix in ("元", "万元") and n == int(n):
        return f"{int(n)}{suffix}"
    return f"{n}{suffix}"


def fill(doc, ctx):
    table = M.find_table(doc, ["财务指标"], min_hits=1)
    if table is None:
        return None
    prev = table._tbl.getprevious()
    unit = "万元"
    for _ in range(3):
        if prev is None or prev.tag != qn("w:p"):
            break
        text = "".join(n.text or "" for n in prev.iter(qn("w:t")))
        if re.search(r"(?:金额)?单位[：:]\s*(?:人民币)?元", M.norm(text)):
            unit = "元"
            break
        prev = prev.getprevious()
    cols = M.cells_by_grid(table.rows[0])
    years = [i for i, c in sorted(cols.items()) if re.fullmatch(r"X+年?|\d{4}年?", M.norm(c.text))]
    avg = next((i for i, c in cols.items() if M.norm(c.text) == "平均"), None)
    annual = reports(ctx.trm, ctx.profile)
    by_year = {y: (f, na) for y, f, na in annual}
    fixed = {cols[i].text.strip().rstrip("年") for i in years if cols[i].text.strip()[0].isdigit()}
    # 可变列先列有凭据的年度，缺失列沿用原占位，在指标与表后说明缺少哪一年。
    rest = iter(
        y for y, _, _ in sorted(annual, key=lambda x: x[1] is None and not x[2]) if y not in fixed
    )
    selected = {}
    for col in years:
        year = M.norm(cols[col].text).rstrip("年")
        if not year.isdigit():
            year = next(rest, "")
        if not year:
            continue
        f, na = by_year.get(year, (None, False))
        selected[col] = (year, f, na)
        if not f and not na:
            continue
        M.set_cell_text(
            cols[col], year + "年" + ("（比较数）" if f and f.report_kind == "comparative" else "")
        )
    if ctx.trm.financial_years and set(by_year) != {s[0] for s in selected.values()}:
        M.insert_paragraph_after(
            doc, table._tbl, ctx.need(None, "采购要求的财务年度与表格列不一致")
        )
    for row in table.rows[1:]:
        cells = M.distinct_cells(row)
        label = next(
            (
                M.norm(c.text)
                for c in cells[:2]
                if M.norm(c.text).startswith(tuple(RATIOS) + tuple(FIELDS))
            ),
            "",
        )
        if not label:
            continue
        grid = M.cells_by_grid(row)
        values = []
        for col, (year, f, na) in selected.items():
            cell = grid.get(col)
            if cell is None or cell.text.strip():
                continue
            if na:
                M.set_cell_text(cell, "不适用（成立次年起）")
                continue
            n, suffix = _value(f, label, unit) if f else (None, "")
            value = _display(n, suffix) if n is not None else ""
            if (
                f
                and not value
                and label.startswith("资产负债率")
                and (f.asset_wan is None or f.liability_wan is None)
                and f.asset_wan != 0
            ):
                value = f.liability_ratio
                if re.fullmatch(r"-?\d+(?:\.\d+)?[%％]", value):
                    n, suffix = Decimal(value[:-1]), "%"
            if n is not None:
                values.append((n, suffix))
            M.set_cell_text(cell, value or ctx.need(None, f"{year}年度财务指标{label}"))
        average = grid.get(avg)
        if average is not None and not average.text.strip():
            count = len(years) - sum(na for _, _, na in selected.values())
            if values and len(values) == count and len({v[1] for v in values}) == 1:
                result = _display(sum(n for n, _ in values) / count, values[0][1])
            elif not count and years:
                result = "不适用"
            else:
                result = ctx.need(None, f"财务指标{label}完整年度数据及平均值")
            M.set_cell_text(average, result)
    return table
