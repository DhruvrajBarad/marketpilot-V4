import ast
import hashlib
import secrets
import threading
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from mp_private_access import (
    AUTH_KEY, HASH_SETTING, PREFIX, SESSION_SECONDS, LoginLimiter, make_verifier,
    parse_verifier, verify_password, issue_session, session_is_valid, clear_private_session,
    require_owner_access,
)


class StopScript(Exception):
    pass


class RerunScript(Exception):
    pass


class FakeForm:
    def __enter__(self):
        return self
    def __exit__(self,*args):
        return False


class FakeStreamlit:
    def __init__(self,password="",submit=False):
        self.session_state={}
        self.query_params={}
        self.password=password
        self.submit=submit
        self.messages=[]
        self.forms=0
    def title(self,text):
        self.messages.append(text)
    def warning(self,text):
        self.messages.append(text)
    def error(self,text):
        self.messages.append(text)
    def form(self,*a,**kw):
        self.forms+=1
        return FakeForm()
    def text_input(self,*a,**kw):
        assert kw["type"]=="password"
        return self.password
    def form_submit_button(self,*a,**kw):
        return self.submit
    def stop(self):
        raise StopScript()
    def rerun(self):
        raise RerunScript()


class PrivateAccessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Ephemeral test passwords; no production secret or default credential.
        cls.password=secrets.token_urlsafe(24)
        cls.hash=make_verifier(cls.password)
        cls.rotated=make_verifier(cls.password)

    def test_private_password_uses_random_salt(self):
        self.assertNotEqual(self.hash,self.rotated)
        self.assertTrue(verify_password(self.password,self.hash))
        self.assertTrue(verify_password(self.password,self.rotated))
        self.assertNotIn(self.password,self.hash)

    def test_wrong_password_and_malformed_setting_fail_closed(self):
        self.assertFalse(verify_password(self.password+"x",self.hash))
        for bad in ("",None,"plaintext",self.hash+"x",self.hash.replace(PREFIX,"scrypt$999999$1$1$")):
            self.assertIsNone(parse_verifier(bad))
            self.assertFalse(verify_password(self.password,bad))
            self.assertFalse(session_is_valid({AUTH_KEY:{"issued":0}},bad,now=1))

    def test_reject_short_and_oversized_password(self):
        for p in ("1234567890123456789","a"*257,"é"*129,"\ud800"*20):
            with self.assertRaises(ValueError):
                make_verifier(p)
            self.assertFalse(verify_password(p,self.hash))

    def test_absolute_session_expiration(self):
        state={}
        issue_session(state,self.hash,now=100)
        self.assertTrue(session_is_valid(state,self.hash,now=100))
        self.assertTrue(session_is_valid(state,self.hash,now=100+SESSION_SECONDS-1))
        self.assertFalse(session_is_valid(state,self.hash,now=100+SESSION_SECONDS))
        self.assertFalse(session_is_valid(state,self.hash,now=99))

    def test_password_rotation_revokes_existing_session(self):
        state={}
        issue_session(state,self.hash,now=100)
        self.assertFalse(session_is_valid(state,self.rotated,now=101))
        self.assertFalse(session_is_valid(state,"",now=101))
        self.assertNotIn(self.hash,str(state))
        self.assertNotIn(self.password,str(state))

    def test_legacy_flag_and_untrusted_state_do_not_unlock(self):
        self.assertFalse(session_is_valid({"mp_private_app_authorized":True},self.hash))
        for state in ({AUTH_KEY:True},{AUTH_KEY:{"issued":float("nan"),"fingerprint":0}},
                      {AUTH_KEY:{"issued":1,"fingerprint":"fake"}}):
            self.assertFalse(session_is_valid(state,self.hash,now=2))

    def test_shared_rate_limit_and_window(self):
        t=[0.]
        lim=LoginLimiter(limit=5,window=60,clock=lambda:t[0])
        with patch("mp_private_access.verify_password",return_value=False) as check:
            for _ in range(5):
                self.assertEqual(lim.attempt(self.password,self.hash),"DENIED")
            self.assertEqual(lim.attempt(self.password,self.hash),"RETRY")
            self.assertEqual(check.call_count,5)
            t[0]=59
            self.assertEqual(lim.attempt(self.password,self.hash),"RETRY")
            t[0]=60
            self.assertEqual(lim.attempt(self.password,self.hash),"DENIED")
            self.assertEqual(check.call_count,6)

    def test_concurrent_kdf_is_bounded(self):
        lim=LoginLimiter()
        entered=Event();release=Event()
        def slow(*_):
            entered.set();release.wait(3);return True
        result=[]
        with patch("mp_private_access.verify_password",side_effect=slow) as check:
            worker=threading.Thread(target=lambda:result.append(lim.attempt(self.password,self.hash)))
            worker.start()
            try:
                self.assertTrue(entered.wait(2))
                self.assertEqual(lim.attempt(self.password,self.hash),"RETRY")
                self.assertEqual(check.call_count,1)
            finally:
                release.set()
                worker.join(3)
        self.assertEqual(result,["OK"])

    def test_unauth_configured_app_stops_without_attempt(self):
        st=FakeStreamlit()
        with self.assertRaises(StopScript):
            require_owner_access(st,self.hash,lambda:self.fail("Limiter should not be created before submitting"))
        self.assertEqual(st.forms,1)
        self.assertNotIn(AUTH_KEY,st.session_state)

    def test_missing_hash_blocks_all_even_with_legacy_session(self):
        st=FakeStreamlit(password=self.password,submit=True)
        st.session_state={"mp_private_app_authorized":True,"kite_access_token":"private-test","mp_saved_export":b"private-test"}
        st.query_params={"request_token":"private-test"}
        with self.assertRaises(StopScript):
            require_owner_access(st,"",lambda:self.fail("No attempts without hash"))
        self.assertFalse(st.session_state)
        self.assertFalse(st.query_params)
        self.assertEqual(st.forms,0)
        self.assertNotIn("private-test"," ".join(st.messages))

    def test_valid_owner_login_then_access_and_lock(self):
        st=FakeStreamlit(self.password,True)
        lim=LoginLimiter()
        with self.assertRaises(RerunScript):
            require_owner_access(st,self.hash,lambda:lim)
        self.assertTrue(session_is_valid(st.session_state,self.hash))
        require_owner_access(st,self.hash,lambda:self.fail("Already unlocked"))
        st.session_state["mp_research_backup"]=b"private-test"
        st.session_state["kite_access_token"]="private-test"
        st.query_params["request_token"]="private-test"
        clear_private_session(st)
        self.assertFalse(st.session_state)
        self.assertFalse(st.query_params)
        self.assertFalse(session_is_valid(st.session_state,self.hash))

    def test_incorrect_owner_login_returns_only_generic_denial(self):
        st=FakeStreamlit("wrong-"+self.password,True)
        with self.assertRaises(StopScript):
            require_owner_access(st,self.hash,LoginLimiter)
        self.assertIn("Access denied.",st.messages)
        self.assertNotIn(st.password," ".join(st.messages))
        self.assertNotIn(self.hash," ".join(st.messages))
        self.assertNotIn(AUTH_KEY,st.session_state)

    def test_expired_session_clears_private_state_and_stops(self):
        st=FakeStreamlit()
        issue_session(st.session_state,self.hash,now=1)
        st.session_state["mp_v46_export"]=b"private-test"
        with self.assertRaises(StopScript):
            require_owner_access(st,self.hash,LoginLimiter)
        self.assertNotIn("mp_v46_export",st.session_state)
        self.assertNotIn(AUTH_KEY,st.session_state)

    def test_gate_before_every_protected_app_entrypoint(self):
        src=Path("app.py").read_text(encoding="utf-8")
        gate=src.index("require_owner_access(st, get_secret(HASH_SETTING)")
        for entry in ("from kite_live","def get_report_service","service=get_report_service","load_kite_session(api_key)",
                      "Prepare private research backup","render_master_report(service","exchange_request_token(api_key"):
            self.assertLess(gate,src.index(entry),entry)
        tree=ast.parse(src)
        for name in ("live_report_fragment","news_revision_watch"):
            f=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==name)
            test=ast.unparse(f.body[0])
            self.assertIn("session_is_valid(st.session_state",test)
            self.assertIn("st.rerun()",test)
        self.assertNotIn("if app_password and",src)

if __name__=="__main__":
    unittest.main()
