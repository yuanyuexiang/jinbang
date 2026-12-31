"""企业原件的导入和 OCR 复核使用相同的业务字段。"""

REGISTRY_NAMES = ('名称', '企业名称', '市场主体名称')
PARTY_NAMES = {
    'contract': ('乙方', '乙方名称', '卖方', '供应商'),
    'award': ('中标供应商名称', '成交供应商名称', '中标单位', '中标成交供应商名称'),
}
ORGANIZATION_NAMES = (
    '企业名称', '单位名称', '信用主体名称', '主体名称', '机构名称', '编制单位', '被审计单位',
    '申请单位', '获证组织', '制造商', '生产单位', '委托单位', '受检单位',
)
CREDIT_LABELS = ('统一社会信用代码', '统一信用代码')
CONTRACT_AMOUNTS = ('合同金额', '合同总额', '合同总价')
AWARD_AMOUNTS = ('中标金额', '成交金额', '中标成交金额')
FINANCIAL_AMOUNTS = {
    'revenue_wan': '营业收入', 'net_profit_wan': '净利润',
    'asset_wan': '资产总额', 'liability_wan': '负债总额',
}
