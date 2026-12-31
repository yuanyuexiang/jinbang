"""MinerU 声明的页号、识别结果质量及证据链的回归测试，无须下载模型。"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from jb_kb import attachment_import, mineru_ocr, text_evidence
from jb_kb.mineru_ocr import MinerUError
from jb_kb.text_evidence import read_evidence

DEADLINE = '首次响应文件提交的截止时间（首次响应截止时间，下同）：2026年12月06日'
NATIVE = '这是一页可以直接读取的采购文件正文，含税最高限价为55.8832万元。'
CODE = '91320100MA12345670'


@pytest.fixture
def sample(tmp_path):
    path = tmp_path / '混合 文档.pdf'
    path.write_bytes(b'fixture')
    return path


def simulate(monkeypatch, texts, basic, standard):
    calls = []

    def run(source, numbers, tier):
        calls.append((tier, numbers.copy()))
        output = basic if tier == 'basic' else standard
        if isinstance(output, Exception):
            raise output
        return output

    monkeypatch.setattr(text_evidence, '_pdf_text', lambda src, limit: texts[:limit])
    monkeypatch.setattr(mineru_ocr, 'recognize', run)
    return calls


def test_batch_and_selective_fallback_keep_original_page_numbers(sample, monkeypatch):
    calls = simulate(monkeypatch, [NATIVE, '', '', NATIVE, '', ''],
                     {2: '企业营业执照', 3: '采购编号：□□□', 6: '验收报告'},
                     {3: '采购编号：TJ032666', 5: '含税限价 55.8832 万元'})
    result = read_evidence(sample)
    assert calls == [('basic', [2, 3, 5, 6]), ('standard', [3, 5])]
    assert [p['page'] for p in result['pages']] == [1, 2, 3, 4, 5, 6]
    assert [p.get('tier', p['method']) for p in result['pages']] == [
        'text', 'basic', 'standard', 'text', 'standard', 'basic']
    assert result['pages'][2]['text'] == '采购编号：TJ032666'
    assert read_evidence(sample) == result and len(calls) == 2
    monkeypatch.setattr(mineru_ocr, 'VERSION', 'test-version')
    assert read_evidence(sample) == result and len(calls) == 4


def test_native_only_and_explicit_page_cap(sample, monkeypatch):
    calls = simulate(monkeypatch, [NATIVE] * 13, {}, {})
    data = read_evidence(sample)
    assert len(data['pages']) == 12 and '前12页' in data['notes'][0] and not calls
    calls = simulate(monkeypatch, [NATIVE, '', NATIVE], {}, {})
    data = read_evidence(sample, ocr_pages=0)
    assert [p['page'] for p in data['pages']] == [1, 3] and not calls
    assert '第2页' in data['notes'][0]


def test_basic_failure_recovers_using_standard(sample, monkeypatch):
    calls = simulate(monkeypatch, [NATIVE, ''], MinerUError('Basic 超时'), {2: '识别到的内容'})
    result = read_evidence(sample)
    assert result['pages'][1]['tier'] == 'standard'
    read_evidence(sample)
    assert calls == [('basic', [2]), ('standard', [2])] * 2


def test_standard_failure_preserves_text_and_retries_on_next_request(sample, monkeypatch):
    calls = simulate(monkeypatch, ['', NATIVE, ''], {1: DEADLINE}, MinerUError('Standard 超时'))
    result = read_evidence(sample)
    assert [p['text'] for p in result['pages']] == [DEADLINE, NATIVE]
    assert 'Standard 超时' in result['notes'] and any('第3页' in s for s in result['notes'])
    read_evidence(sample)
    assert calls == [('basic', [1, 3]), ('standard', [1, 3])] * 2


def test_short_native_fragment_survives_two_failures(sample, monkeypatch):
    simulate(monkeypatch, ['原件摘要'], MinerUError('Basic 异常'), MinerUError('Standard 异常'))
    data = read_evidence(sample)
    assert data['pages'] == [{'method': 'text', 'page': 1, 'text': '原件摘要'}]
    assert any('Standard' in s for s in data['notes'])


@pytest.mark.parametrize('header', ['15:00。', ''])
def test_split_deadline_does_not_move_time_onto_wrong_page(sample, monkeypatch, header):
    calls = simulate(monkeypatch, ['', ''], {1: DEADLINE, 2: header + '\n提交方式'}, {})
    crops = []

    def crop(source, number):
        crops.append(number)
        return '15:00。'

    monkeypatch.setattr(text_evidence, '_header_time', crop)
    data = read_evidence(sample)
    assert calls == [('basic', [1, 2])]
    assert crops == ([] if header else [2])
    assert data['pages'][0]['text'] == DEADLINE
    assert data['pages'][1]['text'] == '15:00。\n提交方式'
    assert bool(data['pages'][1].get('header_tier')) == (not header)


def test_malformed_or_empty_crop_is_not_mistaken_for_a_time(sample, monkeypatch):
    calls = simulate(monkeypatch, ['', ''], {1: DEADLINE, 2: '递交方式'}, {1: DEADLINE})
    monkeypatch.setattr(text_evidence, '_header_time', lambda *args: '')
    d = read_evidence(sample)
    assert d['pages'][1]['text'] == '递交方式'
    assert calls[-1] == ('standard', [1]) and any('缺少日期或时刻' in s for s in d['notes'])


@pytest.mark.parametrize('header', ['15:00。\n', ''])
def test_recovered_header_preserves_full_page_and_appears_once(sample, monkeypatch, header):
    calls = simulate(monkeypatch, ['', ''], {1: DEADLINE}, {2: header + '提交方式'})
    monkeypatch.setattr(text_evidence, '_header_time', lambda *args: '15:00。')
    data = read_evidence(sample)
    assert calls == [('basic', [1, 2]), ('standard', [2])]
    assert data['pages'][1]['text'] == '15:00。\n提交方式'


def test_runner_has_no_remote_inference_and_preserves_html_rows(sample, monkeypatch):
    monkeypatch.setenv('MINERU_MODEL_VLM_SERVER_URL', 'https://example.invalid')
    monkeypatch.setenv('MINERU_LLM_AIDED_FEATURES_TITLE_LEVELING', 'true')
    monkeypatch.setenv('JB_SECRET_KEY', 'dummy')
    outputs = []

    def run(cmd, *, env, timeout, **kw):
        assert cmd[1:3] == ['parse', str(sample.resolve())] and cmd[-2:] == ['--pages', '2,5']
        assert '--remote' not in cmd and '--remote-url' not in cmd
        assert env['MINERU_MODEL_SOURCE'] == 'local' and not env['MINERU_MODEL_VLM_SERVER_URL']
        assert env['MINERU_LLM_AIDED_FEATURES_TITLE_LEVELING'] == 'false' and 'JB_SECRET_KEY' not in env
        assert env['MINERU_TELEMETRY_DISABLED'] == '1' and 0 < timeout < 600
        target = Path(cmd[cmd.index('-o') + 1])
        outputs.append(target)
        table = '<table><tr><th>包号</th><th>金额</th></tr><tr><td>包40</td><td>55.8832</td></tr></table>'
        target.write_text(json.dumps({'pages': [
            {'page_idx': 1, 'blocks': [{'type': 'table', 'content': [{'type': 'table_body', 'content': table}]}]},
            {'page_idx': 4, 'blocks': [{'type': 'text', 'content': [
                {'type': 'text', 'content': '附件'}, {'type': 'text', 'content': '名称'}]}]},
        ]}))

    monkeypatch.setattr(subprocess, 'run', run)
    assert mineru_ocr.recognize(sample, [2, 5], 'basic') == {2: '包号  金额\n包40  55.8832', 5: '附件名称'}
    assert not outputs[0].exists()


@pytest.mark.parametrize('failure', [FileNotFoundError('private file'), subprocess.TimeoutExpired('private', 1),
                                     subprocess.CalledProcessError(1, 'private'), '{', '{"pages":[{"page_idx":7}]}'])
def test_runtime_failure_is_visible_and_not_cached(sample, monkeypatch, failure):
    def fail(cmd, **kwargs):
        if isinstance(failure, Exception):
            raise failure
        Path(cmd[cmd.index('-o') + 1]).write_text(failure)

    monkeypatch.setattr(text_evidence, '_pdf_text', lambda *_: [''])
    monkeypatch.setattr(subprocess, 'run', fail)
    data = read_evidence(sample)
    assert not data['pages'] and not (sample.parent / '.text-evidence').exists()
    assert 'Standard' in str(data['notes']) and 'private' not in str(data['notes'])


def test_registry_field_recovery_preserves_evidence_and_avoids_duplicate_review(sample, monkeypatch):
    basic = '营业执照\n名称：联调测试企业有限公司'
    calls = simulate(monkeypatch, [''], {1: basic}, {1: basic + '\n统一社会信用代码：' + CODE})
    d = attachment_import.extract_original(str(sample), '执照.pdf', 'registry', None, 'attachment-1')
    assert calls == [('basic', [1]), ('standard', [1])]
    code, src = d['fields']['credit_code']
    assert code == CODE and src.page == 1 and src.attachment_id == 'attachment-1'
    assert 'Standard' in d['checks'][0]['detail']
    sample.write_bytes(b'changed')
    calls = simulate(monkeypatch, [''], {1: basic + '\n统一社会信用代码：913201'}, {1: basic})
    d = attachment_import.extract_original(str(sample), '执照.pdf', 'registry', None)
    assert not d['fields'] and calls == [('basic', [1]), ('standard', [1])]


def test_registry_table_keeps_each_label_separate(sample, monkeypatch):
    text = f'营业执照\n名称  测试企业  统一社会信用代码  {CODE}\n住所  测试市  法定代表人  测试法人'
    calls = simulate(monkeypatch, [''], {1: text}, {})
    data = attachment_import.extract_original(str(sample), '执照.pdf', 'registry', None)
    assert {k: v[0] for k, v in data['fields'].items()} == {
        'name': '测试企业', 'credit_code': CODE, 'address': '测试市', 'legal_person': '测试法人'}
    assert calls == [('basic', [1])]


def test_registry_does_not_ignore_conflicting_subjects(sample, monkeypatch):
    first = f'营业执照\n名称：测试企业\n统一社会信用代码：{CODE}'
    second = '营业执照\n名称：另一企业\n统一社会信用代码：91320100MA12345683'
    calls = simulate(monkeypatch, ['', ''], {1: first, 2: second}, {1: first})
    data = attachment_import.extract_original(str(sample), '执照.pdf', 'registry', None)
    assert not data['fields'] and not data['records']
    assert calls == [('basic', [1, 2])]


def test_contract_missing_field_review_keeps_later_pages_and_rejects_wrong_identity(sample, monkeypatch):
    cp = attachment_import.CompanyProfile(name='测试企业')
    first = '服务合同\n乙方：测试企业'
    second = '合同金额：10万元'
    calls = simulate(monkeypatch, ['', ''], {1: first, 2: second}, {1: first + '\n项目名称：服务项目'})
    data = attachment_import.extract_original(str(sample), '合同.pdf', 'contract', cp)
    assert data['records'][0]['field_origins']['amount_wan'].page == 2
    assert calls == [('basic', [1, 2]), ('standard', [1])]
    sample.write_bytes(b'other')
    calls = simulate(monkeypatch, [''], {1: '服务合同\n乙方：其他企业'}, {1: first + '\n项目名称：服务项目'})
    data = attachment_import.extract_original(str(sample), '合同.pdf', 'contract', cp)
    assert not data['records'] and calls == [('basic', [1])]


def test_both_tiers_share_document_timeout_and_next_document_can_retry(sample, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(mineru_ocr.time, 'monotonic', lambda: now[0])
    monkeypatch.setattr(text_evidence, '_pdf_text', lambda *_: [''])
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd[cmd.index('--tier') + 1])
        now[0] += 600
        raise subprocess.TimeoutExpired('mineru-kit', 1)

    monkeypatch.setattr(subprocess, 'run', run)
    for _ in range(2):
        result = read_evidence(sample)
        assert '分段上传' in str(result['notes'])
    assert calls == ['basic', 'basic']


def test_registry_never_combines_two_partial_licenses(sample, monkeypatch):
    first = '营业执照\n名称：甲企业'
    second = f'营业执照\n统一社会信用代码：{CODE}'
    simulate(monkeypatch, ['', ''], {1: first, 2: second}, {1: first})
    result = attachment_import.extract_original(str(sample), '执照.pdf', 'registry', None)
    assert not result['fields'] and not result['records']


@pytest.mark.parametrize('suffix', ['', '\n统一社会信用代码：913201'])
def test_review_cannot_change_the_company_when_adding_a_code(sample, monkeypatch, suffix):
    original = '营业执照\n名称：甲企业' + suffix
    changed = f'营业执照\n名称：乙企业\n统一社会信用代码：{CODE}'
    simulate(monkeypatch, [''], {1: original}, {1: changed})
    result = attachment_import.extract_original(str(sample), '执照.pdf', 'registry', None)
    assert not result['fields'] and not result['records']


def test_registry_ignores_unrelated_fields_on_another_license(sample, monkeypatch):
    first = f'营业执照\n名称：甲企业  住所：测试市\n统一社会信用代码：{CODE}'
    simulate(monkeypatch, ['', ''], {1: first, 2: '营业执照\n法定代表人：张某'}, {})
    result = attachment_import.extract_original(str(sample), '执照.pdf', 'registry', None)
    assert result['fields']['name'][0] == '甲企业'
    assert result['fields']['address'][0] == '测试市'
    assert 'legal_person' not in result['fields']


def test_native_amount_survives_conflicting_ocr(sample, monkeypatch):
    calls = simulate(monkeypatch, ['合同金额：38万元'], {1: '合同金额：88万元'}, {1: '合同金额：58万元'})
    result = read_evidence(sample)
    assert calls == [('basic', [1]), ('standard', [1])]
    assert result['pages'] == [{'method': 'text', 'page': 1, 'text': '合同金额：38万元'}]
    assert '核对' in str(result['notes'])


def test_garbled_long_pdf_text_uses_basic(sample, monkeypatch):
    calls = simulate(monkeypatch, ['(cid:321)' * 10], {1: '原件的可读内容'}, {})
    assert read_evidence(sample)['pages'][0]['text'] == '原件的可读内容'
    assert calls == [('basic', [1])]


def test_conflicting_header_times_are_flagged(sample, monkeypatch):
    simulate(monkeypatch, ['', ''], {1: DEADLINE}, {2: '16:00。\n提交方式'})
    monkeypatch.setattr(text_evidence, '_header_time', lambda *args: '15:00。')
    result = read_evidence(sample)
    assert any('15:00' in note and '16:00' in note and '不一致' in note for note in result['notes'])
    assert not (sample.parent / '.text-evidence').exists()


def test_basic_header_time_cannot_change_in_whole_page_review(sample, monkeypatch):
    calls = simulate(monkeypatch, ['', ''], {1: DEADLINE, 2: '15:00。\n编号□□□'},
                     {2: '16:00。\n编号123'})
    result = read_evidence(sample)
    assert result['pages'][0]['text'] == DEADLINE
    assert result['pages'][1]['text'].startswith('15:00')
    assert any('15:00' in x and '16:00' in x and '不一致' in x for x in result['notes'])
    read_evidence(sample)
    assert calls == [('basic', [1, 2]), ('standard', [2])] * 2


def test_contract_preview_rejects_swapped_amounts_and_reports_conflict(sample, monkeypatch):
    cp = attachment_import.CompanyProfile(name='甲企业')
    header = '服务合同\n乙方：甲企业\n项目名称：合成项目\n'
    basic = header + '合同金额：38万元\n质保金：5万元\n编号□□□'
    standard = header + '合同金额：5万元\n质保金：38万元\n编号123'
    simulate(monkeypatch, [''], {1: basic}, {1: standard})
    result = attachment_import.extract_original(str(sample), '合同.pdf', 'contract', cp)
    record, = result['records']
    assert record['data']['amount_wan'] == 38
    assert record['field_origins']['amount_wan'].excerpt == '合同金额：38万元'
    assert '金额' in result['checks'][0]['detail'] and '冲突' in result['checks'][0]['detail']
    assert not (sample.parent / '.text-evidence').exists()


def test_garbled_footer_does_not_invalidate_readable_native_fields(sample, monkeypatch):
    original = '服务合同\n乙方：甲企业\n项目名称：合成项目\n合同金额：38万元'
    calls = simulate(monkeypatch, [original + '\n\ufffd'], {1: original.replace('38', '88')},
                     {1: original.replace('38', '98')})
    result = attachment_import.extract_original(str(sample), '合同.pdf', 'contract',
                                                attachment_import.CompanyProfile(name='甲企业'))
    assert result['records'][0]['data']['amount_wan'] == 38
    assert '金额' in result['checks'][0]['detail']
    assert calls == [('basic', [1]), ('standard', [1])]


@pytest.mark.parametrize('label', ['单位名称', '获证组织', '被审计单位', '受检单位', '生产单位', '委托单位'])
def test_subject_disagreement_blocks_both_companies(sample, monkeypatch, label):
    basic = f'资质证书\n{label}：乙企业\n证书编号：Z-001\n编号□□□'
    standard = basic.replace('乙企业', '甲企业').replace('□□□', '123')
    simulate(monkeypatch, [''], {1: basic}, {1: standard})
    for name in ['甲企业', '乙企业']:
        result = attachment_import.extract_original(str(sample), '证书.pdf', 'certificate',
                                                    attachment_import.CompanyProfile(name=name))
        assert not result['records'] and not result['fields']
        assert '主体' in result['checks'][0]['detail']


def test_missing_field_review_promotes_only_successful_evidence(sample, monkeypatch):
    basic = '服务合同\n乙方：甲企业\n合同金额：38万元'
    standard = basic + '\n项目名称：复核补全'
    calls = simulate(monkeypatch, ['', NATIVE], {1: basic}, {1: standard})
    cp = attachment_import.CompanyProfile(name='甲企业')
    for aid in ['first', 'second']:
        result = attachment_import.extract_original(str(sample), '合同.pdf', 'contract', cp, aid)
        record, = result['records']
        assert record['data']['project'] == '复核补全'
        assert record['origin'].attachment_id == aid
        assert 'Standard' in result['checks'][0]['detail']
    first, second = read_evidence(sample)['pages']
    assert first['text'] == standard and first['tier'] == 'standard' and first['reviewed']
    assert second == {'text': NATIVE, 'method': 'text', 'page': 2}
    assert calls == [('basic', [1]), ('standard', [1])]


def test_conflicting_field_review_cannot_poison_basic_cache(sample, monkeypatch):
    basic = '服务合同\n乙方：甲企业\n合同金额：38万元\n质保金：5万元'
    standard = '服务合同\n乙方：甲企业\n合同金额：5万元\n质保金：38万元\n项目名称：合成项目'
    simulate(monkeypatch, [''], {1: basic}, {1: standard})
    result = attachment_import.extract_original(str(sample), '合同.pdf', 'contract',
                                                attachment_import.CompanyProfile(name='甲企业'))
    assert not result['records'] and '金额' in result['checks'][0]['detail']
    assert read_evidence(sample)['pages'][0]['text'] == basic


def test_table_line_break_does_not_concatenate_numbers():
    table = '<table><tr><td>52<br/>99</td><td>分</td></tr></table>'
    assert mineru_ocr._table(table) == '52 99  分'
