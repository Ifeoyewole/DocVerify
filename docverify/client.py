"""Shared local issuance and desktop client operations. No PDF bytes leave this client."""
import tempfile
from pathlib import Path
from . import cli
from .core import ID_RE, new_id, sha256_file, load_public, trusted_signature
from .pdf import stamp_pdf, verification_url, copy_new, PLACEMENTS


class RegistrationUncertain(ValueError):
    def __init__(self, output, document_id, cause):
        self.output = output
        self.document_id = document_id
        super().__init__(f"Registration not confirmed; DO NOT distribute {output}. Reference {document_id}. Verify its status before retrying. {cause}")


def issue_file(source, output, base, public_key, token, document_type, placement="append"):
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
        stamp_pdf(source, staged, base, doc_id, placement=placement)
        digest = sha256_file(staged)
        copy_new(staged, output)
        try:
            r = cli.request(base, 'POST', '/api/documents', {'document_id':doc_id,'sha256':digest,'document_type':document_type}, token)
            if not trusted_signature(r, public_key) or r.get('document_id') != doc_id or r.get('sha256') != digest or r.get('status') != 'active' or r.get('document_type') != document_type:
                raise ValueError('Registration signature validation failed')
        except Exception as exc:
            raise RegistrationUncertain(output, doc_id, exc) from exc
    return r


def issue_batch(sources, output_dir, base, public_key, token, document_type, placement="append"):
    """Issue sequentially with isolated outcomes; never retry uncertain registrations."""
    sources = [Path(path) for path in sources]
    output_dir = Path(output_dir)
    if not 1 <= len(sources) <= 100:
        raise ValueError("Select 1–100 PDF files for a batch")
    if not output_dir.is_dir():
        raise ValueError("Select an existing output directory")
    if not token:
        raise ValueError("Administrator credential required")
    if placement not in PLACEMENTS:
        raise ValueError("Invalid QR placement")
    outputs = [output_dir / (source.stem + "-verified.pdf") for source in sources]
    if len({p.name.casefold() for p in outputs}) != len(outputs):
        raise ValueError("Duplicate output names in batch; rename the source files")
    rows = []
    for source, output in zip(sources, outputs):
        row = {"source": str(source), "output": str(output)}
        try:
            record = issue_file(source, output, base, public_key, token, document_type, placement)
            row.update(result="issued", document_id=record["document_id"])
        except RegistrationUncertain as exc:
            row.update(result="registration_uncertain", document_id=exc.document_id, error=str(exc))
        except (OSError, ValueError, RuntimeError) as exc:
            row.update(result="failed", error=str(exc))
        rows.append(row)
    return rows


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

    def issue(self, source, output, document_type, placement="append"):
        self.require_admin()
        return issue_file(source, output, self.base, self.public_key, self.token, document_type, placement)

    def issue_batch(self, sources, output_dir, document_type, placement="append"):
        self.require_admin()
        return issue_batch(sources, output_dir, self.base, self.public_key, self.token, document_type, placement)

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
