"""企业附件预览使用合成原件，覆盖鉴权、分页、内容校验和原件下载。"""
from __future__ import annotations

import shutil
import sys
from io import BytesIO

import pytest
from docx import Document
from jb_docgen import attachment_preview
from PIL import Image


def _upload(client, filename, content, mime='application/octet-stream'):
    profile = '/api/profiles/预览测试'
    assert client.put(profile, json={'name': '预览测试'}).status_code == 200
    response = client.post(f'{profile}/attachments', files={'file': (filename, content, mime)})
    assert response.status_code == 201
    return '/api/attachments/' + response.json()['id']


def _scans(fmt):
    output = BytesIO()
    first, second = (Image.new('RGB', (100, 120), color) for color in ('red', 'blue'))
    first.save(output, fmt, save_all=True, append_images=[second])
    return output.getvalue()


@pytest.mark.parametrize('fmt', ['JPEG', 'PNG', 'BMP', 'GIF', 'WEBP'])
def test_image_preview(fmt, tmp_path):
    path = tmp_path / f'资料.{fmt}'
    Image.new('RGB', (2400, 120)).save(path, fmt)
    preview = attachment_preview.render(path, 1)
    assert preview.pages == 1
    with Image.open(BytesIO(preview.png)) as image:
        assert image.format == 'PNG' and image.width < 2400 and image.width == image.height * 20


def test_preview_auth_and_original_download(client):
    content = _scans('TIFF')
    url = _upload(client, '证照.TIFF', content, 'text/html')
    assert client.get(url + '/preview', headers={'Authorization': ''}).status_code == 401
    result = client.get(url + '/preview?page=2')
    assert result.status_code == 200
    assert result.headers['content-type'] == 'image/png'
    assert result.headers['x-page-count'] == '2'
    assert result.headers['x-content-type-options'] == 'nosniff'
    assert 'no-store' in result.headers['cache-control']
    assert Image.open(BytesIO(result.content)).getpixel((10, 10))[:3] == (0, 0, 255)
    for page in (0, 3):
        assert client.get(url + f'/preview?page={page}').status_code == 422
    download = client.get(url)
    assert download.headers['content-disposition'].startswith('attachment;')
    assert download.content == content
    aid = url.split('/')[-1]
    assert client.delete(f'/api/profiles/预览测试/attachments/{aid}').status_code == 200
    assert client.get(url + '/preview').status_code == 404


@pytest.mark.skipif(not all(map(shutil.which, ('pdftoppm', 'pdfinfo'))), reason='需 Poppler')
def test_pdf_returns_only_requested_page(client, tmp_path):
    url = _upload(client, '测试.pdf', _scans('PDF'))
    result = client.get(url + '/preview?page=2')
    assert result.headers['x-page-count'] == '2'
    with Image.open(BytesIO(result.content)) as image:
        assert image.format == 'PNG' and image.getpixel((50, 50))[2] > 240
    assert not list(tmp_path.rglob('*.pages'))
    assert client.get(url + '/preview?page=3').status_code == 422


def test_local_pdf_without_poppler(client, monkeypatch):
    pytest.importorskip('pymupdf')
    url = _upload(client, '两页.pdf', _scans('PDF'))
    monkeypatch.setattr(shutil, 'which', lambda tool: None)
    result = client.get(url + '/preview?page=2')
    assert result.headers['x-page-count'] == '2'
    with Image.open(BytesIO(result.content)) as image:
        assert image.format == 'PNG' and image.getpixel((50, 50))[2] > 240


def test_pdf_browser_fallback_without_renderer(client, monkeypatch):
    content = _scans('PDF')
    url = _upload(client, '测试.pdf', content, 'text/html')
    monkeypatch.setattr(shutil, 'which', lambda tool: None)
    monkeypatch.setitem(sys.modules, 'pymupdf', None)
    result = client.get(url + '/preview')
    assert result.headers['content-type'] == 'application/pdf'
    assert result.headers['content-disposition'].startswith('inline;')
    assert result.content == content


def test_word_preview_paragraphs_and_tables(client):
    doc = Document()
    doc.add_paragraph('企业资质')
    doc.add_table(rows=1, cols=1).cell(0, 0).text = '测试证书'
    output = BytesIO()
    doc.save(output)
    url = _upload(client, '资料.docx', output.getvalue())
    result = client.get(url + '/preview').json()
    assert result['filename'] == '资料.docx'
    assert result['blocks'][0]['text'] == '企业资质'
    assert result['blocks'][1]['rows'] == [['测试证书']]


@pytest.mark.parametrize(('name', 'status'), [('页面.html', 415), ('图.svg', 415), ('文档.docx', 422),
                                             ('伪装.pdf', 422), ('伪装.png', 422)])
def test_untrusted_content_is_never_inlined(client, name, status):
    content = b'<script>alert(1)</script>'
    url = _upload(client, name, content, 'application/pdf')
    result = client.get(url + '/preview')
    assert result.status_code == status and content not in result.content
    assert client.get(url).content == content


def test_suggestion_links_keep_the_original_page(monkeypatch):
    from jb_agents import preparation
    from jb_kb.models import Attachment, CompanyProfile

    file = Attachment(id='scan', filename='合同.pdf')
    monkeypatch.setattr(preparation.attachments, 'list_attachments', lambda *_: [file])
    quote = '签订时间为2025年5月6日'
    monkeypatch.setattr(preparation, 'read_evidence', lambda _: {
        'pages': [{'page': 3, 'text': quote, 'method': 'text'}], 'notes': [],
    })

    class Model:
        def chat_json(self, *args, **kwargs):
            return {'candidates': [{'field': 'signed_date', 'value': '2025-05-06', 'quote': quote,
                                    'source_id': 'attachment-scan-p3', 'page': 9}]}

    result = preparation.suggest(None, CompanyProfile(name='测试'), 'performance', '', Model())
    for link in (result['candidates'][0], result['checked'][0]):
        assert link['attachment_id'] == 'scan' and link['page'] == 3
