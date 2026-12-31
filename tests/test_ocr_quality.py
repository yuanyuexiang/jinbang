"""Basic 通常即可，Standard 只在证据更完整时采用。"""
import pytest
from jb_kb.ocr_quality import DEADLINE, choose, issues

CODE = '91320100MA12345670'
DATE_ONLY = '首次响应文件提交的截止时间（首次响应截止时间，下同）：2026 年 12 月 06 日'


@pytest.mark.parametrize('text', [
    '目录', '15:00。', '服务期 365 天', 'B009-300013429-00476',
    '包号 | 不含税最高限价 | 税率 | 含税最高限价\n包40 | 52.72 | 6% | 55.8832',
    '投标文件应在投标截止时间前提交。请提供统一社会信用代码及营业执照。',
    '统一社会信用代码查询\n名 称 甲乙公司',
    f'营 业 执 照\n统 一 社 会 信 用 代 码\n{CODE}\n名称 测试企业',
    DATE_ONLY + '\n15：00。', '投标截止时间为2026年12月6日上午8时30分',
    '应答截止时间 2026-12-06 15:00', '投标截止时间：2026/12/06 24:00',
])
def test_basic_keeps_readable_pages(text):
    assert issues(text) == []
    assert choose(text, '标准档识别的其他内容') == 'basic'


@pytest.mark.parametrize('text', [
    '', ' \n ', '--- | ---\n |', 'A', '???', '表格\ufffd字符', '表格\ue000字符',
    '(cid:20)(cid:32)', '统一社会信用代码：', '统 一 社 会 信 用 代 码 913201',
    '统一社会信用代码：91320100MA12345671',
])
def test_retry_blank_garbled_or_invalid_fields(text):
    assert issues(text)
    assert choose(text, '') == 'basic'


def test_retain_deadline_date_and_escalate_missing_time():
    assert DEADLINE in issues(DATE_ONLY)
    assert DEADLINE in issues('投标截止时间：2026年12月06日29:00')
    assert choose(DATE_ONLY, DATE_ONLY + '15:00') == 'standard'
    assert choose(DATE_ONLY, DATE_ONLY.replace('06 日', '07 日') + '15:00') == 'basic'
    assert choose(DATE_ONLY, '计划日期为2026年12月06日，详见资格预审公告。') == 'basic'


def test_standard_must_improve_recognition_without_losing_evidence():
    bad = '营业执照\n统一社会信用代码：91320100MA12345671'
    assert choose('', '营业执照') == 'standard'
    assert choose('??', '投标文件') == 'standard'
    assert choose('表格\ufffd字符', '表格完整字符') == 'standard'
    assert choose(bad, '营业执照\n统一社会信用代码：' + CODE) == 'standard'
    assert choose(bad, '营业执照\n名称：某省某市某县某公司营业执照') == 'basic'
    assert choose(bad, '营业执照\n统一社会信用代码：91320100MA12345672') == 'basic'
    assert choose('申请号\ufffd\n投标限价：52万元', '申请号123\n投标限价：152万元') == 'basic'
    assert choose('招标投标材料企业供应商资质审核信息表\ufffd', '审核表') == 'basic'


def test_standard_must_retain_a_valid_code_even_when_repairing_other_text():
    original = f'营业执照\n统一社会信用代码：{CODE}\n企业名称：\ufffd\ufffd'
    changed = original.replace(CODE, '91320100MA12345683').replace('\ufffd\ufffd', '测试公司')
    assert not issues(changed)
    assert choose(original, changed) == 'basic'


def test_broken_score_requires_recovery_of_the_same_interval():
    basic = '不良行为处理情况通报（-30-分）  企业信用（-10-0分）'
    fixed = basic.replace('-30-分', '-30-0分')
    assert issues(basic) and not issues(fixed)
    assert choose(basic, fixed) == 'standard'
    assert choose(basic, basic.replace('（-30-分）', '')) == 'basic'
    assert choose(basic, fixed.replace('-30-', '-20-')) == 'basic'
    assert choose(basic, fixed.replace('-10-0', '-10-5')) == 'basic'


@pytest.mark.parametrize(('old', 'new'), [
    ('1,250.30万元', '2,250.30万元'), ('1,250.30万元', '250.30万元'), ('0.3亿元', '1.3亿元'),
    ('提交截止时间：2026年12月06日15:00', '提交截止时间：2026年12月06日16:00'),
])
def test_standard_must_not_change_an_existing_deadline_or_amount(old, new):
    assert choose(old + '编号□□□', new + '编号AB1') == 'basic'


def test_code_and_next_english_line_are_separate_evidence():
    basic = f'统一社会信用代码：{CODE}\nABC123'
    assert not issues(basic)
    changed = basic.replace(CODE, '91320100MA12345683')
    assert choose(basic + '\n□□□', changed) == 'basic'


@pytest.mark.parametrize(('original', 'changed'), [
    ('截止时间：2026年12月06日15:00:30', '截止时间：2026年12月06日15:00:59'),
    ('限价（万元）\n包40  55.8832', '限价（万元）\n包40  50.8832'),
    ('名称：甲企业', '名称：乙企业'),
    ('名 称 甲企业', '名称：乙企业'),
    ('名称：  甲企业', '名称：乙企业'),
    ('企 业 名 称  甲企业  法定代表人  张某', '企业名称  乙企业  法定代表人  张某'),
])
def test_standard_cannot_rewrite_readable_fields(original, changed):
    assert choose(original + '\n编号□□□', changed + '\n编号123') == 'basic'


def test_invalid_seconds_need_review():
    assert DEADLINE in issues(DATE_ONLY + '15:00:68')


@pytest.mark.parametrize('original', [
    '合同金额：38万元\n质保金：5万元',
    '合同金额：人民币  38万元\n质保金：人民币  5万元',
    '合同金额：\n38万元\n质保金：\n5万元',
    '合同总额  人民币 38 万元\n保证金  5 万元',
    '中标金额 | 38万元\n履约保证金 | 5万元',
    '营业收入：38万元\n净利润：5万元',
    '资产总额：38万元\n负债总额：5万元',
    '合同金额（万元） | 质保金（万元）\n38 | 5',
])
def test_quality_upgrade_cannot_exchange_two_amounts(original):
    swapped = original.replace('38', 'X').replace('5', '38').replace('X', '5')
    assert choose(original + '\n编号□□□', swapped + '\n编号123') == 'basic'
    assert choose(original + '\n编号□□□', original + '\n编号123') == 'standard'


def test_amount_units_belong_to_their_fields():
    original = '合同金额（万元）：38\n质保金（元）：5\n编号□□□'
    assert choose(original, '合同金额（元）：38\n质保金（万元）：5\n编号123') == 'basic'
    assert choose(original, original.replace('□□□', '123')) == 'standard'


def test_subject_roles_and_abbreviated_credit_labels_are_protected():
    original = '委托单位：甲企业\n受检单位：乙企业'
    assert choose(original + '\n□□□', '委托单位：乙企业\n受检单位：甲企业') == 'basic'
    assert choose('统一信用代码：' + CODE + '\n□□□', '统一信用代码：91320100MA12345683') == 'basic'
