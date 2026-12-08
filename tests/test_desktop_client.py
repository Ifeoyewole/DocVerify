import fitz
import pytest
from fastapi.testclient import TestClient
from docverify import cli
from docverify.api import create_app
from docverify.client import DesktopClient
from docverify.storage import initialize, db

@pytest.fixture
def desktop(tmp_path, monkeypatch):
    home=tmp_path/'instance';initialize(home)
    api=TestClient(create_app(home,'Test University'))
    calls=[]
    def request(base,method,route,body=None,token=None):
        calls.append((method,route,body))
        res=api.request(method,route,json=body,headers={'Authorization':'Bearer '+token} if token else {})
        res.raise_for_status();return res.json()
    monkeypatch.setattr(cli,'request',request)
    c=DesktopClient('http://127.0.0.1:8000',home/'public.pem',(home/'admin.token').read_text())
    src=tmp_path/'original.pdf';out=tmp_path/'issued.pdf'
    with fitz.open() as pdf:
        page=pdf.new_page();page.insert_text((50,50),'Private sample');pdf.save(src)
    return home,api,c,src,out,calls

def test_desktop_roundtrip(desktop):
    home,api,c,src,out,calls=desktop
    assert c.login()['role']=='administrator'
    record=c.issue(src,out,'Academic certificate')
    assert c.documents()['total']==1
    assert c.documents()['active']==1
    assert c.lookup(record['document_id'])['integrity']=='not_checked'
    assert c.verify(out)['result']=='authentic'
    assert c.revoke(record['document_id'])['status']=='revoked'
    assert c.documents()['revoked']==1
    assert c.verify(out)['result']=='revoked'
    assert not list(home.rglob('*.pdf'))
    for _,_,body in calls:
        if body: assert set(body)<= {'document_id','sha256','document_type'}

def test_admin_routes_protected(desktop):
    _,api,c,_,_,_=desktop
    for route in ('/api/admin/session','/api/admin/documents'):
        assert api.get(route).status_code==401
        assert api.get(route,headers={'Authorization':'Bearer wrong'}).status_code==401
    public=DesktopClient(c.base,c.public_key)
    with pytest.raises(ValueError,match='login required'): public.documents()
    with pytest.raises(ValueError,match='token'): public.login()

def test_list_validation(desktop):
    home,api,c,src,out,_=desktop
    c.issue(src,out,'Certificate')
    assert not c.documents(100)['records']
    headers={'Authorization':'Bearer '+c.token}
    assert api.get('/api/admin/documents?limit=101',headers=headers).status_code==422
    with db(home) as con: con.execute("UPDATE documents SET document_type='Modified'")
    assert api.get('/api/admin/documents',headers=headers).status_code==409

def test_no_overwrite(desktop):
    _,_,c,src,out,_=desktop
    out.write_bytes(b'keep')
    with pytest.raises(ValueError,match='new file'): c.issue(src,out,'Certificate')
    assert out.read_bytes()==b'keep'

def test_wrong_public_key_cannot_confirm_issue(desktop,tmp_path):
    _,_,c,src,out,_=desktop
    other=tmp_path/'other';initialize(other)
    wrong=DesktopClient(c.base,other/'public.pem',c.token)
    with pytest.raises(ValueError,match='DO NOT distribute'): wrong.issue(src,out,'Certificate')
    assert out.exists()
    with pytest.raises(ValueError,match='signature'): wrong.documents()


def test_inline_issuance_and_local_preview(desktop):
    from docverify.pdf import extract_id, preview_pdf
    _, _, c, src, out, calls = desktop
    record = c.issue(src, out, 'Certificate', 'bottom-right')
    with fitz.open(out) as pdf:
        assert pdf.page_count == 1
        assert 'Private sample' in pdf[0].get_text()
        assert len(pdf[0].get_images()) == 1
    assert extract_id(out) == record['document_id']
    assert c.verify(out)['result'] == 'authentic'
    before = len(calls)
    assert preview_pdf(out).startswith(b'\x89PNG\r\n\x1a\n')
    assert len(calls) == before
    for _, _, body in calls:
        if body:
            assert set(body) <= {'document_id', 'sha256', 'document_type'}


def test_inline_refuses_overlap_without_registering(desktop):
    _, _, c, src, out, calls = desktop
    with pytest.raises(ValueError, match='overlaps'):
        c.issue(src, out, 'Certificate', 'top-left')
    assert not out.exists()
    assert not calls


def test_batch_preserves_independent_outcomes(desktop, tmp_path):
    _, _, c, src, _, _ = desktop
    malformed = tmp_path / 'broken.pdf'
    malformed.write_bytes(b'not a PDF')
    dest = tmp_path / 'batch'
    dest.mkdir()
    results = c.issue_batch([src, malformed], dest, 'Certificate')
    assert [r['result'] for r in results] == ['issued', 'failed']
    assert c.verify(results[0]['output'])['result'] == 'authentic'
    assert not (dest / 'broken-verified.pdf').exists()
    assert c.documents()['total'] == 1


def test_batch_duplicate_names_preflight(desktop, tmp_path):
    _, _, c, src, _, calls = desktop
    dest = tmp_path / 'batch'
    dest.mkdir()
    with pytest.raises(ValueError, match='Duplicate'):
        c.issue_batch([src, src], dest, 'Certificate')
    assert not list(dest.iterdir())
    assert not calls


def test_batch_uncertain_registration_is_reported(desktop, tmp_path):
    _, _, c, src, _, _ = desktop
    other = tmp_path / 'other'
    initialize(other)
    wrong = DesktopClient(c.base, other / 'public.pem', c.token)
    dest = tmp_path / 'batch'
    dest.mkdir()
    row = wrong.issue_batch([src], dest, 'Certificate')[0]
    assert row['result'] == 'registration_uncertain'
    assert 'DO NOT distribute' in row['error']
    assert (dest / 'original-verified.pdf').exists()
    assert c.lookup(row['document_id'])['status'] == 'active'
