"""Live backend + GUI smoke test, using a disposable instance. Run with a desktop or Xvfb."""
import os
import sys
import time
import tempfile
import subprocess
import socket
from pathlib import Path
import tkinter as tk
import httpx
import fitz
from docverify.storage import initialize
from docverify.identity import LEGACY, bootstrap
from docverify.gui import App


def walk(w):
    yield w
    for child in w.winfo_children(): yield from walk(child)


def button(app,text):
    return next(w for w in walk(app) if isinstance(w,tk.Button) and w.cget('text')==text)


def entries(app): return [w for w in walk(app) if isinstance(w,tk.Entry)]

def set_entry(w,value): w.delete(0,'end');w.insert(0,str(value))

def wait(app):
    end=time.monotonic()+15
    while app.busy and time.monotonic()<end: app.update();time.sleep(.02)
    app.update()
    assert not app.busy,'GUI task timed out'
    assert 'failed' not in app.status.get().lower(),app.status.get()


def run():
    with tempfile.TemporaryDirectory() as tmp:
        home=Path(tmp)/'instance';initialize(home)
        with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
        base=f'http://127.0.0.1:{port}'
        env=dict(os.environ,DOCVERIFY_HOME=str(home),DOCVERIFY_ISSUER='Demo University')
        server=subprocess.Popen([sys.executable,'-m','docverify.cli','serve','--port',str(port)],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        app=None
        try:
            for _ in range(100):
                try:
                    if httpx.get(base+'/health',timeout=.3).status_code==200:break
                except httpx.HTTPError:time.sleep(.05)
            else:raise RuntimeError('Backend did not start')
            src=Path(tmp)/'sample.pdf';out=Path(tmp)/'verified.pdf'
            with fitz.open() as pdf:pdf.new_page().insert_text((40,40),'Fictional academic certificate');pdf.save(src)
            app=App();app.update()
            # Fail fast instead of allowing modal errors to block a test run.
            import docverify.gui as gui
            def fail(*args,**kwargs):raise AssertionError(args)
            gui.messagebox.showerror=fail;gui.messagebox.askyesno=lambda *a,**k:True
            for w,v in zip(entries(app),[base,home/'public.pem',(home/'admin.token').read_text()]):set_entry(w,v)
            button(app,'Administrator sign in').invoke();wait(app)
            assert app.client and app.client.token
            button(app,'Issue document').invoke();app.update()
            for w,v in zip(entries(app),[src,out]):set_entry(w,v)
            button(app,'Issue authenticated PDF').invoke();wait(app);assert out.exists()
            assert any(isinstance(w,tk.Label) and 'ISSUED —' in w.cget('text') for w in walk(app))
            button(app,'Overview').invoke();wait(app)
            if os.environ.get('DOCVERIFY_SCREENSHOT'):
                from PIL import ImageGrab
                app.update();x,y=app.winfo_rootx(),app.winfo_rooty();ImageGrab.grab(bbox=(x,y,x+app.winfo_width(),y+app.winfo_height())).save(os.environ['DOCVERIFY_SCREENSHOT'])
            button(app,'Verify PDF').invoke();app.update();set_entry(entries(app)[0],out)
            button(app,'Preview PDF').invoke();wait(app)
            assert any(isinstance(w,tk.Canvas) and getattr(w,'image',None) for w in walk(app))
            button(app,'Next page').invoke();wait(app)
            assert any(isinstance(w,tk.Label) and 'Page 2 of 2' in w.cget('text') for w in walk(app))
            button(app,'Close preview').invoke();app.update()
            button(app,'Verify file integrity').invoke();wait(app)
            assert any(isinstance(w,tk.Label) and 'AUTHENTIC —' in w.cget('text') for w in walk(app))
            tampered=Path(tmp)/'tampered.pdf'
            with fitz.open(out) as pdf:
                pdf[0].insert_text((40,100),'Changed content');pdf.save(tampered)
            set_entry(entries(app)[0],tampered)
            button(app,'Verify file integrity').invoke();wait(app)
            assert any(isinstance(w,tk.Label) and 'HASH MISMATCH —' in w.cget('text') for w in walk(app))
            button(app,'Manage documents').invoke();wait(app)
            from tkinter import ttk
            tree=next(w for w in walk(app) if isinstance(w,ttk.Treeview));tree.selection_set(tree.get_children()[0]);button(app,'Revoke selected').invoke();wait(app)
            assert tree.item(tree.get_children()[0])['values'][-1]=='Revoked'
            button(app,'Sign out').invoke();app.update()
            for w,v in zip(entries(app),[base,home/'public.pem']):set_entry(w,v)
            button(app,'Public verifier').invoke();wait(app);assert app.client.token is None
            set_entry(entries(app)[0],out);button(app,'Verify file integrity').invoke();wait(app)
            assert any(isinstance(w,tk.Label) and 'REVOKED —' in w.cget('text') for w in walk(app))
            button(app,'Sign out').invoke();app.update()
            password = 'synthetic desktop smoke passphrase'
            bootstrap(home, 'Demo University', 'desktop-root', password)

            def sign_in(username):
                for field, value in zip(entries(app), [base, home/'public.pem', password, username]):
                    set_entry(field, value)
                button(app,'Administrator sign in').invoke()
                wait(app)

            sign_in('desktop-root')
            assert app.role == 'superadmin'
            institution = next(w for w in walk(app) if isinstance(w, ttk.Treeview))
            assert LEGACY in institution.get_children()
            institution.selection_set(LEGACY)
            answers = iter(['desktop-admin', password])
            gui.simpledialog.askstring = lambda *a, **k: next(answers)
            button(app,'Add account').invoke();wait(app)
            button(app,'Reports').invoke();wait(app)
            root_token = app.client.token
            button(app,'Sign out').invoke();wait(app)
            assert httpx.get(base+'/api/admin/session',headers={'Authorization':'Bearer '+root_token}).status_code == 401
            sign_in('desktop-admin')
            assert app.role == 'institution_admin'
            button(app,'Manage documents').invoke();wait(app)
            assert any(isinstance(w, ttk.Treeview) and w.get_children() for w in walk(app))
            batch_dir=Path(tmp)/'batch';batch_dir.mkdir()
            broken=Path(tmp)/'broken.pdf';broken.write_bytes(b'not a PDF')
            gui.filedialog.askopenfilenames=lambda **kwargs:(str(src),str(broken))
            gui.filedialog.askdirectory=lambda **kwargs:str(batch_dir)
            button(app,'Batch issuance').invoke();app.update()
            button(app,'Select PDFs').invoke();button(app,'Output folder').invoke()
            placement=next(w for w in walk(app) if isinstance(w,ttk.Combobox) and 'bottom-right' in w.cget('values'))
            placement.set('bottom-right')
            button(app,'Issue batch').invoke();wait(app)
            results=next(w for w in walk(app) if isinstance(w,ttk.Treeview))
            assert [results.item(i)['values'][1] for i in results.get_children()]==['Issued','Failed']
            issued=batch_dir/'sample-verified.pdf'
            with fitz.open(issued) as pdf:
                assert pdf.page_count==1
            assert app.client.verify(issued)['result']=='authentic'
            assert not list(home.rglob('*.pdf'))
            button(app,'Sign out').invoke();wait(app)
            print('Live GUI smoke passed: legacy and managed workflows, local multipage preview, tampering detection, inline batch issuance, partial batch failure, reports, and session revocation.')
        finally:
            if app:app.destroy()
            server.terminate();server.wait(timeout=10)

if __name__=='__main__':run()
