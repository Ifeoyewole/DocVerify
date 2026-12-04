import hashlib
from pathlib import Path
import fitz
import pytest
from fastapi.testclient import TestClient
from docverify import cli
from docverify.api import create_app
from docverify.core import new_id, sha256_file, load_public, valid_signature
from docverify.pdf import stamp_pdf, extract_id, verification_url
from docverify.storage import initialize, db

@pytest.fixture
def setup(tmp_path):
    home = tmp_path / 'instance'
    initialize(home)
    client = TestClient(create_app(home, 'Example University'))
    headers = {'Authorization': 'Bearer ' + (home/'admin.token').read_text()}
    src = tmp_path/'original.pdf'
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((50, 50), 'Sample certificate - fictional student')
        doc.save(src)
    docid = new_id()
    issued = tmp_path/'issued.pdf'
    stamp_pdf(src, issued, 'https://verify.example', docid)
    payload = {'document_id':docid,'sha256':sha256_file(issued),'document_type':'Certificate'}
    return home, client, headers, src, issued, payload


def register(setup):
    home, client, headers, src, issued, payload = setup
    r = client.post('/api/documents', json=payload, headers=headers)
    assert r.status_code == 201
    return r.json()


def test_hash_known(tmp_path):
    p=tmp_path/'a'; p.write_bytes(b'abc')
    assert sha256_file(p) == hashlib.sha256(b'abc').hexdigest()


def test_stamp_and_reference(setup):
    _, _, _, src, issued, payload = setup
    assert extract_id(issued) == payload['document_id']
    assert sha256_file(src) != sha256_file(issued)
    with fitz.open(issued) as pdf:
        assert len(pdf) == 2
        assert len(pdf[-1].get_images()) == 1


def test_authorization(setup):
    _, c, _, _, _, p = setup
    assert c.post('/api/documents',json=p).status_code == 401
    assert c.post('/api/documents',json=p,headers={'Authorization':'Bearer wrong'}).status_code == 401
    assert c.post(f"/api/documents/{p['document_id']}/revoke").status_code == 401


def test_signed_registration_and_duplicate(setup):
    home,c,h,_,_,p=setup
    r=register(setup)
    assert valid_signature(r,load_public(home/'public.pem'))
    assert c.post('/api/documents',json=p,headers=h).status_code == 409


def test_qr_is_only_lookup(setup):
    _,c,_,_,_,p=setup; register(setup)
    docid=p['document_id']
    r=c.get(f'/api/documents/{docid}').json()
    assert r['integrity']=='not_checked' and 'sha256' not in r and 'signature' not in r
    page=c.get(f'/verify/{docid}')
    assert page.status_code == 200 and 'file integrity not checked' in page.text
    assert p['sha256'] not in page.text


def test_full_verification_and_rename(setup):
    _,c,_,_,issued,p=setup; register(setup)
    renamed=issued.with_name('renamed.pdf'); issued.rename(renamed)
    r=c.post(f"/api/documents/{p['document_id']}/verify",json={'sha256':sha256_file(renamed)}).json()
    assert r['result']=='authentic'


def test_modified_pdf_and_copied_qr(setup,tmp_path):
    _,c,_,_,issued,p=setup; register(setup)
    target=tmp_path/'tampered.pdf'
    with fitz.open(issued) as doc:
        doc[0].insert_text((50,100),'Fraudulent new content')
        doc.save(target)
    assert extract_id(target)==p['document_id']
    r=c.post(f"/api/documents/{p['document_id']}/verify",json={'sha256':sha256_file(target)}).json()
    assert r['result']=='hash_mismatch' and 'record' not in r


def test_revocation(setup):
    home,c,h,_,_,p=setup; register(setup); docid=p['document_id']
    assert c.post(f'/api/documents/{docid}/revoke',headers=h).json()['status']=='revoked'
    assert c.post(f'/api/documents/{docid}/revoke',headers=h).status_code==200
    r=c.post(f'/api/documents/{docid}/verify',json={'sha256':p['sha256']}).json()
    assert r['result']=='revoked' and valid_signature(r['record'],load_public(home/'public.pem'))
    with db(home) as con:
        assert con.execute("SELECT count(*) FROM audit WHERE event='revoked'").fetchone()[0]==1


def test_unknown_and_invalid_digest(setup):
    _,c,_,_,_,p=setup; register(setup)
    assert c.get(f'/api/documents/{new_id()}').status_code==404
    assert c.post(f"/api/documents/{p['document_id']}/verify",json={'sha256':'x'*64}).status_code==422


def test_database_tampering(setup):
    home,c,_,_,_,p=setup; register(setup)
    with db(home) as con:
        con.execute("UPDATE documents SET document_type='Changed' WHERE document_id=?",(p['document_id'],))
    assert c.get(f"/api/documents/{p['document_id']}").status_code==409
    assert c.post(f"/api/documents/{p['document_id']}/verify",json={'sha256':p['sha256']}).status_code==409


def test_local_signature_check(setup,monkeypatch):
    home,c,_,_,issued,p=setup; r=register(setup)
    def request(base,method,route,body=None,token=None):
        assert body=={'sha256':p['sha256']}
        return {'result':'authentic','record':r}
    monkeypatch.setattr(cli,'request',request)
    assert cli.check_file(issued,'https://verify.example',home/'public.pem')['result']=='authentic'
    r['issuer']='Fake issuer'
    with pytest.raises(ValueError,match='local validation'):
        cli.check_file(issued,'https://verify.example',home/'public.pem')


def test_no_overwrite_and_transport(setup):
    home,_,_,src,issued,p=setup
    with pytest.raises(ValueError): initialize(home)
    with pytest.raises(ValueError): stamp_pdf(src,issued,'https://verify.example',new_id())
    with pytest.raises(ValueError): verification_url('http://example.com',new_id())


def test_no_pdf_in_instance(setup):
    home,_,_,_,_,_=setup; register(setup)
    assert not list(home.rglob('*.pdf'))
    with db(home) as con:
        cols={r['name'] for r in con.execute('PRAGMA table_info(documents)')}
    assert 'file' not in cols and 'student_name' not in cols
