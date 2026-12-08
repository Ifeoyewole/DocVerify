"""Native Python/Tk desktop UI. File processing takes place on the local device."""
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from pathlib import Path
import io
import queue
import threading
from PIL import Image, ImageTk
from .pdf import PLACEMENTS, open_pdf, preview_pdf
from .client import DesktopClient
from .storage import home_path

BG='#f2f5f9'; NAV='#132942'; WHITE='#ffffff'; INK='#172c44'; MUTED='#54687c'; TEAL='#147d71'; RED='#b42335'; LINE='#dce4ec'

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('DocVerify | Digital Trust & Verification')
        self.geometry('1120x740'); self.minsize(900,650); self.configure(bg=BG)
        self.client=None; self.issuer=''; self.role=None; self.busy=False; self.jobs=queue.Queue(); self.offset=0
        self.connection=('http://127.0.0.1:8000', str(home_path()/'public.pem'))
        self.progress=None; self.nav_buttons={}
        self.protocol('WM_DELETE_WINDOW',self.close)
        self.style=ttk.Style(self); self.style.theme_use('clam')
        self.style.configure('Treeview',background=WHITE,fieldbackground=WHITE,foreground=INK,rowheight=32,font=('Segoe UI',10),borderwidth=0)
        self.style.configure('Treeview.Heading',background='#e8eef4',foreground=INK,font=('Segoe UI',10,'bold'),padding=8)
        self.style.map('Treeview',background=[('selected','#d0eee9')],foreground=[('selected',INK)])
        self.style.configure('TCombobox',padding=6)
        self.after(80,self.poll); self.login_screen()

    def label(self,parent,text, size=11,color=INK,bg=None,bold=False,**kw):
        return tk.Label(parent,text=text,font=('Segoe UI',size,'bold' if bold else 'normal'),fg=color,bg=bg or parent.cget('bg'),anchor='w',**kw)
    def btn(self,parent,text,command,primary=True,**kw):
        return tk.Button(parent,text=text,command=command,bg=TEAL if primary else '#e5edf3',fg=WHITE if primary else INK,activebackground='#11685f' if primary else '#d4e1ea',activeforeground=WHITE if primary else INK,relief='flat',bd=0,padx=15,pady=10,cursor='hand2',font=('Segoe UI',10,'bold'),**kw)
    def entry(self,parent,var,show=None):
        return tk.Entry(parent,textvariable=var,show=show or '',font=('Segoe UI',11),relief='solid',bd=1,bg=WHITE,fg=INK,insertbackground=INK)
    def clear(self):
        for w in self.winfo_children(): w.destroy()
    def close(self):
        if self.busy:
            messagebox.showwarning('Operation in progress','Allow the current operation to finish before closing.',parent=self); return
        if self.client and self.client.token and self.role != 'administrator':
            self.work(self.client.logout, lambda _: self.destroy())
        else:
            self.destroy()
    def work(self,fn,success,failure=None,description='Working…'):
        if self.busy: return
        self.busy=True; self.config(cursor='watch'); self.status.set(description)
        if self.progress is not None:
            self.progress.start(12)
        def run():
            try: self.jobs.put((success,fn(),None,failure))
            except Exception as exc: self.jobs.put((success,None,exc,failure))
        threading.Thread(target=run,daemon=True).start()
    def poll(self):
        try: callback,result,error,failure=self.jobs.get_nowait()
        except queue.Empty: pass
        else:
            self.busy=False; self.config(cursor=''); self.status.set('Ready')
            if self.progress is not None:
                self.progress.stop()
            if error:
                self.status.set('Operation failed — see details')
                if failure:
                    failure(error)
                messagebox.showerror('DocVerify',str(error),parent=self)
            else:
                try: callback(result)
                except Exception as exc:
                    self.status.set('Operation failed — see details')
                    messagebox.showerror('DocVerify',str(exc),parent=self)
        try:
            self.after(80,self.poll)
        except tk.TclError:
            pass
    def status_bar(self,parent):
        bar=tk.Frame(parent,bg=WHITE,padx=12,pady=5)
        bar.pack(side='bottom',fill='x')
        tk.Label(bar,textvariable=self.status,bg=WHITE,fg=MUTED,anchor='w').pack(side='left',fill='x',expand=True)
        self.progress=ttk.Progressbar(bar,mode='indeterminate',length=95)
        self.progress.pack(side='right')
    def preview_document(self,source):
        """Render locally in the worker; create Tk images only on the UI thread."""
        if self.busy:return
        if not source:
            messagebox.showwarning('Select PDF','Select a PDF before previewing.',parent=self);return
        def render(number):
            with open_pdf(source) as pdf:
                count=pdf.page_count
            return number,count,preview_pdf(source,number)
        def launch(data):
            window=tk.Toplevel(self); window.title('Local PDF preview'); window.configure(bg=BG)
            window.geometry('670x660'); window.minsize(380,350); window.transient(self)
            header=tk.Frame(window,bg=BG,padx=12,pady=8);header.pack(fill='x')
            self.label(header,Path(source).name,12,bold=True,wraplength=600).pack(fill='x')
            info=self.label(header,'',10,MUTED);info.pack(fill='x')
            controls=tk.Frame(window,bg=BG,padx=10,pady=10);controls.pack(side='bottom',fill='x')
            canvas=tk.Canvas(window,bg=WHITE,highlightthickness=0)
            scroll=ttk.Scrollbar(window,orient='vertical',command=canvas.yview);scroll.pack(side='right',fill='y')
            canvas.config(yscrollcommand=scroll.set);canvas.pack(fill='both',expand=True,padx=(10,0))
            state={'number':1,'count':1}
            def display(payload):
                if not window.winfo_exists():return
                number,count,png=payload
                with Image.open(io.BytesIO(png)) as raw:
                    image=raw.copy()
                image.thumbnail((600,1000))
                canvas.image=ImageTk.PhotoImage(image,master=window)
                canvas.delete('all');canvas.create_image(8,8,image=canvas.image,anchor='nw')
                canvas.config(scrollregion=canvas.bbox('all'));canvas.yview_moveto(0)
                state.update(number=number,count=count)
                info.config(text=f'Page {number} of {count} · local preview, not a verification result')
                prev.config(state='normal' if number>1 else 'disabled')
                nxt.config(state='normal' if number<count else 'disabled')
            def move(delta):
                if self.busy:return
                number=state['number']+delta
                if 1<=number<=state['count']:
                    self.work(lambda:render(number),display,description='Rendering local PDF page…')
            prev=self.btn(controls,'Previous page',lambda:move(-1),False);prev.pack(side='left')
            nxt=self.btn(controls,'Next page',lambda:move(1),False);nxt.pack(side='left',padx=5)
            self.btn(controls,'Close preview',window.destroy,False).pack(side='right')
            display(data)
        self.work(lambda:render(1),launch,description='Rendering local PDF preview…')
    def file_field(self,parent,label,var,kind='open',types=None,initial=None):
        self.label(parent,label,bold=True).pack(fill='x',pady=(14,5))
        r=tk.Frame(parent,bg=parent.cget('bg')); r.pack(fill='x')
        self.entry(r,var).pack(side='left',fill='x',expand=True,ipady=9)
        def choose():
            if self.busy: return
            opts={'parent':self,'filetypes':types or [('PDF documents','*.pdf'),('All files','*')]}
            if kind=='save':
                if initial and initial(): opts['initialfile']=initial()
                p=filedialog.asksaveasfilename(defaultextension='.pdf',**opts)
            else: p=filedialog.askopenfilename(**opts)
            if p: var.set(p)
        self.btn(r,'Browse…',choose,False).pack(side='left',padx=(8,0))
    def login_screen(self):
        if self.busy: return
        self.client=None; self.role=None; self.clear(); self.progress=None; self.status=tk.StringVar(value='Ready')
        left=tk.Frame(self,bg=NAV,width=330); left.pack(side='left',fill='y'); left.pack_propagate(False)
        self.label(left,'DOCVERIFY',23,WHITE,bold=True).pack(fill='x',padx=28,pady=(85,8))
        self.label(left,'Digital Trust & Verification',12,'#9fd9d3').pack(fill='x',padx=28)
        self.label(left,'Verify the file.\nProtect the contents.',23,WHITE,bold=True,justify='left').pack(fill='x',padx=28,pady=(60,16))
        self.label(left,'SHA-256 integrity checking\nEd25519 signed records\nLocal PDF processing',12,'#c5d6e6',justify='left').pack(fill='x',padx=28)
        body=tk.Frame(self,bg=BG,padx=36,pady=24); body.pack(fill='both',expand=True)
        self.label(body,'Welcome to DocVerify',25,bold=True).pack(fill='x',pady=(18,4))
        self.label(body,'Connect to a trusted verification service.',12,MUTED).pack(fill='x',pady=(0,20))
        form=tk.Frame(body,bg=WHITE,padx=24,pady=18); form.pack(fill='x')
        base=tk.StringVar(value=self.connection[0]); key=tk.StringVar(value=self.connection[1]); token=tk.StringVar()
        self.label(form,'Server URL',bold=True).pack(fill='x'); self.entry(form,base).pack(fill='x',ipady=8,pady=(5,0))
        self.file_field(form,'Trusted public key',key,types=[('Public key','*.pem'),('All files','*')])
        self.label(form,'Password (or legacy token)',bold=True).pack(fill='x',pady=(10,4)); self.entry(form,token,'•').pack(fill='x',ipady=6)
        def load_token():
            if self.busy:return
            p=filedialog.askopenfilename(parent=self,title='Select administrator token',filetypes=[('Token file','*.token'),('All files','*')]);
            if p:
                try: token.set(Path(p).read_text().strip())
                except OSError as e: messagebox.showerror('Token',str(e),parent=self)
        username = tk.StringVar()
        self.label(form, 'Username (leave blank for legacy token)', bold=True).pack(fill='x')
        self.entry(form, username).pack(fill='x', ipady=6)
        def trust_directory():
            chosen = filedialog.askdirectory(parent=self, title='Select a trusted key directory')
            if chosen:
                key.set(chosen)
        advanced=tk.Frame(form,bg=WHITE);advanced.pack(fill='x',pady=6)
        self.btn(advanced,'Use trusted key directory',trust_directory,False).pack(side='left')
        self.btn(advanced,'Load token file',load_token,False).pack(side='left',padx=5)

        def connect(admin):
            user = username.get().strip() if admin else ''
            secret=token.get() if user else token.get().strip()
            values=(base.get().strip(),key.get().strip(),secret if admin else None)
            def task():
                if user:
                    c = DesktopClient(*values[:2])
                    session = c.sign_in(user, values[2])
                else:
                    c = DesktopClient(*values)
                    if admin:
                        session=c.login()
                    else:
                        from .cli import request
                        if request(c.base,'GET','/health').get('status')!='ok':
                            raise ValueError('Verification service is unavailable')
                        session={}
                return c, session
            def done(res):
                self.client, session = res
                self.connection=values[:2]
                self.role = session.get('role')
                self.issuer = session.get('issuer') or ('Platform administration' if admin else 'Public verifier')
                token.set('')
                self.shell()
                self.show('institutions' if self.role == 'superadmin' else 'dashboard' if admin else 'verify')
            self.work(task,done)
        actions=tk.Frame(form,bg=WHITE); actions.pack(fill='x',pady=(6,0))
        self.btn(actions,'Administrator sign in',lambda:connect(True)).pack(side='left')
        self.btn(actions,'Public verifier',lambda:connect(False),False).pack(side='left',padx=10)
        self.status_bar(body)
    def shell(self):
        self.clear(); self.progress=None; self.nav_buttons={}
        top=tk.Frame(self,bg=NAV,padx=22,pady=13); top.pack(fill='x')
        self.status_bar(self)
        self.label(top,'DocVerify',20,WHITE,bold=True).pack(side='left'); self.label(top,'  |  '+self.issuer,11,'#b9cddd').pack(side='left')
        self.btn(top,'Sign out',self.sign_out,False).pack(side='right')
        main=tk.Frame(self,bg=BG); main.pack(fill='both',expand=True)
        nav=tk.Frame(main,bg=NAV,width=204); nav.pack(side='left',fill='y'); nav.pack_propagate(False)
        self.label(nav,'WORKSPACE',10,'#9fb6c9',bold=True).pack(fill='x',padx=18,pady=(24,10))
        pages = []
        if self.role in ('administrator', 'institution_admin', 'issuer'):
            pages.extend([('dashboard','Overview'), ('issue','Issue document'), ('batch','Batch issuance'), ('documents','Manage documents')])
        if self.role in ('superadmin', 'institution_admin'):
            pages.append(('institutions','Institutions and accounts'))
            pages.append(('reports','Reports'))
        if self.role in ('superadmin', 'institution_admin', 'issuer'):
            pages.append(('password','Change password'))
        pages += [('verify','Verify PDF'),('lookup','QR / reference lookup')]
        for p,label in pages:
            b=tk.Button(nav,text=label,command=lambda p=p:self.show(p),anchor='w',bg=NAV,fg=WHITE,activebackground='#26445e',activeforeground=WHITE,relief='flat',font=('Segoe UI',10),padx=18,pady=10); b.pack(fill='x')
            self.nav_buttons[p]=b
        self.label(nav,'PRIVATE BY DESIGN',9,'#9fd9d3',bold=True).pack(side='bottom',fill='x',padx=18,pady=24)
        self.content=tk.Frame(main,bg=BG,padx=28,pady=24); self.content.pack(side='left',fill='both',expand=True)

    def sign_out(self):
        if self.busy:return
        if self.role and self.role != 'administrator':
            def logout():
                import httpx
                try:
                    self.client.logout()
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code != 401:
                        raise
            self.work(logout, lambda _: self.login_screen())
        else:
            self.login_screen()

    def page_reports(self):
        self.heading('Reports', 'View aggregate registry and administrative activity by UTC date.')
        panel = self.panel()
        actions = tk.Frame(panel, bg=WHITE)
        actions.pack(fill='x')
        kind = tk.StringVar(value='registry')
        ttk.Combobox(actions, textvariable=kind, values=('registry', 'audit'), state='readonly').pack(side='left')
        tree = ttk.Treeview(panel, columns=('day', 'category', 'count'), show='headings', height=12)
        for name in ('day', 'category', 'count'):
            tree.heading(name, text=name.title())
        tree.pack(fill='both', expand=True, pady=(12, 0))

        def load(destination=None):
            from .reports import export_counts
            selected = kind.get()
            dimension = 'status' if selected == 'registry' else 'event'

            def task():
                rows = self.client.manage('GET', '/api/reports/' + selected)
                if destination:
                    export_counts(Path(destination), selected, rows)
                return rows

            def done(rows):
                tree.delete(*tree.get_children())
                for row in rows:
                    tree.insert('', 'end', values=(row['day'], row[dimension], row['count']))

            self.work(task, done)

        def export():
            path = filedialog.asksaveasfilename(parent=self, defaultextension='.csv',
                                                filetypes=[('CSV', '*.csv'), ('PDF', '*.pdf')])
            if path:
                load(path)

        self.btn(actions, 'Refresh', load, False).pack(side='left', padx=6)
        self.btn(actions, 'Export CSV or PDF', export).pack(side='left')
        load()

    def page_password(self):
        self.heading('Change password', 'Changing the password signs out all sessions for this account.')
        panel = self.panel()

        def change():
            current = simpledialog.askstring('Change password', 'Current password', show='•', parent=self)
            if current is None:
                return
            replacement = simpledialog.askstring('Change password', 'New password', show='•', parent=self)
            if replacement is not None:
                self.work(lambda: self.client.manage('POST', '/api/auth/password',
                                                     {'current': current, 'replacement': replacement}),
                          lambda _: self.login_screen())

        self.btn(panel, 'Change password', change).pack(anchor='w')

    def page_institutions(self):
        self.heading('Institutions and accounts', 'Select an institution to view or manage its accounts.')
        panel = self.panel()
        institutions = ttk.Treeview(panel, columns=('name', 'status'), show='headings', height=4)
        accounts = ttk.Treeview(panel, columns=('username', 'role', 'enabled'), show='headings', height=5)
        for tree, columns in ((institutions, ('name', 'status')), (accounts, ('username', 'role', 'enabled'))):
            for column in columns:
                tree.heading(column, text=column.title())
                tree.column(column, width=140)
        institutions.pack(fill='x')
        institution_actions = tk.Frame(panel, bg=WHITE)
        institution_actions.pack(fill='x', pady=8)
        accounts.pack(fill='x')
        account_actions = tk.Frame(panel, bg=WHITE)
        account_actions.pack(fill='x', pady=8)
        root = '/api/institutions'

        def tenant_route():
            selection = institutions.selection()
            return f'{root}/{selection[0]}' if selection else None

        def populate(tree, rows, columns):
            tree.delete(*tree.get_children())
            for row in rows:
                tree.insert('', 'end', iid=row['id'], values=[row[column] for column in columns])

        def refresh_accounts():
            route = tenant_route()
            if route:
                self.work(lambda: self.client.manage('GET', route + '/accounts'),
                          lambda rows: populate(accounts, rows, ('username', 'role', 'enabled')))

        def refresh():
            accounts.delete(*accounts.get_children())
            self.work(lambda: self.client.manage('GET', root),
                      lambda rows: populate(institutions, rows, ('name', 'status')))

        def register():
            name = simpledialog.askstring('Register institution', 'Institution name', parent=self)
            if name:
                self.work(lambda: self.client.manage('POST', root, {'name': name}), lambda _: refresh())

        def set_status(status):
            route = tenant_route()
            if route and messagebox.askyesno('Institution status', f'Set institution status to {status}?', parent=self):
                self.work(lambda: self.client.manage('PATCH', route, {'status': status}), lambda _: refresh())

        def add():
            route = tenant_route()
            if not route:
                return
            username = simpledialog.askstring('New account', 'Username', parent=self)
            if not username:
                return
            role = 'issuer'
            if self.role == 'superadmin' and messagebox.askyesno(
                    'Account role', 'Appoint this user as an institution administrator?', parent=self):
                role = 'institution_admin'
            password = simpledialog.askstring('New account', 'Initial password', show='•', parent=self)
            if password:
                self.work(lambda: self.client.manage('POST', route + '/accounts',
                                                     {'username': username, 'password': password, 'role': role}),
                          lambda _: refresh_accounts())

        def account_status(enabled):
            route = tenant_route()
            selected = accounts.selection()
            if route and selected:
                self.work(lambda: self.client.manage('PATCH', f'{route}/accounts/{selected[0]}',
                                                     {'enabled': enabled}), lambda _: refresh_accounts())

        self.btn(institution_actions, 'View accounts', refresh_accounts).pack(side='left')
        if self.role == 'superadmin':
            self.btn(institution_actions, 'Register', register, False).pack(side='left', padx=4)
            self.btn(institution_actions, 'Approve / reactivate', lambda: set_status('active'), False).pack(side='left')
            self.btn(institution_actions, 'Suspend institution', lambda: set_status('suspended'), False).pack(side='left', padx=4)
        self.btn(account_actions, 'Add account', add).pack(side='left')
        self.btn(account_actions, 'Enable account', lambda: account_status(True), False).pack(side='left', padx=4)
        self.btn(account_actions, 'Suspend account', lambda: account_status(False), False).pack(side='left')
        institutions.bind('<<TreeviewSelect>>', lambda _: accounts.delete(*accounts.get_children()))
        refresh()

    def show(self,page):
        if self.busy:return
        if page not in self.nav_buttons:return
        if page in ('dashboard','issue','batch','documents') and not self.client.token:return
        for name,button in self.nav_buttons.items():
            button.configure(bg='#28516a' if name==page else NAV,fg='#d2fff4' if name==page else WHITE)
        for w in self.content.winfo_children():w.destroy()
        self.status.set('Ready'); getattr(self,'page_'+page)()
    def heading(self,title,sub):
        self.label(self.content,title,25,bold=True).pack(fill='x'); self.label(self.content,sub,11,MUTED,wraplength=740,justify='left').pack(fill='x',pady=(4,20))
    def panel(self):
        p=tk.Frame(self.content,bg=WHITE,padx=22,pady=18,highlightbackground=LINE,highlightthickness=1); p.pack(fill='both',expand=True); return p
    def page_dashboard(self):
        self.heading('Overview','Live document registry statistics and recent issuance records.')
        metrics=tk.Frame(self.content,bg=BG); metrics.pack(fill='x',pady=(0,18)); vals=[]
        for title,color in (('Documents issued',INK),('Active documents',TEAL),('Revoked documents',RED)):
            c=tk.Frame(metrics,bg=WHITE,padx=18,pady=16,highlightbackground=LINE,highlightthickness=1); c.pack(side='left',fill='both',expand=True,padx=(0,8)); self.label(c,title,10,MUTED).pack(fill='x'); v=self.label(c,'—',26,color,bold=True); v.pack(fill='x'); vals.append(v)
        p=self.panel(); bar=tk.Frame(p,bg=WHITE);bar.pack(fill='x',pady=(0,10))
        self.label(bar,'Recent documents',15,bold=True).pack(side='left')
        self.btn(bar,'Refresh overview',lambda:self.work(self.client.documents,done),False).pack(side='right')
        tree=self.table(p)
        def done(data):
            for w,k in zip(vals,('total','active','revoked')): w.config(text=str(data[k]))
            self.fill(tree,data['records'][:10])
        self.work(self.client.documents,done)
    def table(self,parent):
        f=tk.Frame(parent,bg=WHITE); f.pack(fill='both',expand=True)
        t=ttk.Treeview(f,columns=('type','reference','date','status'),show='headings',selectmode='browse',height=8)
        for k,title,w in [('type','Document type',155),('reference','Reference',220),('date','Issued (UTC)',145),('status','Status',80)]: t.heading(k,text=title); t.column(k,width=w,minwidth=65)
        s=ttk.Scrollbar(f,orient='vertical',command=t.yview); t.configure(yscrollcommand=s.set); s.pack(side='right',fill='y'); t.pack(fill='both',expand=True);return t
    def fill(self,tree,rows):
        tree.delete(*tree.get_children())
        for r in rows: tree.insert('', 'end',iid=r['document_id'],values=(r['document_type'],r['document_id'],r['issued_at'][:16].replace('T',' '),r['status'].title()))
    def result(self,parent):
        r=tk.Label(parent,text='No result yet',bg='#edf3f7',fg=MUTED,font=('Segoe UI',11),anchor='w',justify='left',padx=14,pady=13,wraplength=650);r.pack(fill='x',pady=(14,0));return r
    def document_options(self,parent):
        options=tk.Frame(parent,bg=WHITE);options.pack(fill='x',pady=(10,0))
        dtype=tk.StringVar(value='Academic certificate')
        placement=tk.StringVar(value='append')
        for label,var,values in (
            ('Document type (generic)',dtype,('Academic certificate','Admission letter','Transcript','Employment letter','Other document')),
            ('QR placement',placement,PLACEMENTS),
        ):
            box=tk.Frame(options,bg=WHITE);box.pack(side='left',fill='x',expand=True,padx=(0,8))
            self.label(box,label,10,bold=True).pack(fill='x',pady=(0,4))
            ttk.Combobox(box,textvariable=var,values=values,state='readonly').pack(fill='x')
        self.label(parent,'Append adds a separate page. Corner placement uses the final page and rejects overlaps.',10,MUTED,wraplength=640,justify='left').pack(fill='x',pady=(6,0))
        return dtype,placement

    def page_issue(self):
        self.heading('Issue document','Register a PDF without uploading its contents. Choose a safe QR placement and save a new authenticated file.')
        p=self.panel(); src=tk.StringVar(); dest=tk.StringVar()
        self.file_field(p,'Original PDF',src)
        self.file_field(p,'Save authenticated PDF as',dest,'save',initial=lambda: Path(src.get()).stem+'-verified.pdf' if src.get() else 'verified.pdf')
        dtype,placement=self.document_options(p)
        def issue():
            if self.busy:return
            if not src.get() or not dest.get():messagebox.showwarning('Required','Select source and output files.',parent=self);return
            args=(src.get(),dest.get(),dtype.get(),placement.get())
            r.config(text='Issuing…',fg=MUTED)
            self.work(lambda:self.client.issue(*args),lambda data:r.config(text='ISSUED — signed registration confirmed\nReference: '+data['document_id']+'\nSaved to: '+args[1],fg=TEAL),lambda error:r.config(text='ISSUANCE NOT CONFIRMED — do not distribute an unconfirmed file. See error details.',fg=RED),description='Processing and registering PDF…')
        actions=tk.Frame(p,bg=WHITE);actions.pack(fill='x',pady=(12,0))
        self.btn(actions,'Issue authenticated PDF',issue).pack(side='left')
        self.btn(actions,'Preview PDF',lambda:self.preview_document(src.get()),False).pack(side='left',padx=6)
        r=self.result(p)

    def page_batch(self):
        self.heading('Batch issuance','Process up to 100 PDFs locally. Every document receives its own signed registration.')
        p=self.panel(); sources=[]; destination=tk.StringVar()
        selected=self.label(p,'No files selected',10,MUTED);selected.pack(fill='x')
        files=tk.Listbox(p,height=3,selectmode='browse',fg=INK,exportselection=False)
        files.pack(fill='x',pady=(4,0))
        def choose_files():
            if self.busy:return
            chosen=filedialog.askopenfilenames(parent=self,filetypes=[('PDF documents','*.pdf')])
            if not chosen:return
            if len(chosen)>100:
                messagebox.showwarning('Batch limit','Select at most 100 PDFs.',parent=self);return
            sources[:]=chosen;files.delete(0,'end')
            for path in chosen:files.insert('end',Path(path).name)
            selected.config(text=f'{len(chosen)} PDF(s) selected')
        def choose_directory():
            if self.busy:return
            chosen=filedialog.askdirectory(parent=self,title='Select output directory')
            if chosen:destination.set(chosen)
        controls=tk.Frame(p,bg=WHITE);controls.pack(fill='x',pady=4)
        self.btn(controls,'Select PDFs',choose_files,False).pack(side='left')
        self.btn(controls,'Output folder',choose_directory,False).pack(side='left',padx=5)
        self.entry(controls,destination).pack(side='left',fill='x',expand=True,ipady=5)
        dtype,placement=self.document_options(p)
        toolbar=tk.Frame(p,bg=WHITE);toolbar.pack(fill='x',pady=(8,4))
        summary=self.label(toolbar,'No batch processed',10,MUTED)
        rows=[]
        def run():
            if self.busy:return
            if not sources or not destination.get():
                messagebox.showwarning('Required','Select PDF files and an output folder.',parent=self);return
            args=(tuple(sources),destination.get(),dtype.get(),placement.get())
            tree.delete(*tree.get_children());rows.clear()
            detail.config(text='Processing…',fg=MUTED);summary.config(text='Working…',fg=MUTED)
            self.work(lambda:self.client.issue_batch(*args),done,
                      lambda _:summary.config(text='Batch failed — see details',fg=RED),
                      description=f'Processing {len(args[0])} PDFs…')
        self.btn(toolbar,'Issue batch',run).pack(side='left')
        summary.pack(side='left',padx=8)
        tree=ttk.Treeview(p,columns=('file','status','reference'),show='headings',height=4,selectmode='browse')
        for name,width in (('file',180),('status',150),('reference',220)):
            tree.heading(name,text=name.title());tree.column(name,width=width,minwidth=65)
        tree.tag_configure('issued',foreground=TEAL)
        tree.tag_configure('failed',foreground=RED)
        tree.tag_configure('registration_uncertain',foreground=RED)
        tree.pack(fill='both',expand=True)
        detail=self.label(p,'Select a result to see details.',10,MUTED,wraplength=650,justify='left')
        detail.pack(fill='x',pady=(4,0))
        def done(data):
            rows[:]=data
            for i,row in enumerate(rows):
                status=row['result']
                label={'issued':'Issued','failed':'Failed','registration_uncertain':'Unconfirmed — hold'}[status]
                tree.insert('','end',iid=str(i),values=(Path(row['source']).name,label,row.get('document_id','—')),tags=(status,))
            issued=sum(row['result']=='issued' for row in rows)
            uncertain=sum(row['result']=='registration_uncertain' for row in rows)
            summary.config(text=f'{issued} issued · {len(rows)-issued-uncertain} failed · {uncertain} unconfirmed',fg=TEAL if issued==len(rows) else RED)
            detail.config(text='Select a result for details. Do not distribute unconfirmed files.',fg=MUTED)
        def select(_):
            selection=tree.selection()
            if not selection:return
            row=rows[int(selection[0])]
            detail.config(text=row.get('error','Saved to: '+row['output']),fg=TEAL if row['result']=='issued' else RED)
        tree.bind('<<TreeviewSelect>>',select)

    def page_verify(self):
        self.heading('Verify digital PDF','Check the exact digital file against its signed registry record. No PDF contents are sent to the server.')
        p=self.panel(); src=tk.StringVar(); ref=tk.StringVar(); self.file_field(p,'Select PDF',src)
        self.label(p,'Reference override (optional, if the PDF reference is missing)',bold=True).pack(fill='x',pady=(14,5));self.entry(p,ref).pack(fill='x',ipady=8)
        def verify():
            if self.busy:return
            if not src.get():messagebox.showwarning('Required','Select a PDF.',parent=self);return
            args=(src.get(),ref.get().strip());r.config(text='Checking…',fg=MUTED)
            def done(data):
                kind=data['result']; rec=data.get('record',{})
                messages={'authentic':'AUTHENTIC — file hash and issuer signature match; record active.','revoked':'REVOKED — file matches, but the issuer has withdrawn its validity.','hash_mismatch':'HASH MISMATCH — file differs from the registered digital original.'}
                r.config(text=messages[kind]+'\nFile: '+Path(args[0]).name+('\nIssuer: '+rec['issuer']+'\nReference: '+rec['document_id'] if rec else ''),fg=TEAL if kind=='authentic' else RED)
            self.work(lambda:self.client.verify(*args),done,lambda _:r.config(text='NOT VERIFIED — verification could not be completed. See error details.',fg=RED),description='Checking local hash and issuer signature…')
        actions=tk.Frame(p,bg=WHITE);actions.pack(fill='x',pady=(14,0))
        self.btn(actions,'Verify file integrity',verify).pack(side='left')
        self.btn(actions,'Preview PDF',lambda:self.preview_document(src.get()),False).pack(side='left',padx=6)
        r=self.result(p)
        def reset(*_):
            if not self.busy:r.config(text='No result yet — verify the selected file.',fg=MUTED)
        src.trace_add('write',reset);ref.trace_add('write',reset)
    def page_lookup(self):
        self.heading('QR / reference lookup','Check a reference from a QR code. This does not verify the PDF contents.')
        p=self.panel(); ref=tk.StringVar();self.label(p,'32-character document reference',bold=True).pack(fill='x'); self.entry(p,ref).pack(fill='x',ipady=8,pady=8)
        def lookup():
            if self.busy:return
            v=ref.get().strip(); r.config(text='Checking registration…',fg=MUTED)
            def done(data):r.config(text=('REGISTERED' if data['status']=='active' else 'REVOKED')+' — file integrity NOT checked\nIssuer: '+data['issuer']+'\nType: '+data['document_type']+'\nIssued: '+data['issued_at'],fg=INK if data['status']=='active' else RED)
            self.work(lambda:self.client.lookup(v),done)
        def scan(image=None):
            from .scanner import scan_reference
            self.work(lambda: scan_reference(self.client.base, image=image),
                      lambda reference: (ref.set(reference), lookup()))

        def choose_image():
            path = filedialog.askopenfilename(parent=self, filetypes=[('Images', '*.png *.jpeg *.jpg *.bmp')])
            if path:
                scan(path)

        actions = tk.Frame(p, bg=WHITE)
        actions.pack(fill='x')
        self.btn(actions,'Check registration',lookup).pack(side='left')
        self.btn(actions,'Scan image',choose_image,False).pack(side='left',padx=8)
        self.btn(actions,'Scan camera',scan,False).pack(side='left')
        r=self.result(p)
    def page_documents(self):
        self.heading('Manage documents','Browse signed registry records and revoke documents that should no longer be accepted.')
        p=self.panel(); self.offset=0; tree=self.table(p); bar=tk.Frame(p,bg=WHITE);bar.pack(fill='x',pady=(12,0)); info=self.label(bar,'',10,MUTED);info.pack(side='left')
        def refresh(offset):
            def done(data):
                self.offset=offset;self.fill(tree,data['records']);info.config(text=f"{offset+1 if data['records'] else 0}–{offset+len(data['records'])} / {data['total']}");prev.config(state='normal' if offset else 'disabled');nxt.config(state='normal' if offset+100<data['total'] else 'disabled')
            self.work(lambda:self.client.documents(offset),done)
        def revoke():
            if self.busy:return
            sel=tree.selection()
            if not sel:messagebox.showwarning('Select document','Select a document first.',parent=self);return
            if messagebox.askyesno('Revoke document','Revoke this document? It will no longer pass verification.',parent=self):self.work(lambda:self.client.revoke(sel[0]),lambda _:refresh(self.offset))
        if self.role != 'issuer':
            self.btn(bar,'Revoke selected',revoke).pack(side='right')
        nxt=self.btn(bar,'Next',lambda:refresh(self.offset+100),False);nxt.pack(side='right',padx=5);prev=self.btn(bar,'Previous',lambda:refresh(max(0,self.offset-100)),False);prev.pack(side='right');refresh(0)

def main():
    App().mainloop()

if __name__=='__main__':main()
