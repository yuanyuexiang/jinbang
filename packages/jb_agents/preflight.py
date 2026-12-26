"""生成前检查。字段路径相对所选包，批次字段以 batch_ 开头。"""
from jb_parser.trm import TRM, PackageTRM


def generation_issues(trm: TRM, pkg: PackageTRM) -> list[dict]:
    issues = []
    for key, label, value in [('batch_no', '采购编号', trm.batch_no),
                              ('batch_name', '批次名称', trm.batch_name),
                              ('pkg_no', '包号', pkg.pkg_no), ('sub_name', '分标名称', pkg.sub_name)]:
        if not value.strip():
            issues.append({'category': '招标解析待处理', 'message': f'{label}未提取',
                           'code': 'missing_field', 'field': key, 'blocking': True,
                           'action': f'对照采购原件补录{label}并保存'})
    for conflict in pkg.conflicts:
        issues.append({'category': '原文件待核对', 'message': conflict, 'code': 'source_conflict',
                       'field': 'sources', 'action': '核对来源，上传整理后的完整文件包', 'blocking': True})
    if pkg.quote_spec and not pkg.uses_quote_spec:
        issues.append({'category': '技术响应依据待核对', 'code': 'spec_missing',
                       'field': 'use_quote_spec', 'blocking': True,
                       'message': f'已找到技术规范附件，正文转引采购文件。本包报价明细有 {pkg.quote_rows} 行物资',
                       'action': '请在采购信息中核对明细，选择按清单整理技术响应或补交独立规范正文'})
    elif not pkg.uses_quote_spec and not any(
        not s.reference_only and (s.n_paragraphs > 10 or s.param_rows) for s in pkg.spec_docs
    ):
        reference = any(s.reference_only for s in pkg.spec_docs)
        issues.append({'category': '原文件待核对', 'code': 'spec_missing', 'field': 'spec_docs',
                       'message': ('已找到技术规范附件，正文转引采购文件，未匹配到可供响应的本包明细'
                                   if reference else '已找到附件，未读到可逐项响应的技术规范正文或参数表'
                                   if pkg.spec_docs else '未识别到可响应的技术规范正文'),
                       'action': ('请先核对规范附件及本包原件，确认缺件后再补交完整包'
                                  if pkg.spec_docs else '请核对本包的技术规范及附件，缺件时补交完整包'), 'blocking': True})
    for warning in trm.warnings:
        issues.append({'category': '招标原件提示', 'message': warning, 'code': 'warning',
                       'action': '以当前包号、需求清单及匹配的正文为依据，核对冲突附件', 'blocking': False})
    return issues
