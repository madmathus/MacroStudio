"""Macro Studio: dependency-free Windows macro designer. Python 3.10+."""
import ctypes
import json
import math
from pathlib import Path
import re
import queue
import threading
import sys
import time
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from macro_ai import interpret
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

KEYS = {chr(i): i for i in range(65, 91)}
KEYS.update({str(i): 48+i for i in range(10)})
KEYS.update({f'F{i}': 0x6f+i for i in range(1,25)})
KEYS.update({f'NUMPAD{i}': 0x60+i for i in range(10)})
KEYS.update(SPACE=32, ENTER=13, TAB=9, UP=38, DOWN=40, LEFT=37, RIGHT=39,
 SHIFT=16, CTRL=17, ALT=18, ESC=27, BACKSPACE=8, CAPSLOCK=20, PAUSE=19,
 PAGEUP=33, PAGEDOWN=34, END=35, HOME=36, INSERT=45, DELETE=46,
 PRINTSCREEN=44, NUMLOCK=144, SCROLLLOCK=145, LWIN=91, RWIN=92, MENU=93,
 LSHIFT=160, RSHIFT=161, LCTRL=162, RCTRL=163, LALT=164, RALT=165,
 MULTIPLY=106, ADD=107, SUBTRACT=109, DECIMAL=110, DIVIDE=111,
 VOLUMEMUTE=173, VOLUMEDOWN=174, VOLUMEUP=175, MEDIANEXT=176,
 MEDIAPREVIOUS=177, MEDIASTOP=178, MEDIAPLAYPAUSE=179)
SYMBOLS = set('`~!@#$%^&*()-_=+[{]}\\|;:\'",<.>/?')
ALIASES = {'ESCAPE':'ESC', 'CONTROL':'CTRL', 'RETURN':'ENTER', 'SPACEBAR':'SPACE',
 'PGUP':'PAGEUP', 'PGDN':'PAGEDOWN', 'DEL':'DELETE', 'INS':'INSERT',
 'LEFTSHIFT':'LSHIFT', 'RIGHTSHIFT':'RSHIFT', 'LEFTCTRL':'LCTRL', 'RIGHTCTRL':'RCTRL',
 'LEFTCONTROL':'LCTRL', 'RIGHTCONTROL':'RCTRL', 'LEFTALT':'LALT', 'RIGHTALT':'RALT',
 'WINDOWS':'LWIN', 'WIN':'LWIN', 'COMMA':',', 'PERIOD':'.', 'SLASH':'/',
 'BACKSLASH':'\\', 'PLUS':'+', 'MINUS':'-', 'EQUALS':'=', 'SEMICOLON':';',
 'APOSTROPHE':"'", 'QUOTE':'"', 'BACKTICK':'`', 'LBRACKET':'[', 'RBRACKET':']',
 'LEFTARROW':'LEFT','RIGHTARROW':'RIGHT','UPARROW':'UP','DOWNARROW':'DOWN'}
RESERVED = {'F8', 'PAGEDOWN'}


def normalize_key(value):
    if not isinstance(value, str): raise ValueError('A key must be text.')
    value = value.strip()
    if len(value)>1 and value[0] == value[-1] and value[0] in '\'"': value=value[1:-1]
    value = ALIASES.get(value.upper().replace(' ',''), value.upper())
    if value in RESERVED: raise ValueError('F8 and Page Down are reserved for stopping the macro.')
    if value in KEYS or value in SYMBOLS or value in {'WAIT','LCLICK','RCLICK'}: return value
    if '+' in value and value != '+':
        parts=value[:-2].split('+')+['+'] if value.endswith('++') else value.split('+')
        if all(parts):
            parts=[normalize_key(p) for p in parts]
            if all(p in KEYS or p in SYMBOLS for p in parts): return '+'.join(parts)
    raise ValueError(f'Unknown key: {value}. Use a standard key name or a punctuation symbol.')


def key_codes(user32, key):
    if key in KEYS: return [KEYS[key]]
    if key in SYMBOLS:
        value=user32.VkKeyScanW(ord(key))
        if value == -1 or value & 0xffff == 0xffff: raise ValueError(f'{key} is unavailable on this keyboard layout.')
        modifiers=[vk for bit,vk in [(1,16),(2,17),(4,18)] if (value >> 8) & bit]
        return modifiers+[value & 255]
    codes=[]
    parts=key[:-2].split('+')+['+'] if key.endswith('++') else key.split('+')
    for part in parts:
        for vk in key_codes(user32,part):
            if vk not in codes: codes.append(vk)
    return codes


def send_key(user32, key, down):
    codes=key_codes(user32,key)
    for vk in codes if down else reversed(codes):
        scan=0 if vk == 19 else user32.MapVirtualKeyW(vk,4)  # Includes E0/E1 extended-key prefix.
        flags=0 if down else 2
        if scan:
            flags |= 8
            if scan >> 8 == 0xe0: flags |= 1
            event=Input(type=1,value=InputUnion(keyboard=KeyboardInput(0,scan & 255,flags,0,0)))
        else:
            event=Input(type=1,value=InputUnion(keyboard=KeyboardInput(vk,0,flags,0,0)))
        if user32.SendInput(1,ctypes.byref(event),ctypes.sizeof(Input)) != 1:
            return False
    return True


def validate(data):
    if not isinstance(data,dict) or set(data) != {'repeat','steps'} or type(data['repeat']) is not bool:
        raise ValueError('Provide repeat (true/false) and steps.')
    steps=data['steps']
    if not isinstance(steps,list) or not 1<=len(steps)<=1000: raise ValueError('Provide 1–1000 steps.')
    clean=[]
    for index,s in enumerate(steps):
        if not isinstance(s,dict) or not {'key','ms'} <= set(s) or set(s)-{'key','ms','action'}:
            raise ValueError('Each step needs key, ms, and optionally action (hold, press, down, up).')
        key=normalize_key(s['key']); ms=s['ms']; action=s.get('action','hold')
        if not isinstance(action, str) or action not in {'hold','press','down','up'}: raise ValueError('Unknown action.')
        if ms == 'hold':
            if key in {'WAIT','LCLICK','RCLICK'} or index!=len(steps)-1 or data['repeat'] or action != 'hold':
                raise ValueError('Until-stopped holds must be the last keyboard step with repeat=false.')
        elif type(ms) is not int or ms != 0 or action not in {'down', 'up'}:
            if type(ms) not in (int, float) or not 1 <= ms <= 86400000:
                raise ValueError('Durations must be 1 ms to 24 hours. Sub-millisecond precision is unavailable.')
            ms = round(ms)
        row={'key':key,'ms':ms}
        if 'action' in s: row['action']=action
        clean.append(row)
    return {'repeat':data['repeat'],'steps':clean}


def parse_interval_lines(text):
    """Build a shared timeline for independent repeating taps and clicks."""
    lines = text.splitlines()
    if len(lines) < 2:
        return None
    pattern = re.compile(
        r'(?:(click)(?:\s+(.+?))?|(?:press|tap)\s+(.+?))\s+every\s+'
        r'(\d+(?:\.\d+)?)\s*(ms|milliseconds?|s|seconds?)', re.I)
    matches = [pattern.fullmatch(line.strip()) for line in lines if line.strip()]
    if not matches or not all(matches):
        return None
    rates = {}
    for match in matches:
        key = normalize_key(match[2] or match[3] or 'LCLICK')
        if key == 'WAIT' or key in rates or ('+' in key and key != '+'):
            raise ValueError('Use one interval per key or mouse button, without key combinations.')
        value = float(match[4]) * (1000 if match[5].lower().startswith('s') else 1)
        if not 2 <= value <= 86400000:
            raise ValueError('Independent intervals must be 2 ms to 24 hours.')
        rates[key] = round(value)
    cycle = math.lcm(*rates.values())
    if cycle > 86400000 or sum(2 * (cycle // rate) for rate in rates.values()) > 1000:
        raise ValueError('Those intervals make too long a shared cycle. Try rounder intervals.')
    events = []
    for key, rate in rates.items():
        pulse = min(30, rate - 1)
        if key in {'LCLICK', 'RCLICK'}:
            pulse = 0  # Mouse clicks stay instantaneous.
        for start in range(0, cycle, rate):
            events.extend(((start, key, 'down'), (start + pulse, key, 'up')))
    events.sort(key=lambda event: event[0])
    steps = [
        {'key': key, 'action': action,
         'ms': (events[index + 1][0] if index + 1 < len(events) else cycle) - start}
        for index, (start, key, action) in enumerate(events)
    ]
    return validate({'repeat': True, 'steps': steps})


def parse(text):
    text=text.strip()
    if text.startswith('```'): text=re.sub(r'^```(?:json)?\s*|\s*```$','',text)
    if text.startswith('{'):
        try: return validate(json.loads(text))
        except json.JSONDecodeError:
            if '\n' in text: raise
    text=re.sub(r'^(?:make\s+(?:a\s+)?)?macro\s*(?:with\s+)?','',text,flags=re.I)
    intervals = parse_interval_lines(text)
    if intervals is not None:
        return intervals
    text = re.sub(r'^click\s+(?=every\b)', 'press LCLICK ', text, flags=re.I)
    text = re.sub(r'^click\s+', 'press ', text, flags=re.I)
    steps=[]; repeat=True
    duration=re.compile(r'(?:for\s+)?(\d+(?:\.\d+)?)\s*(milliseconds?|msecs?|ms|seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h)\b',re.I)
    keypattern=re.compile(r'''(?:"[^"]+"|'[^']+'|(?:left|right)\s+(?:shift|ctrl|control|alt|arrow)|page\s+(?:up|down)|[A-Za-z0-9]+(?:\+[A-Za-z0-9]+)*|[^\s])''',re.I)
    def take_duration(t):
        match=duration.match(t)
        if not match: return None,t
        unit=match[2].lower()
        factor=1 if unit in {'ms','msec','msecs','millisecond','milliseconds'} else 3600000 if unit.startswith(('h','hr')) else 60000 if unit.startswith('m') else 1000
        return float(match[1])*factor,t[match.end():].lstrip()
    while text.strip():
        text=re.sub(r'^(?:(?:then|and)\b\s*|[,;]\s*)+','',text.strip(),flags=re.I)
        if not text: break
        if re.fullmatch(r'(?:repeat|continue|loop)(?:\s+forever)?[.!]?',text,re.I): repeat=True; break
        if re.fullmatch(r'(?:once|run once|one cycle(?: only)?)[.!]?', text, re.I):
            repeat = False
            break
        text = re.sub(r'^(?:do nothing|stay idle|idle|rest)\b', 'wait', text, flags=re.I)
        text = re.sub(r'^(wait|pause)\s+(for\s+)?an?\s+(?=milliseconds?\b|seconds?\b|minutes?\b|hours?\b)',
                      r'\1 \g<2>1 ', text, flags=re.I)
        action_match=re.match(r'(hold(?:\s+down)?|press|tap|release|wait|pause|stop)\b\s*',text,re.I)
        action=action_match[1].lower() if action_match else 'hold'
        text=text[action_match.end():] if action_match else text
        if action in {'wait','pause','stop'}:
            ms,text=take_duration(text)
            if ms is None:
                if action == 'stop' and text in {'', '.', '!'}:
                    repeat = False
                    break
                raise ValueError('Specify a wait duration, for example wait 1 second.')
            steps.append({'key':'WAIT','ms':ms}); continue
        # Preserve the original "100 ms w" syntax as well as "hold w for 100 ms".
        before,rest=take_duration(text)
        if before is not None: text=rest
        match=keypattern.match(text)
        if not match: raise ValueError('Specify a key after hold, press, or release.')
        key=normalize_key(match[0]); text=text[match.end():].lstrip()
        rate=re.match(r'every\s+', text, re.I)
        times=re.match(r'(\d+(?:\.\d+)?)\s+times\s+(?:a|per)\s+second\b\s*',text,re.I)
        if action in {'press','tap'} and (rate or times):
            if rate:
                interval,text=take_duration(text[rate.end():])
                if interval is None: raise ValueError('Give an interval after every, such as every 100 ms.')
            else:
                hz=float(times[1])
                if hz <= 0: raise ValueError('The press frequency must be positive.')
                interval=1000/hz; text=text[times.end():]
            if not 1<=interval<=86400000: raise ValueError('Press intervals must be 1 ms to 24 hours.')
            if text.strip(' ,;.').lower() not in {'','repeat','continue','loop','repeat forever'}:
                raise ValueError('An every/rate prompt must be a standalone repeating press.')
            interval=round(interval); pulse=min(30,interval)
            steps.append({'key':key,'ms':pulse,'action':'press'})
            if interval>pulse: steps.append({'key':'WAIT','ms':interval-pulse})
            repeat=True; text=''; break
        ms,rest=take_duration(text)
        if ms is not None: text=rest
        elif before is not None: ms=before
        mode='press' if action in {'press','tap'} else 'hold'
        if action=='release': ms=ms or 1; mode='up'
        elif ms is None and action in {'press','tap'}: ms=30; mode='press'
        elif ms is None:
            suffix=re.match(r'(?:until\s+(?:stopped|i\s+stop)|forever|continuously)\b\s*',text,re.I)
            if suffix: text=text[suffix.end():]
            if not text.strip(' .,;'):
                ms = 'hold'
                repeat = False
                text = ''
            else: ms=1; mode='down'
        row={'key':key,'ms':ms}
        if mode!='hold': row['action']=mode
        steps.append(row)
    return validate({'repeat':repeat,'steps':steps})

class App:
    def __init__(self, root):
        self.root = root
        self.user32 = ctypes.windll.user32 if sys.platform == 'win32' else None
        self.plan = None
        self.ai_pending = None
        self.running = False
        self.active = None
        self.latched = set()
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
        style.configure('Preview.TCheckbutton', background='#141c29', foreground='#d5dfef')
        style.map('Preview.TCheckbutton', background=[('active', '#1b2535')],
                  foreground=[('disabled', '#8292ad')])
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
        label(composer, 'Create uses local AI for unfamiliar wording when Ollama is set up.',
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
        preview_options = tk.Frame(preview, bg='#141c29')
        preview_options.pack(fill='x', pady=(9, 12))
        self.repeat_var = tk.BooleanVar(master=root, value=True)
        self.repeat_control = ttk.Checkbutton(
            preview_options, text='Repeat until stopped', variable=self.repeat_var,
            command=self.change_repeat, style='Preview.TCheckbutton')
        self.repeat_control.state(['disabled'])
        self.repeat_control.pack(side='right')
        self.summary = label(preview_options, 'Create a macro to see its steps here.', 10, '#d5dfef')
        self.summary.pack(side='left')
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
        prompt = self.prompt.get('1.0', 'end').strip()
        try:
            self.plan = parse(prompt)
        except ValueError as error:
            self.plan = None
            self.repeat_control.state(['disabled'])
            self.tree.delete(*self.tree.get_children())
            if not prompt or prompt.startswith(('{', '```')):
                self.summary.config(text='No macro armed. Fix the prompt and create again.')
                messagebox.showerror('Check your prompt', str(error))
                return
            if self.ai_pending is not None:
                self.summary.config(text='Local AI is busy. Try Create again when it finishes.')
                return
            self.summary.config(text='Interpreting with local AI…')
            results = queue.Queue()
            self.ai_pending = results

            def worker():
                try:
                    results.put((validate(interpret(prompt)), None))
                except Exception as exc:
                    message = str(exc) if isinstance(exc, ValueError) else 'Local AI returned an unexpected error. Try again.'
                    results.put((None, message))

            threading.Thread(target=worker, daemon=True).start()
            deadline = time.monotonic() + 60
            self.root.after(100, lambda: self.finish_ai(prompt, results, deadline))
        else:
            self.render()

    def finish_ai(self, prompt, results, deadline):
        try:
            plan, error = results.get_nowait()
        except queue.Empty:
            if time.monotonic() < deadline:
                self.root.after(100, lambda: self.finish_ai(prompt, results, deadline))
                return
            plan, error = None, "Local AI took longer than 60 seconds. Check Ollama and try again."
        self.ai_pending = None
        if self.plan is not None:
            return
        if self.prompt.get('1.0', 'end').strip() != prompt:
            self.summary.config(text='Prompt changed. Click Create macro to preview it.')
            return
        if error:
            self.summary.config(text='No macro armed. Check local AI or revise the prompt.')
            messagebox.showerror('Local AI could not create a macro', error)
            return
        self.plan = plan
        self.render()

    def change_repeat(self):
        if self.plan:
            self.stop()
            self.plan['repeat'] = self.repeat_var.get()
            self.render()

    def render(self):
        self.tree.delete(*self.tree.get_children())
        for i,s in enumerate(self.plan['steps'],1):
            self.tree.insert('', 'end',values=(f'{i:02}',(s.get('action', 'hold').upper() + ' ' + s['key']),('Until stopped' if s['ms'] == 'hold' else f"{s['ms']} ms")), tags=('even',) if i % 2 == 0 else ())
        continuous_hold = self.plan['steps'][-1]['ms'] == 'hold'
        self.repeat_var.set(self.plan['repeat'] or continuous_hold)
        self.repeat_control.state(['disabled'] if continuous_hold else ['!disabled'])
        if continuous_hold:
            self.summary.config(text='Continuous hold • F8 releases the key')
        else:
            self.summary.config(text=f"{len(self.plan['steps'])} steps • {'Repeats until stopped' if self.plan['repeat'] else 'Runs once'} • {sum(s['ms'] for s in self.plan['steps'])} ms / cycle")

    def copy_ai(self):
        request = self.prompt.get('1.0','end').strip()
        schema = 'Convert this macro request to JSON only: {"repeat":true,"steps":[{"key":"W","ms":100},{"key":"S","ms":100}]}. Set repeat to true by default. Set it to false for an explicitly requested one-time run or an indefinite hold. Keys are held sequentially for ms; WAIT only waits; LCLICK/RCLICK click once then wait ms. Allowed keys: letters A-Z, digits 0-9, SPACE, ENTER, TAB, UP, DOWN, LEFT, RIGHT, SHIFT, CTRL, ALT, ESC, BACKSPACE, WAIT, LCLICK, RCLICK. Duration 1–86400000 ms, max 1000 steps. All standard keyboard keys, punctuation symbols and chords such as CTRL+C are supported; F8 and PAGEDOWN are reserved. Optional action field: hold (timed hold), press (timed press), down (keep held across subsequent steps), up (release a previously held key). WAIT steps pause without releasing explicit down keys. For down/up steps use ms:1. For an indefinite keyboard hold, use ms: "hold" on the last step and repeat: false. No scripts, commands or simultaneous schedules. If ambiguous or unsupported, ask me to clarify instead of returning JSON. Request: '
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
        for key in list(getattr(self, 'latched', set())):
            self.emit(key, False)
            self.latched.discard(key)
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
        mode = s.get('action', 'hold')
        if mode in {'down', 'up'} and key != 'WAIT':
            if not hasattr(self, 'latched'): self.latched = set()
            if mode == 'down' and key not in self.latched:
                self.emit(key, True)
                self.latched.add(key)
            elif mode == 'up' and key in self.latched:
                self.emit(key, False)
                self.latched.discard(key)
            self.job = self.root.after(s['ms'], self.step)
            return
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
