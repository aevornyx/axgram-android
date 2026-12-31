from test_elyx_port import make
import tempfile,unittest,sys
import plugin_manager as m
from base_plugin import AppEvent


class ElyxEventContract(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.root=tmp.name
        self.addCleanup(tmp.cleanup)
        self.addCleanup(m._unload_all)
        m.set_engine_enabled(self.root,True)
        m.set_unknown_sources(self.root,True)

    def start(self,k,p):
        src=make(k,'''from base_plugin import HookStrategy,HookResult
from extera_utils import lifecycle
class Probe(BasePlugin):
    def on_plugin_load(self):
        self.events=[]
        self.add_hook("Case",True,PRIORITY)
        self.add_on_send_message_hook(PRIORITY)
    def on_app_event(self,event):
        self.events.append((event,lifecycle.capture_scope() is self._lifecycle))
    def pre_request_hook(self,name,account,request):
        return HookResult(HookStrategy.MODIFY,request=request+self.id)
    def post_request_hook(self,name,account,response,error):
        return HookResult(HookStrategy.MODIFY_FINAL,response=response+self.id)
    def on_update_hook(self,name,account,update):
        return HookResult(HookStrategy.MODIFY,update=update+1)
    def on_updates_hook(self,name,account,updates):
        return HookResult(HookStrategy.MODIFY_FINAL,updates=updates+2)
    def on_send_message_hook(self,account,params):
        return HookResult(HookStrategy.CANCEL)
'''.replace('PRIORITY',str(p)))
        m.install(self.root,src)
        m.enable(self.root,k)
        return m._active[k]

    def test_priority_cancel_and_disable(self):
        self.start("low",1)
        self.start("high",3)
        call=lambda event,value:m.dispatch_hook(event,"TestCase","",0,value,None)
        self.assertEqual(call("pre",""),[False,"highlow"])
        self.assertEqual(call("post",""),[False,"high"])
        self.assertEqual(call("update",0),[False,2])
        self.assertEqual(call("updates",0),[False,2])
        self.assertEqual(call("send",""),[True,None])
        m.disable("high",self.root)
        self.assertEqual(call("pre",""),[False,"low"])
        m.disable("low",self.root)
        self.assertIsNone(call("send",""))

    def test_restart_and_safe_mode(self):
        old=self.start("activity",1)
        for event in ("PAUSE","RESUME","STOP"):
            m.dispatch_app_event(self.root,event)
        self.assertEqual(old.events,[(AppEvent(x),True) for x in ("PAUSE","RESUME","STOP")])
        self.assertFalse(m.sdk_controller("activity","active"))
        m.dispatch_app_event(self.root,"START")
        self.assertIsNot(old,m._active["activity"])
        self.assertEqual(m._active["activity"].events,[(AppEvent.START,True)])
        m.set_safe_mode(self.root,True)
        self.assertFalse(m.sdk_controller("activity","active"))
        self.assertFalse(any(k.startswith("ElyxPlugins.activity.") for k in sys.modules))
