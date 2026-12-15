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
    if not any(not s.reference_only and (s.n_paragraphs > 10 or s.param_rows) for s in pkg.spec_docs):
        reference = any(s.reference_only for s in pkg.spec_docs)
        issues.append({'category': '原文件待核对', 'code': 'spec_missing', 'field': 'spec_docs',
                       'message': '未识别到可响应的技术规范正文' + ('，附件仅指向采购文件' if reference else ''),
                       'action': '请核对项目名称及单独成册的规范正文，补齐后上传完整包', 'blocking': True})
    for warning in trm.warnings:
        issues.append({'category': '招标原件提示', 'message': warning, 'code': 'warning',
                       'action': '以当前包号、需求清单及匹配的正文为依据，核对冲突附件', 'blocking': False})
    return issues
