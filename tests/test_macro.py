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
