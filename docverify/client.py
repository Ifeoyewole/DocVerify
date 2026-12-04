"""Shared local issuance and desktop client operations. No PDF bytes leave this client."""
import tempfile
import shutil
from pathlib import Path
from . import cli
from .core import ID_RE, new_id, sha256_file, load_public, trusted_signature
from .pdf import stamp_pdf, verification_url


def issue_file(source, output, base, public_key, token, document_type):
    source, output = Path(source), Path(output)
    if not token:
        raise ValueError('Administrator credential required')
    document_type = document_type.strip()
    if not 1 <= len(document_type) <= 80 or any(ord(c) < 32 for c in document_type):
        raise ValueError('Select a valid generic document type (1–80 characters)')
    if output.exists() or source.resolve() == output.resolve():
        raise ValueError('Output must be a new file')
    if not Path(public_key).is_dir():
        load_public(public_key)
    doc_id = new_id()
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        staged = Path(tmp) / 'issued.pdf'
        stamp_pdf(source, staged, base, doc_id)
        digest = sha256_file(staged)
        with output.open('xb') as f, staged.open('rb') as src:
            shutil.copyfileobj(src, f)
        try:
            r = cli.request(base, 'POST', '/api/documents', {'document_id':doc_id,'sha256':digest,'document_type':document_type}, token)
            if not trusted_signature(r, public_key) or r.get('document_id') != doc_id or r.get('sha256') != digest or r.get('status') != 'active' or r.get('document_type') != document_type:
                raise ValueError('Registration signature validation failed')
        except Exception as exc:
            raise ValueError(f'Registration not confirmed; DO NOT distribute {output}. Reference {doc_id}. Verify its status before retrying. {exc}') from exc
    return r


class DesktopClient:
    def __init__(self, base, public_key, token=None):
        verification_url(base, '0'*32)
        self.base = base.rstrip('/')
        self.public_key = Path(public_key)
        if not self.public_key.is_dir():
            load_public(self.public_key)
        self.token = token

    def login(self):
        if not self.token:
            raise ValueError('Enter the administrator token')
        return cli.request(self.base, 'GET', '/api/admin/session', token=self.token)

    def sign_in(self, username, password):
        response = cli.request(self.base, "POST", "/api/auth/login", {"username": username, "password": password})
        self.token = response["token"]
        return response["account"]

    def logout(self):
        try:
            if self.token:
                cli.request(self.base, "POST", "/api/auth/logout", token=self.token)
        finally:
            self.token = None

    def manage(self, method, route, body=None):
        self.require_admin()
        return cli.request(self.base, method, route, body, self.token)

    def documents(self, offset=0):
        self.require_admin()
        r = cli.request(self.base, 'GET', f'/api/admin/documents?offset={offset}&limit=100', token=self.token)
        if any(not trusted_signature(row, self.public_key) for row in r['records']):
            raise ValueError('A document record failed local signature validation')
        return r

    def require_admin(self):
        if not self.token:
            raise ValueError('Administrator login required')

    def issue(self, source, output, document_type):
        self.require_admin()
        return issue_file(source, output, self.base, self.public_key, self.token, document_type)

    def verify(self, source, doc_id=None):
        return cli.check_file(source, self.base, self.public_key, doc_id or None)

    def lookup(self, doc_id):
        if not ID_RE.fullmatch(doc_id):
            raise ValueError('Enter a valid 32-character document reference')
        return cli.request(self.base, 'GET', f'/api/documents/{doc_id}')

    def revoke(self, doc_id):
        self.require_admin()
        if not ID_RE.fullmatch(doc_id):
            raise ValueError('Select a valid document reference')
        return cli.request(self.base, 'POST', f'/api/documents/{doc_id}/revoke', token=self.token)
