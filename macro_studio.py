"""Macro Studio: dependency-free Windows macro designer. Python 3.10+."""
import ctypes
import json
import math
from pathlib import Path
import re
import sys
import time
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from updater import Updater, app_info, helper_main

# Windows INPUT has a pointer-sized extra-info field and a full-sized union.
class KeyboardInput(ctypes.Structure):
    _fields_ = [('vk', ctypes.c_uint16), ('scan', ctypes.c_uint16),
                ('flags', ctypes.c_uint32), ('time', ctypes.c_uint32),
                ('extra', ctypes.c_size_t)]

class MouseInput(ctypes.Structure):
    _fields_ = [('dx', ctypes.c_int32), ('dy', ctypes.c_int32),
                ('data', ctypes.c_uint32), ('flags', ctypes.c_uint32),
                ('time', ctypes.c_uint32), ('extra', ctypes.c_size_t)]

class InputUnion(ctypes.Union):
    _fields_ = [('keyboard', KeyboardInput), ('mouse', MouseInput)]

class Input(ctypes.Structure):
    _fields_ = [('type', ctypes.c_uint32), ('value', InputUnion)]

def send_key(user32, key, down):
    scan = user32.MapVirtualKeyW(KEYS[key], 0)
    flags = 0x0008 | (0 if down else 0x0002)
    if key in {'UP', 'DOWN', 'LEFT', 'RIGHT'}:
        flags |= 0x0001
    event = Input(type=1, value=InputUnion(keyboard=KeyboardInput(0, scan, flags, 0, 0)))
    return user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(Input)) == 1

KEYS = {chr(i): i for i in range(65, 91)}
KEYS.update({str(i): 48+i for i in range(10)})
KEYS.update(SPACE=32, ENTER=13, TAB=9, UP=38, DOWN=40, LEFT=37, RIGHT=39,
            SHIFT=16, CTRL=17, ALT=18, ESC=27, BACKSPACE=8)
RESERVED = {'F8', 'PAGEDOWN'}

def validate(data):
    if not isinstance(data, dict) or set(data) != {'repeat', 'steps'}:
        raise ValueError('Use an object containing only repeat and steps.')
    if type(data['repeat']) is not bool:
        raise ValueError('repeat must be true or false.')
    steps = data['steps']
    if not isinstance(steps, list) or not 1 <= len(steps) <= 200:
        raise ValueError('Provide 1–200 steps.')
    clean = []
    for index, s in enumerate(steps):
        if not isinstance(s, dict) or set(s) != {'key', 'ms'}:
            raise ValueError('Each step needs only key and ms.')
        key, ms = s['key'], s['ms']
        if not isinstance(key, str) or key.upper() not in set(KEYS) | {'WAIT', 'LCLICK', 'RCLICK'}:
            raise ValueError('Unsupported key. Use letters, digits, arrows, space, modifiers, WAIT, LCLICK or RCLICK.')
        if ms == 'hold':
            if key.upper() not in KEYS or index != len(steps) - 1 or data['repeat']:
                raise ValueError('An indefinite hold must be the last step, use a keyboard key, and have repeat=false.')
            clean.append({'key': key.upper(), 'ms': 'hold'})
            continue
        if type(ms) not in (int, float) or not math.isfinite(ms) or not 10 <= ms <= 60000:
            raise ValueError('Each duration must be between 10 and 60000 ms.')
        clean.append({'key': key.upper(), 'ms': int(ms)})
    return {'repeat': data['repeat'], 'steps': clean}

def parse(text):
    text = text.strip()
    if text.startswith('```'):
        text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text)
    if text.startswith('{'):
        return validate(json.loads(text))
    # Deliberately narrow grammar: reject unrecognized clauses instead of guessing.
    text = text.lower().strip().rstrip('.')
    hold = re.fullmatch(r'(?:macro\s+with\s+)?hold\s+(?:down\s+)?([a-z0-9]+)(?:\s+(?:until\s+(?:stopped|i\s+stop)|forever|continuously))?', text)
    if hold:
        return validate({'repeat': False, 'steps': [{'key': hold[1], 'ms': 'hold'}]})
    repeat = bool(re.search(r'\b(repeat|continue|forever|loop)\b', text))
    text = re.sub(r'\b(macro|with|hold|press|for|then|and|repeat|continue|forever|loop|continuously)\b', ' ', text)
    text = re.sub(r'[,;]+', ' ', text)
    pattern = r'(?:(\d+(?:\.\d+)?)\s*(ms|milliseconds|seconds|second|s)\s+([a-z0-9]+)|([a-z0-9]+)\s+(\d+(?:\.\d+)?)\s*(ms|milliseconds|seconds|second|s))'
    steps, end = [], 0
    for m in re.finditer(pattern, text):
        if text[end:m.start()].strip():
            raise ValueError('I could not understand part of that prompt. Use “W 100 ms then S 100 ms repeat”, or Copy for ChatGPT.')
        n, unit, key = (m[1], m[2], m[3]) if m[1] else (m[5], m[6], m[4])
        steps.append({'key': key.upper(), 'ms': float(n) * (1 if unit in ('ms', 'milliseconds') else 1000)})
        end = m.end()
    if text[end:].strip() or not steps:
        raise ValueError('Try: W 100 ms then S 100 ms repeat. For clicks: LCLICK 100 ms repeat.')
    return validate({'repeat': repeat, 'steps': steps})

class App:
    def __init__(self, root):
        self.root = root
        self.user32 = ctypes.windll.user32 if sys.platform == 'win32' else None
        self.plan = None
        self.running = False
        self.active = None
        self.job = None
        self.previous = {0x22: False, 0x77: False}
        root.title('Macro Studio')
        root.geometry('1060x780')
        root.minsize(940, 740)
        root.configure(bg='#0c1018')
        root.option_add('*Font', ('Segoe UI', 10))
        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('TFrame', background='#0c1018')
        style.configure('TButton', background='#232c3d', foreground='#e7ecf5',
                        borderwidth=0, padding=(16, 10), font=('Segoe UI', 10))
        style.map('TButton', background=[('active', '#303d54'), ('pressed', '#394b68')],
                  foreground=[('disabled', '#69768c')])
        style.configure('Accent.TButton', background='#8b7af9', foreground='#101222',
                        font=('Segoe UI', 11, 'bold'), padding=(20, 12))
        style.map('Accent.TButton', background=[('active', '#a99cff'), ('pressed', '#7565df')])
        style.configure('Stop.TButton', background='#42303b', foreground='#ffb8c5',
                        font=('Segoe UI', 10, 'bold'), padding=(18, 12))
        style.map('Stop.TButton', background=[('active', '#603b4a')])
        style.configure('Treeview', background='#141c29', fieldbackground='#141c29',
                        foreground='#dfe6f3', rowheight=44, borderwidth=0,
                        font=('Segoe UI', 11))
        style.configure('Treeview.Heading', background='#1b2535', foreground='#8f9eb7',
                        relief='flat', padding=(12, 12), font=('Segoe UI', 9, 'bold'))
        style.map('Treeview', background=[('selected', '#39375d')],
                  foreground=[('selected', '#ffffff')])
        style.map('Treeview.Heading', background=[('active', '#253249')])
        style.configure('Vertical.TScrollbar', background='#354057', troughcolor='#141c29',
                        borderwidth=0, arrowsize=12)

        def label(parent, text, size=10, color='#9ba9c0', bold=False, bg=None, **kw):
            return tk.Label(parent, text=text, bg=bg or parent.cget('bg'), fg=color,
                            font=('Segoe UI', size, 'bold' if bold else 'normal'), **kw)

        shell = tk.Frame(root, bg='#0c1018')
        shell.pack(fill='both', expand=True)
        sidebar = tk.Frame(shell, bg='#101622', width=190, padx=20, pady=28)
        sidebar.pack(side='left', fill='y')
        sidebar.pack_propagate(False)
        label(sidebar, 'M / S', 23, '#a99cff', True).pack(anchor='w')
        label(sidebar, 'MACRO STUDIO', 9, '#e7ecf5', True).pack(anchor='w', pady=(8, 34))
        nav = tk.Frame(sidebar, bg='#25243b', padx=12, pady=12)
        nav.pack(fill='x')
        label(nav, 'Macro builder', 10, '#c9c1ff', True).pack(anchor='w')
        label(sidebar, 'YOUR WORKFLOW', 8, '#62718b', True).pack(anchor='w', pady=(32, 12))
        for title, detail in [('01   Describe', 'Write what to do'),
                              ('02   Review', 'Check every step'),
                              ('03   Run', 'Switch to your game')]:
            label(sidebar, title, 10, '#d9e1ef', True).pack(anchor='w', pady=(10, 3))
            label(sidebar, detail, 9).pack(anchor='w')
        bottom = tk.Frame(sidebar, bg='#101622')
        bottom.pack(side='bottom', fill='x')
        label(bottom, 'KEYBOARD SHORTCUTS', 8, '#62718b', True).pack(anchor='w', pady=(0, 12))
        label(bottom, 'PgDn   Start / stop', 9, '#c3cee1').pack(anchor='w', pady=4)
        label(bottom, 'F8        Emergency stop', 9, '#ffb8c5').pack(anchor='w', pady=4)
        ttk.Button(bottom, text='Check for updates', command=lambda: self.updater.check()).pack(fill='x', pady=(16, 0))
        self.update_message = label(bottom, 'Checks on startup', 8, '#8292ad')
        self.update_message.pack(anchor='w', pady=(8, 0))
        label(bottom, f"Desktop  /  {app_info()['version']}", 8, '#62718b').pack(anchor='w', pady=(12, 0))

        main = tk.Frame(shell, bg='#0c1018', padx=28, pady=24)
        main.pack(side='left', fill='both', expand=True)
        header = tk.Frame(main, bg='#0c1018')
        header.pack(fill='x', pady=(0, 20))
        title = tk.Frame(header, bg='#0c1018')
        title.pack(side='left')
        label(title, 'Make the repetitive effortless.', 21, '#f1f4fa', True).pack(anchor='w')
        label(title, 'Describe a sequence. Make it yours.', 10).pack(anchor='w', pady=(5, 0))
        badge = tk.Frame(header, bg='#1d2930', padx=12, pady=7)
        badge.pack(side='right', anchor='n', pady=5)
        label(badge, 'LOCAL + FREE', 8, '#91cbb4', True).pack()

        def card():
            panel = tk.Frame(main, bg='#141c29', highlightbackground='#263145', highlightthickness=1,
                             padx=18, pady=16)
            return panel

        composer = card()
        composer.pack(fill='x', pady=(0, 14))
        composer_head = tk.Frame(composer, bg='#141c29')
        composer_head.pack(fill='x')
        label(composer_head, '01  /  DESCRIBE YOUR MACRO', 9, '#b3a7ff', True).pack(side='left')
        label(composer_head, 'Simple prompts or JSON', 9).pack(side='right')
        editor = tk.Frame(composer, bg='#0e1521', highlightbackground='#2c3850', highlightthickness=1)
        editor.pack(fill='x', pady=(12, 10))
        self.prompt = tk.Text(editor, height=4, bg='#0e1521', fg='#e7ecf5',
                              insertbackground='#b6aaff', selectbackground='#49406b',
                              relief='flat', borderwidth=0, padx=14, pady=12,
                              font=('Segoe UI', 12), wrap='word', undo=True)
        self.prompt.pack(fill='both', expand=True)
        self.prompt.insert('1.0', 'macro with 100 ms w and 100 ms s and continue')
        row = tk.Frame(composer, bg='#141c29')
        row.pack(fill='x')
        ttk.Button(row, text='Create macro  →', style='Accent.TButton', command=self.create).pack(side='left')
        ttk.Button(row, text='Copy for ChatGPT', command=self.copy_ai).pack(side='left', padx=8)
        ttk.Button(row, text='Open', command=self.load).pack(side='right')
        ttk.Button(row, text='Save', command=self.save).pack(side='right', padx=8)
        label(composer, 'Need more complex wording? Copy for ChatGPT, then paste its JSON reply above.',
              9).pack(anchor='w', pady=(10, 0))

        # Pack playback before the expanding preview so controls stay visible when resized.
        playback = card()
        playback.pack(side='bottom', fill='x', pady=(14, 0))
        control_row = tk.Frame(playback, bg='#141c29')
        control_row.pack(fill='x')
        status_area = tk.Frame(control_row, bg='#141c29')
        status_area.pack(side='left', fill='x', expand=True)
        self.status = label(status_area, '● STOPPED', 13, '#a99cff', True)
        self.status.pack(anchor='w')
        label(status_area, 'PgDn to toggle  ·  F8 to stop', 9).pack(anchor='w', pady=(5, 0))
        ttk.Button(control_row, text='Stop', style='Stop.TButton', command=self.stop).pack(side='right', padx=(8, 0))
        self.start_button = ttk.Button(control_row, text='Start in 3 seconds',
                                      style='Accent.TButton', command=self.toggle)
        self.start_button.pack(side='right')
        label(playback, 'Focus your target window during the countdown. Close game chat before running.',
              9, wraplength=680, justify='left').pack(anchor='w', pady=(12, 0))

        preview = card()
        preview.pack(fill='both', expand=True)
        label(preview, '02  /  REVIEW THE SEQUENCE', 9, '#b3a7ff', True).pack(anchor='w')
        self.summary = label(preview, 'Create a macro to see its steps here.', 10, '#d5dfef')
        self.summary.pack(anchor='w', pady=(9, 12))
        table = tk.Frame(preview, bg='#141c29')
        table.pack(fill='both', expand=True)
        self.tree = ttk.Treeview(table, columns=('step', 'key', 'time'), show='headings',
                                 height=3, selectmode='browse')
        for col, title, width in [('step', 'STEP', 65), ('key', 'KEY / ACTION', 220),
                                  ('time', 'DURATION / INTERVAL', 220)]:
            self.tree.heading(col, text=title, anchor='w')
            self.tree.column(col, width=width, minwidth=60, anchor='w', stretch=col != 'step')
        self.tree.tag_configure('even', background='#182231')
        scrollbar = ttk.Scrollbar(table, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right', fill='y')
        self.tree.pack(side='left', fill='both', expand=True)
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.after(20,self.poll)
        self.updater = Updater(self)

    def create(self):
        self.stop()
        try:
            self.plan = parse(self.prompt.get('1.0','end'))
            self.render()
        except (ValueError, json.JSONDecodeError) as e:
            self.plan = None
            self.tree.delete(*self.tree.get_children())
            self.summary.config(text='No macro armed. Fix the prompt and create again.')
            messagebox.showerror('Check your prompt',str(e))

    def render(self):
        self.tree.delete(*self.tree.get_children())
        for i,s in enumerate(self.plan['steps'],1):
            self.tree.insert('', 'end',values=(f'{i:02}',s['key'],('Until stopped' if s['ms'] == 'hold' else f"{s['ms']} ms")), tags=('even',) if i % 2 == 0 else ())
        if any(s['ms'] == 'hold' for s in self.plan['steps']):
            self.summary.config(text='Continuous hold • F8, Page Down, or Stop releases the key')
        else:
            self.summary.config(text=f"{len(self.plan['steps'])} steps • {'Repeats until stopped' if self.plan['repeat'] else 'Runs once'} • {sum(s['ms'] for s in self.plan['steps'])} ms / cycle")

    def copy_ai(self):
        request = self.prompt.get('1.0','end').strip()
        schema = 'Convert this macro request to JSON only: {"repeat":true,"steps":[{"key":"W","ms":100},{"key":"S","ms":100}]}. Keys are held sequentially for ms; WAIT only waits; LCLICK/RCLICK click once then wait ms. Allowed keys: letters A-Z, digits 0-9, SPACE, ENTER, TAB, UP, DOWN, LEFT, RIGHT, SHIFT, CTRL, ALT, ESC, BACKSPACE, WAIT, LCLICK, RCLICK. Duration 10–60000 ms, max 200 steps. For an indefinite keyboard hold, use ms: "hold" on the last step and repeat: false. No scripts, commands or simultaneous schedules. If ambiguous or unsupported, ask me to clarify instead of returning JSON. Request: '
        self.root.clipboard_clear()
        self.root.clipboard_append(schema+request)
        messagebox.showinfo('Copied', 'Paste into your ChatGPT chat. Copy its JSON reply back into this prompt box, then click Create macro. This uses your normal ChatGPT subscription manually; no API key is needed.')

    def emit(self,key,down):
        if key == 'WAIT': return
        if key in ('LCLICK','RCLICK'):
            flags = (2,4) if key=='LCLICK' else (8,16)
            self.user32.mouse_event(flags[0 if down else 1],0,0,0,0)
        else:
            send_key(self.user32, key, down)

    def release(self):
        if self.active:
            self.emit(self.active,False)
            self.active = None

    def stop(self):
        self.running = False
        if self.job is not None:
            self.root.after_cancel(self.job)
            self.job = None
        self.release()
        self.status.config(text='● STOPPED',foreground='#93c5fd')
        self.start_button.config(text='Start in 3 seconds')

    def toggle(self):
        if self.running:
            self.stop()
            return
        if not self.plan:
            messagebox.showinfo('Create first','Create and review a macro first.')
            return
        if not self.user32:
            messagebox.showerror('Windows required','Editing works here; playback requires Windows.')
            return
        self.running = True
        self.index = 0
        self.countdown(3)

    def countdown(self,n):
        self.job = None
        if not self.running: return
        self.start_button.config(text='Stop')
        self.status.config(text=f'● STARTING IN {n} — F8 cancels',foreground='#fbbf24')
        if n:
            self.job = self.root.after(1000,lambda:self.countdown(n-1))
        else:
            self.status.config(text='● RUNNING — F8 to stop',foreground='#34d399')
            self.step()

    def step(self):
        self.job = None
        self.release()
        if not self.running: return
        if self.index >= len(self.plan['steps']):
            if not self.plan['repeat']:
                self.stop()
                return
            self.index = 0
        s = self.plan['steps'][self.index]
        self.index += 1
        key = s['key']
        if key != 'WAIT':
            self.active = key
            self.emit(key,True)
            if key in ('LCLICK','RCLICK'): self.release()
        if s['ms'] == 'hold':
            self.status.config(text=f'● HOLDING {key} — F8 to release', foreground='#34d399')
            return
        self.job = self.root.after(s['ms'],self.step)

    def poll(self):
        if self.user32:
            for vk in self.previous:
                down = bool(self.user32.GetAsyncKeyState(vk) & 0x8000)
                if down and not self.previous[vk]:
                    if vk == 0x77: self.stop()
                    else: self.toggle()
                self.previous[vk] = down
        self.root.after(20,self.poll)

    def save(self):
        if not self.plan: return
        name = filedialog.asksaveasfilename(defaultextension='.json',filetypes=[('Macro','*.json')])
        if name:
            try:
                with open(name,'w',encoding='utf-8') as f: json.dump(self.plan,f,indent=2)
            except OSError as e: messagebox.showerror('Save failed',str(e))

    def load(self):
        self.stop()
        name = filedialog.askopenfilename(filetypes=[('Macro','*.json')])
        if name:
            try:
                with open(name,encoding='utf-8') as f: plan = validate(json.load(f))
                self.prompt.delete('1.0','end')
                self.prompt.insert('1.0',json.dumps(plan,indent=2))
                self.plan = plan
                self.render()
            except (OSError,ValueError) as e: messagebox.showerror('Open failed',str(e))

    def close(self):
        self.stop()
        self.updater.closed = True
        self.root.destroy()

if __name__ == '__main__':
    if '--self-test' in sys.argv:
        assert app_info()['repository'] == 'madmathus/MacroStudio'
        assert Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent), 'macro_studio.ico').is_file()
        assert ctypes.sizeof(Input) == (40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)
        sys.exit(0)
    if len(sys.argv) > 1 and sys.argv[1] == '--apply-update':
        sys.exit(helper_main(sys.argv[2:]))
    if sys.platform == 'win32':
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('Rhoy.MacroStudio.Desktop')
    root = tk.Tk()
    if sys.platform == 'win32':
        icon = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent)) / 'macro_studio.ico'
        if icon.is_file():
            root.iconbitmap(str(icon))
    App(root)
    root.mainloop()
