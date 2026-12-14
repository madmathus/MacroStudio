import unittest
from macro_studio import App, parse

class Root:
    def __init__(self): self.calls={}; self.n=0
    def after(self,ms,fn):
        self.n+=1; self.calls[self.n]=(ms,fn); return self.n
    def after_cancel(self,job): self.calls.pop(job)
class Label:
    def config(self,**kw): pass

class MacroTests(unittest.TestCase):
    def test_prompt(self):
        self.assertEqual(parse('macro with 100 ms w and 100 ms s and continue'),
            {'repeat':True,'steps':[{'key':'W','ms':100},{'key':'S','ms':100}]})
    def test_stop_releases_active_key(self):
        app=App.__new__(App)
        app.root=Root(); app.status=Label(); app.start_button=Label()
        app.plan=parse('W 100 ms then S 100 ms repeat')
        app.index=0; app.active=None; app.running=True; app.job=None
        sent=[]; app.emit=lambda key,down:sent.append((key,down))
        app.step()
        self.assertEqual(sent,[('W',True)])
        _,fn=app.root.calls.pop(app.job); fn()
        self.assertEqual(sent,[('W',True),('W',False),('S',True)])
        app.stop()
        self.assertEqual(sent[-1],('S',False))
        self.assertFalse(app.running)
        self.assertFalse(app.root.calls)

class WindowsUITests(unittest.TestCase):
    @unittest.skipUnless(__import__('sys').platform == 'win32', 'Windows GUI check runs in CI')
    def test_create_and_review_macro(self):
        import tkinter as tk
        from unittest.mock import patch
        root=tk.Tk()
        try:
            with patch('macro_studio.Updater'):
                app=App(root)
            app.create()
            root.update()
            self.assertEqual(len(app.tree.get_children()),2)
            for size in ['1060x780','940x740']:
                root.geometry(size); root.update()
                for widget in [app.prompt,app.tree,app.start_button,app.status]:
                    self.assertTrue(widget.winfo_ismapped())
                    self.assertLessEqual(widget.winfo_rooty()+widget.winfo_height(),root.winfo_rooty()+root.winfo_height())
            app.close()
        finally:
            try: root.destroy()
            except tk.TclError: pass

class HoldTests(unittest.TestCase):
    def test_hold_prompts(self):
        for text in ['hold w', 'hold down W', 'hold w until stopped', 'hold down space forever']:
            plan=parse(text)
            self.assertEqual(plan['steps'][0]['ms'],'hold')
            self.assertFalse(plan['repeat'])
    def test_hold_is_one_event_until_stopped(self):
        app=App.__new__(App)
        app.root=Root(); app.status=Label(); app.start_button=Label()
        app.plan=parse('hold w until stopped')
        app.index=0; app.active=None; app.running=True; app.job=None
        sent=[]; app.emit=lambda key,down:sent.append((key,down))
        app.step()
        self.assertEqual(sent,[('W',True)])
        self.assertEqual(app.root.calls,{})
        self.assertIsNone(app.job)
        self.assertTrue(app.running)
        app.stop(); app.stop()
        self.assertEqual(sent,[('W',True),('W',False)])
    def test_invalid_hold_sequences(self):
        from macro_studio import validate
        for plan in [
            {'repeat':True,'steps':[{'key':'W','ms':'hold'}]},
            {'repeat':False,'steps':[{'key':'W','ms':'hold'},{'key':'S','ms':100}]},
            {'repeat':False,'steps':[{'key':'LCLICK','ms':'hold'}]}]:
            with self.assertRaises(ValueError): validate(plan)
    def test_hold_json_round_trip(self):
        import json
        plan=parse('hold w until stopped')
        self.assertEqual(parse(json.dumps(plan)),plan)

class GeneralKeysTests(unittest.TestCase):
    def test_punctuation_holds(self):
        for key in ['/', ',', '+', '.', ';', "'", '"', '[', ']', '\\', '=', '-', '`', '~', '!', '?']:
            self.assertEqual(parse('hold '+key)['steps'][0], {'key':key,'ms':'hold'})
    def test_hold_wait_press_sequence(self):
        plan=parse('hold / for 2 seconds, wait 1 second, press , then hold + for 250 ms and repeat')
        self.assertTrue(plan['repeat'])
        self.assertEqual([s['key'] for s in plan['steps']],['/','WAIT',',','+'])
        self.assertEqual([s['ms'] for s in plan['steps']],[2000,1000,30,250])
    def test_named_keys_and_intervals(self):
        from macro_studio import normalize_key
        for key in ['F1','F12','F24','NUMPAD0','INSERT','DELETE','HOME','END','PAGEUP','LSHIFT','RCTRL','MEDIASTOP']:
            self.assertEqual(parse(f'hold {key} for 1 ms')['steps'][0]['key'],key)
        self.assertEqual(parse('hold / for 0.25 seconds')['steps'][0]['ms'],250)
        self.assertEqual(parse('wait 2 minutes')['steps'][0]['ms'],120000)
        self.assertEqual(normalize_key('left shift'),'LSHIFT')
    def test_hold_release_across_wait(self):
        app=App.__new__(App)
        app.root=Root(); app.status=Label(); app.start_button=Label()
        app.plan=parse('hold / then wait 1 second then release /')
        app.index=0; app.active=None; app.running=True; app.job=None; app.latched=set()
        sent=[]; app.emit=lambda key,down:sent.append((key,down))
        app.step()
        self.assertEqual(sent,[('/',True)])
        _,fn=app.root.calls.pop(app.job); fn()
        self.assertEqual(sent,[('/',True)])
        self.assertEqual(app.root.calls[app.job][0],1000)
        _,fn=app.root.calls.pop(app.job); fn()
        self.assertEqual(sent,[('/',True),('/',False)])
        app.stop()
        self.assertEqual(sent,[('/',True),('/',False)])
    def test_stop_releases_latched_keys(self):
        app=App.__new__(App)
        app.root=Root(); app.status=Label(); app.start_button=Label()
        app.plan=parse('hold / then wait 1 second')
        app.index=0; app.active=None; app.running=True; app.job=None; app.latched=set()
        sent=[]; app.emit=lambda key,down:sent.append((key,down))
        app.step(); app.stop()
        self.assertEqual(sent,[('/',True),('/',False)])
    def test_timed_hold_released_before_wait(self):
        app=App.__new__(App)
        app.root=Root(); app.status=Label(); app.start_button=Label()
        app.plan=parse('hold + for 100 ms then wait 1 second')
        app.index=0; app.active=None; app.running=True; app.job=None
        sent=[]; app.emit=lambda key,down:sent.append((key,down))
        app.step(); _,fn=app.root.calls.pop(app.job); fn()
        self.assertEqual(sent,[('+',True),('+',False)])
        self.assertEqual(app.root.calls[app.job][0],1000)
    def test_symbol_shift_and_keyup(self):
        import ctypes
        from macro_studio import send_key,Input
        class Win:
            def __init__(self): self.sent=[]
            def VkKeyScanW(self,ch): return {ord('+'):0x100|187,ord(','):188,ord('/'):191}[ch]
            def MapVirtualKeyW(self,vk,mode): return {16:42,187:13,188:51,191:53}[vk]
            def SendInput(self,n,p,size):
                k=ctypes.cast(p,ctypes.POINTER(Input)).contents.value.keyboard
                self.sent.append((k.scan,k.flags)); return 1
        win=Win(); send_key(win,'+',True); send_key(win,'+',False)
        self.assertEqual(win.sent,[(42,8),(13,8),(13,10),(42,10)])
    def test_reserved_hotkeys(self):
        for key in ['F8','Page Down','PGDN','CTRL+F8']:
            with self.assertRaises(ValueError): parse('hold '+key)

class RateTests(unittest.TestCase):
    def test_taps_every_interval(self):
        for prompt in ['press / every 100 ms', 'press , 10 times a second']:
            plan=parse(prompt)
            self.assertTrue(plan['repeat'])
            self.assertEqual(sum(s['ms'] for s in plan['steps']),100)
            self.assertEqual(plan['steps'][1]['key'],'WAIT')
    def test_all_symbols_and_chords(self):
        from macro_studio import SYMBOLS,normalize_key
        for key in SYMBOLS: self.assertEqual(parse('hold '+key)['steps'][0]['key'],key)
        self.assertEqual(normalize_key('CTRL+PLUS'),'CTRL++')
    def test_bad_intervals(self):
        for p in ['wait 0 ms','hold / for -1 second','press / every 0.1 ms','press / 0 times a second']:
            with self.assertRaises(ValueError): parse(p)

class RepeatDefaultTests(unittest.TestCase):
    def test_sequence_restarts_without_repeat_keyword(self):
        app = App.__new__(App)
        app.root = Root()
        app.status = Label()
        app.start_button = Label()
        app.plan = parse('press A then wait 1 second')
        app.index = 0
        app.active = None
        app.running = True
        app.job = None
        sent = []
        app.emit = lambda key, down: sent.append((key, down))

        app.step()
        for _ in range(3):
            _, callback = app.root.calls.pop(app.job)
            callback()
        self.assertTrue(app.running)
        self.assertEqual(sent, [('A', True), ('A', False), ('A', True), ('A', False)])
        app.stop()
        self.assertFalse(app.root.calls)

    def test_explicit_one_cycle(self):
        for ending in ('run once', 'stop', 'one cycle'):
            self.assertFalse(parse(f'press A then wait 1 second then {ending}')['repeat'])
        self.assertFalse(parse('{"repeat": false, "steps": [{"key": "A", "ms": 30}]}')['repeat'])


class LocalAIConversionTests(unittest.TestCase):
    def test_plain_english_wait(self):
        self.assertEqual(parse('press A then do nothing for a second')['steps'][-1],
                         {'key': 'WAIT', 'ms': 1000})

    def test_local_response_becomes_validated_steps(self):
        import json
        from unittest.mock import MagicMock, patch
        from macro_ai import interpret
        from macro_studio import validate

        result = {'repeat': True, 'question': '', 'steps': [
            {'key': 'space', 'ms': 30, 'action': 'press'},
            {'key': 'WAIT', 'ms': 500, 'action': 'hold'},
        ]}
        connection = MagicMock()
        connection.getresponse.return_value.status = 200
        connection.getresponse.return_value.read.return_value = json.dumps(
            {'message': {'content': json.dumps(result)}}).encode()
        with patch('macro_ai.http.client.HTTPConnection', return_value=connection) as connect:
            plan = validate(interpret('tap space, chill for half a second and keep going'))
        connect.assert_called_once_with('127.0.0.1', 11434, timeout=55)
        self.assertEqual(plan['steps'][0]['key'], 'SPACE')
        self.assertTrue(plan['repeat'])
        self.assertEqual(plan['steps'][1]['ms'], 500)
        connection.close.assert_called_once()


class IndependentIntervalTests(unittest.TestCase):
    def test_screenshot_prompt_preserves_both_intervals(self):
        plan = parse('click every 100 ms\nclick r every 150 ms')
        self.assertTrue(plan['repeat'])
        elapsed = 0
        down_times = {'LCLICK': [], 'R': []}
        for step in plan['steps']:
            if step['action'] == 'down':
                down_times[step['key']].append(elapsed)
            elapsed += step['ms']
        self.assertEqual(elapsed, 300)
        self.assertEqual(down_times, {'LCLICK': [0, 100, 200], 'R': [0, 150]})

    def test_ai_deadline_clears_pending_request(self):
        import queue
        from unittest.mock import Mock, patch
        app = App.__new__(App)
        app.plan = None
        app.ai_pending = queue.Queue()
        app.prompt = Mock()
        app.prompt.get.return_value = 'unrecognized input'
        app.summary = Mock()
        with patch('macro_studio.messagebox.showerror') as show:
            app.finish_ai('unrecognized input', app.ai_pending, 0)
            self.assertIsNone(app.ai_pending)
            show.assert_called_once()
