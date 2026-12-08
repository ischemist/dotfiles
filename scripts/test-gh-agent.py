import argparse
import concurrent.futures
import contextlib
import http.server
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import socket
import tempfile
import subprocess
import threading
import time
import unittest
import unittest.mock
import sys
sys.dont_write_bytecode = True
from unittest import mock

# The chezmoi sources are named executable_*; the wrapper finds gh-agent beside itself, so test installed-style copies.
import shutil
SOURCE = Path(__file__).resolve().parent.parent / 'dot_local' / 'bin'
ROOT = Path(tempfile.mkdtemp(prefix='gh-agent-test.'))
for name in ('gh-agent', 'gh'):
    shutil.copy2(SOURCE / ('executable_' + name), ROOT / name)
loader = importlib.machinery.SourceFileLoader('agent', str(ROOT/'gh-agent'))
spec = importlib.util.spec_from_loader(loader.name, loader)
mod = importlib.util.module_from_spec(spec); loader.exec_module(mod)
TEST_REPO = 'ischemist/test-repo'

class Server(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def reply(self, code, obj):
        b=json.dumps(obj).encode(); self.send_response(code); self.end_headers(); self.wfile.write(b)
    def valid(self): return self.headers.get('Authorization') == 'Bearer '+self.server.access
    def body(self): return json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
    def do_POST(self):
        d = self.body()
        if self.server.down: return self.reply(503, {})
        if self.path != '/login/oauth/access_token':
            self.server.calls.append(('POST', self.path, d)); return self.reply(201 if self.valid() else 401, {})
        with self.server.guard:
            if d.get('refresh_token') != self.server.refresh: result = {'error':'bad_refresh_token'}
            else:
                self.server.count += 1
                self.server.refresh = 'ghr_fake_' + str(self.server.count); self.server.access = 'ghu_fake_' + str(self.server.count)
                result = {'refresh_token':self.server.refresh, 'access_token':self.server.access, 'expires_in':28800}
        self.reply(200, result)
    def do_PUT(self):
        d = self.body(); n = self.path.split('/')[-2]
        self.server.calls.append(('PUT', self.path, d))
        if not self.valid(): return self.reply(401, {})
        pr = self.server.prs[n]
        if getattr(self.server,'lose',False): return self.reply(502, {})
        if d['sha'] != pr['head']['sha']: return self.reply(409, {})
        pr['state'] = 'closed'; self.reply(200, {'merged': True, 'sha': 'm'+n})
    def do_GET(self):
        if self.server.down: return self.reply(503, {})
        if not self.valid(): return self.reply(401, {})
        last = self.path.split('/')[-1]
        if '/pulls/' in self.path: return self.reply(200, self.server.prs[last]) if last in self.server.prs else self.reply(404, {})
        if '/jobs/' in self.path: return self.reply(200, {'run_id': 8 if last=='71' else 7, 'status':'completed', 'conclusion': 'success' if last=='72' else 'failure'})
        if '/runs/' in self.path: return self.reply(200, self.server.runs[last])
        self.reply(200, {})

def pull(sha, ref, repo=TEST_REPO, base='master'):
    return {'title':'a title','state':'open','head':{'sha':sha,'ref':ref,'repo':{'full_name':repo}},'base':{'ref':base}}

def run(sha, event='pull_request', path='ci.yml', branch='one', conclusion='failure', age=0, status='completed'):
    return {'head_sha':sha,'event':event,'path':'.github/workflows/'+path,'head_branch':branch,'conclusion':conclusion,'status':status,'created_at':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime(time.time()-age))}

class WindowChoice(unittest.TestCase):
    def test_named_agent_gets_window_even_in_a_terminal(self):
        with unittest.mock.patch.object(mod.sys.stdin, 'isatty', return_value=True):
            self.assertTrue(mod.wants_window(argparse.Namespace(model='Gemini 4 Neon')))
            self.assertFalse(mod.wants_window(argparse.Namespace(model='')))
        with unittest.mock.patch.object(mod.sys.stdin, 'isatty', return_value=False):
            self.assertTrue(mod.wants_window(argparse.Namespace(model='')))

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.root.chmod(0o700)
        self.server=http.server.ThreadingHTTPServer(('127.0.0.1',0), Server)
        self.server.guard=threading.Lock(); self.server.count=0; self.server.refresh='ghr_fake_0'; self.server.access='ghu_fake_0'; self.server.down=False; self.server.calls=[]
        self.server.prs={'1':pull('abc','one'),'2':pull('def','two'),'3':pull('fff','three'),'4':pull('aaa','three','evil/fork'),'5':pull('bbb','five',base='other')}; self.server.runs={'7':run('abc'),'8':run('def')}
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        age=self.root/'age'
        age.write_text('#!/usr/bin/env python3\nimport sys,base64,json,os\nb=sys.stdin.buffer.read()\nassert not any("ghr_fake" in x or "ghu_fake" in x for x in sys.argv)\nassert not any("ghr_fake" in x or "ghu_fake" in x for x in os.environ.values())\nsys.stdout.buffer.write(base64.b64decode(b[5:]) if "-d" in sys.argv else b"FAKE:"+base64.b64encode(b))\n'); age.chmod(0o700)
        self.plugin=self.root/'age-plugin-yubikey'; self.attach(1,2)
        self.dialog=self.root/'dialog'; self.answer('Allow')
        self.config=self.root/'config.json'
        self.c={'test_only':True,'everyday_client_id':'fake-everyday','owners':['ischemist'],'test_server':'http://127.0.0.1:'+str(self.server.server_port),'state_dir':str(self.root/'state'),'merge_client_id':'fake','keys':[{'name':'5C Nano','serial':1,'identity':'nano-id'},{'name':'5C NFC','serial':2,'identity':'nfc-id'}],'recipients':['fake-recipient'],'age':str(age),'test_retry':0.2,'test_dialog':str(self.dialog)}
        self.config.write_text(json.dumps(self.c)); self.config.chmod(0o600)
        self.env={k:v for k,v in os.environ.items() if not any(x in k.upper() for x in ('TOKEN','SECRET','AUTH','PASSWORD'))}; self.env['GH_AGENT_CONFIG']=str(self.config); self.env['GH_REPO']=TEST_REPO; mod.REPO=TEST_REPO
        # As an agent host would: the grant daemon must not inherit these markers.
        self.env.update(T3CODE_THREAD_ID='test', CLAUDECODE='1')
        self.patch=mock.patch.dict(os.environ,self.env,clear=True); self.patch.start()
        self.a=mod.Agent()
        self.a.persist('everyday',{'access_token':'ghu_fake_0','refresh_token':'ghr_fake_0','expires_at':time.time()+20000})
        self.a.persist('merge',{'refresh_token':'ghr_fake_0'})
    def tearDown(self):
        self.patch.stop(); self.server.shutdown(); self.server.server_close(); self.tmp.cleanup()
    def answer(self,button,code=0):
        self.dialog.write_text('#!/usr/bin/env python3\nimport sys\nf=open('+repr(str(self.root/'shown'))+',"w")\nf.write(sys.stdin.readline()); f.flush()\nprint('+repr(button)+',flush=True)\nfor l in sys.stdin: f.write(l); f.flush()\n'); self.dialog.chmod(0o700)
    def test_agent_request_needs_allow_first(self):
        self.server.prs['1']['title']='evil" & (do shell script "x")'
        before=self.server.count
        for button,code in (('Deny',1),('',1),('something',0)):
            self.answer(button,code); r=self.run_cli('unlock','--pr','1')
            self.assertNotEqual(r.returncode,0); self.assertIn('did not allow',r.stderr); self.assertNotIn('Touch the',r.stderr)
        self.assertEqual(self.server.count,before)  # a refusal opens nothing
        self.answer('Allow'); r=self.run_cli('unlock','--pr','1'); self.run_cli('lock'); self.assertEqual(r.returncode,0,r.stderr)
        time.sleep(.3); shown=(self.root/'shown').read_text().splitlines()
        self.assertEqual(json.loads(shown[0])['items'],[{'kind':'merge','head':'#1','text':'evil" & (do shell script "x")','stat':None}]); self.assertEqual(shown[1:],['touch','ok'])
        self.assertNotIn('gh',''.join(shown[1:])); self.assertNotIn('ghu_',shown[0])
    def test_agent_text_is_one_short_printable_line(self):
        self.assertEqual(mod.plain('a\n\tb\u202e c\x1b[2J'),'a b c[2J'); self.assertEqual(len(mod.plain('x'*999)),90)
    def attach(self,*serials):
        self.plugin.write_text('#!/bin/sh\n'+''.join('echo "#       Serial: %d, Slot: 3"\n'%n for n in serials)); self.plugin.chmod(0o700)
    def test_picks_a_plugged_in_key_nano_first(self):
        self.attach(2,1); self.assertEqual(self.a.key()['name'],'5C Nano')
        self.attach(2); self.assertEqual(self.a.key()['name'],'5C NFC')
        self.attach()
        with self.assertRaisesRegex(mod.Failure,'plug in 5C Nano or 5C NFC'): self.a.key()
        self.attach(2); r=self.run_cli('unlock','--pr','1'); self.run_cli('lock')
        self.assertEqual(r.returncode,0,r.stderr); self.assertIn('Touch the 5C NFC',r.stderr)
    def run_cli(self,*args,env=None):
        # stdin is never a terminal here, as for an agent; WindowChoice covers the terminal cases.
        return subprocess.run([str(ROOT/'gh-agent'),*args],env=env or self.env,capture_output=True,text=True,stdin=subprocess.DEVNULL)
    def test_twenty_concurrent_refreshes(self):
        self.a.persist('everyday',{'access_token':'ghu_fake_0','refresh_token':'ghr_fake_0','expires_at':time.time()+300})
        with concurrent.futures.ThreadPoolExecutor(max_workers=20) as pool:
            rs=list(pool.map(lambda _: self.run_cli('token'),range(20)))
        self.assertEqual(self.server.count,1)
        for r in rs: self.assertEqual((r.returncode,r.stdout.strip(),r.stderr),(0,self.server.access,''))
    def test_crash_windows(self):
        # Each checkpoint is an independent rotation from the same initial pair.
        for point in ('before_request','response','encrypt','write','fsync','rename','dirsync','persisted'):
            with self.subTest(point=point):
                self.server.refresh='ghr_fake_0'; self.server.access='ghu_fake_0'; self.server.count=0
                self.a.persist('merge',{'refresh_token':'ghr_fake_0'})
                code='import runpy; m=runpy.run_path('+repr(str(ROOT/'gh-agent'))+'); a=m["Agent"](); a.refresh("merge","ghr_fake_0")'
                r=subprocess.run(['python3','-I','-c',code],env=dict(self.env,GH_AGENT_CRASH=point),capture_output=True)
                self.assertEqual(r.returncode,91)
                # Even a crash writing the marker occurs before the server rotates.
                saved=self.a.age(self.a.read('merge.age'),'nano-id').decode()
                if point=='before_request': self.assertEqual(self.server.count,0)
                if point=='persisted': self.assertEqual(saved,self.server.refresh)
                if saved != self.server.refresh:
                    with self.assertRaisesRegex(mod.Refused,'gh-agent login merge'): self.a.refresh('merge',saved)
                for f in self.a.state.iterdir():
                    if f.name!='everyday.json':
                        self.assertNotIn(b'ghr_fake',f.read_bytes())
                        self.assertNotIn(b'ghu_fake',f.read_bytes())
                self.assertNotIn(b'ghr_fake',r.stdout+r.stderr)
    def test_lock_rotation_invalidates_old_access(self):
        old=self.server.access
        pair=self.a.refresh('merge',self.server.refresh)
        self.a.refresh('merge',pair['refresh_token'])
        self.assertNotEqual(old,self.server.access)
        self.assertNotEqual(pair['access_token'],self.server.access)
        self.assertEqual(self.a.age(self.a.read('merge.age'),'nano-id').decode(),self.server.refresh)
        with self.assertRaisesRegex(mod.Failure,'HTTP 401'): self.a.request('/probe',token=old)
        with self.assertRaisesRegex(mod.Failure,'HTTP 401'): self.a.request('/probe',token=pair['access_token'])
        self.assertEqual(self.a.request('/probe',token=self.server.access),{})
    def test_authorization(self):
        g={'prs':['1'],'branches':['three'],'workflows':['ok.yml@master','dry.yml@topic'],'reruns':['release-pr.yml','release.yml','old.yml#30'],'done':[],'opened':time.time()}; far=time.time()+30; tok=self.server.access
        go=lambda o,d=far: self.a.authorize(o,g,d,tok)
        m=lambda n,h: {'command':'merge','pr':n,'expect_head':h}
        self.assertEqual(go(m(1,'abc'))[2],'PUT'); self.assertEqual(go(m(3,'fff'))[2],'PUT')
        self.assertIn('rerun-failed-jobs',go({'command':'rerun','pr':1,'run':7})[0])
        self.assertEqual(go({'command':'dispatch','workflow':'ok.yml','ref':'master','field':['a=b=c']})[1],{'ref':'master','inputs':{'a':'b=c'}})
        self.assertEqual(go({'command':'dispatch','workflow':'dry.yml','ref':'topic','field':[]})[1]['ref'],'topic')
        # Release and deploy runs never come with a PR grant, also not on its merge commit: they need --allow-rerun.
        self.server.prs['1'].update(merge_commit_sha='mc1',merged=True); self.server.runs['9']=run('mc1','push','release-pr.yml','master')
        with self.assertRaisesRegex(mod.Failure,'--allow-rerun'): go({'command':'rerun','pr':1,'run':9})
        self.server.runs['10']=run('abc','push')
        with self.assertRaises(mod.Failure): go({'command':'rerun','pr':1,'run':10})
        W='workflow_run'; R='release-pr.yml'
        self.server.runs.update({'20':run('later',W,R,'master'),'21':run('x',W,'other.yml','master'),'22':run('x',W,R,'topic'),'23':run('x','pull_request',R,'master'),'24':run('x','pull_request_target',R,'master'),
          '25':run('x',W,R,'master','success'),'26':run('x',W,R,'master',age=90000),'27':run('x',W,R,'master',None,status='in_progress'),'28':run('x','push','release.yml','craton-v0.40.0'),
          '29':run('x','push',R,'craton-v0.40.0'),'30':run('x','push','old.yml','master',age=9e6),'31':run('x','push','old.yml','master'),'32':run('abc',conclusion='success')})
        for n in (20,28,30): self.assertEqual(go({'command':'rerun','run':n})[0].split('/')[-1],'rerun-failed-jobs')
        self.assertTrue(go({'command':'cancel','run':27})[0].endswith('/27/cancel'))
        for n in (21,22,23,24,25,26,27,29,31):
            with self.subTest(run=n), self.assertRaises(mod.Failure): go({'command':'rerun','run':n})
        for o in ({'command':'cancel','run':20},{'command':'rerun','pr':1,'run':32},{'command':'rerun','pr':1,'run':7,'job':72}):
            with self.subTest(o=o), self.assertRaises(mod.Failure): go(o)
        self.assertTrue(go({'command':'rerun','pr':1,'run':7,'job':70})[0].endswith('/jobs/70/rerun'))
        with self.assertRaisesRegex(mod.Failure,'does not belong'): go({'command':'rerun','pr':1,'run':7,'job':71})
        bad=[{'command':'dispatch','workflow':'dry.yml','ref':'master','field':[]},m(2,'def'),m(1,'zzz'),m(4,'aaa'),m(5,'bbb'),{'command':'rerun','pr':1,'run':8},{'command':'rerun','pr':2,'run':8},{'command':'nope','pr':1},
             {'command':'dispatch','workflow':'bad.yml','ref':'master','field':[]},{'command':'dispatch','workflow':'ok.yml','ref':'agent-branch','field':[]}]
        for o in bad:
            with self.subTest(o=o), self.assertRaises(mod.Failure): go(o)
        with self.assertRaisesRegex(mod.Failure,'expired'): go(m(1,'abc'),time.time()-1)
    def test_daemon_is_a_fresh_process_without_tokens_in_view(self):
        r = self.run_cli('unlock', '--pr', '1'); self.assertEqual(r.returncode, 0, r.stderr)
        try:
            ps = [l for l in subprocess.run(['ps', '-Eaxww', '-o', 'pid,ppid,command'], capture_output=True, text=True).stdout.splitlines() if '_serve' in l and str(ROOT) in l]
            self.assertEqual(len(ps), 1, ps)
            self.assertNotIn('ghu_fake', ps[0]); self.assertNotIn('ghr_fake', ps[0])
            # Agent hosts kill processes that carry a finished session's markers; the grant must outlive its requester.
            self.assertNotIn(' T3CODE_THREAD_ID=', ps[0]); self.assertNotIn(' CLAUDECODE=', ps[0])
            self.assertNotEqual(self.run_cli('unlock', '--pr', '1').returncode, 0)
            pid = int(ps[0].split()[0]); os.kill(pid, 9); time.sleep(.3)
            self.assertIn('stopped without ending', self.run_cli('status').stdout)
            self.assertEqual(self.run_cli('unlock', '--pr', '1').returncode, 0)
        finally:
            self.run_cli('lock')
    @unittest.skipUnless(sys.platform == 'darwin', 'macOS only')
    def test_mac_stays_awake_only_while_the_grant_is_open(self):
        def awake(pid):
            return [l for l in subprocess.run(['ps', '-axww', '-o', 'command'], capture_output=True, text=True).stdout.splitlines() if 'caffeinate -i -w ' + pid + ' -t ' in l]
        self.assertEqual(self.run_cli('unlock', '--pr', '1').returncode, 0)
        try:
            pid = [l for l in subprocess.run(['ps', '-axww', '-o', 'pid,command'], capture_output=True, text=True).stdout.splitlines() if '_serve' in l and str(ROOT) in l][0].split()[0]
            held = awake(pid); self.assertEqual(len(held), 1, held)
            self.assertTrue(3500 < int(held[0].split()[-1]) <= 3600, held)
        finally:
            self.run_cli('lock')
        for _ in range(50):
            if not awake(pid): break
            time.sleep(.1)
        self.assertEqual(awake(pid), [])
    def test_merge_after_a_fix_pushed_later(self):
        r=self.run_cli('unlock','--pr','1'); self.assertEqual(r.returncode,0,r.stderr)
        try:
            self.server.prs['1']['head']['sha']='fixed'
            self.assertNotEqual(self.run_cli('merge','--pr','1','--expect-head','abc').returncode,0)
            self.assertFalse([c for c in self.server.calls if c[0]=='PUT'])
            used=self.server.access  # the grant's token, read before the merge that ends the grant
            ok=self.run_cli('merge','--pr','1','--expect-head','fixed'); self.assertEqual(ok.returncode,0,ok.stderr); self.assertTrue(json.loads(ok.stdout)['merged'])
            # The only granted PR is merged, so the grant ends by itself, the token dies and the renewed login is saved.
            saved=lambda: self.a.age(self.a.read('merge.age'),'nano-id').decode()
            for _ in range(60):
                if not Path(self.a.sock).exists() and self.server.access!=used and saved()==self.server.refresh: break
                time.sleep(.1)
            self.assertFalse(Path(self.a.sock).exists()); self.assertNotEqual(self.server.access,used); self.assertEqual(saved(),self.server.refresh)
        finally:
            if Path(self.a.sock).exists(): self.run_cli('lock')
    def test_release_grant_outlives_the_merge(self):
        r=self.run_cli('unlock','--pr','1','--branch','release/pegmatite','--keep-open','--for','6h'); self.assertEqual(r.returncode,0,r.stderr)
        try:
            self.assertEqual(self.run_cli('merge','--pr','1','--expect-head','abc').returncode,0); time.sleep(2.5)
            self.assertIn('"locked": false',self.run_cli('status').stdout)
            self.server.prs['6']=pull('rel','release/pegmatite'); self.assertEqual(self.run_cli('merge','--pr','6','--expect-head','rel').returncode,0)
            time.sleep(1.5); self.assertIn('"locked": false',self.run_cli('status').stdout)
        finally: self.run_cli('lock')
        e=self.run_cli('rerun','--pr','1','--run','7').stderr
        self.assertIn('gh-agent unlock --repo '+TEST_REPO+' --pr 1 --branch release/pegmatite --keep-open --for 6h',e)
    def test_a_finished_grant_is_not_offered_again(self):
        self.assertEqual(self.run_cli('unlock','--pr','1').returncode,0)
        self.assertEqual(self.run_cli('merge','--pr','1','--expect-head','abc').returncode,0)
        for _ in range(60):
            if '"locked": true' in self.run_cli('status').stdout: break
            time.sleep(.1)
        e=self.run_cli('merge','--pr','2','--expect-head','def').stderr
        self.assertIn('gh-agent unlock --pr N',e); self.assertNotIn('--pr 1',e)
    def test_a_merged_pr_can_be_granted_for_its_runs_only(self):
        self.server.prs['1'].update(state='closed',merged=True,merge_commit_sha='mc'); self.server.prs['2']['state']='closed'
        r=self.run_cli('unlock','--pr','1','--keep-open')
        try:
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertEqual(json.loads((self.root/'shown').read_text().splitlines()[0])['items'][0]['kind'],'rerun')
            self.assertEqual(self.run_cli('rerun','--pr','1','--run','7').returncode,0)
        finally: self.run_cli('lock')
        r=self.run_cli('unlock','--pr','2'); self.assertNotEqual(r.returncode,0); self.assertIn('closed without merging',r.stderr)
    def test_add_needs_its_own_touch_and_keeps_the_deadline(self):
        self.assertIn('No open grant',self.run_cli('unlock','--add','--pr','2').stderr)
        self.assertEqual(self.run_cli('unlock','--pr','1').returncode,0)
        try:
            before=json.loads(self.run_cli('status').stdout)['deadline']
            self.answer('Deny'); self.assertNotEqual(self.run_cli('unlock','--add','--pr','2').returncode,0)
            with self.assertRaisesRegex(mod.Failure,'Not proven'): self.a.call({'command':'extend','repo':TEST_REPO,'proof':'guess','prs':['2'],'branches':[],'workflows':[],'reruns':[]})
            self.assertEqual(json.loads(self.run_cli('status').stdout)['prs'],['1'])
            self.answer('Allow'); r=self.run_cli('unlock','--add','--pr','2','--for','6h'); self.assertEqual(r.returncode,0,r.stderr); self.assertNotIn('ghr_',r.stdout+r.stderr)
            after=json.loads(self.run_cli('status').stdout); self.assertEqual((after['prs'],after['deadline']),(['1','2'],before))
            self.assertEqual(self.run_cli('merge','--pr','2','--expect-head','def').returncode,0)
        finally: self.run_cli('lock')
    def test_lost_answer_to_a_write_is_unknown(self):
        self.assertEqual(self.run_cli('unlock','--pr','1').returncode,0)
        try:
            self.server.lose=True; r=self.run_cli('merge','--pr','1','--expect-head','abc'); self.assertNotEqual(r.returncode,0); self.assertIn('UNKNOWN',r.stderr)
        finally: self.server.lose=False; self.run_cli('lock')
    def test_offline_is_not_theft(self):
        # Offline, a stored token is handed out only if it outlives T3's 5-minute cache of gh auth token.
        self.a.persist('everyday',{'access_token':'ghu_fake_0','refresh_token':'ghr_fake_0','expires_at':time.time()+300})
        self.server.down=True
        with mock.patch.object(mod.time,'sleep'), self.assertRaises(mod.Offline): self.a.token()
        self.a.persist('everyday',{'access_token':'ghu_fake_0','refresh_token':'ghr_fake_0','expires_at':time.time()+600})
        with mock.patch.object(mod.time,'sleep'): self.assertEqual(self.a.token(),'ghu_fake_0')
        self.server.down=False; self.assertEqual(self.a.token(),self.server.access); self.assertEqual(self.server.count,1)
        self.a.persist('merge',{'refresh_token':self.server.refresh}); pair=self.a.refresh('merge',self.server.refresh)
        self.server.down=True; threading.Timer(5,lambda: setattr(self.server,'down',False)).start()
        self.assertEqual(self.a.close(pair),'access token ended'); self.assertFalse((self.a.state/'ALERT').exists())
        self.assertNotEqual(self.server.access,pair['access_token'])
    def test_stolen_refresh_token_is_reported_at_lock(self):
        pair=self.a.refresh('merge',self.server.refresh); self.server.refresh='ghr_fake_thief'
        self.a.close(pair); self.assertIn('Revoke all user tokens',(self.a.state/'ALERT').read_text()); self.assertIn('Revoke',self.run_cli('status').stdout)
    def test_socket_mode_and_peer_rejection(self):
        r,w=os.pipe(); pair=self.a.refresh('merge',self.server.refresh)
        with mock.patch.object(self.a,'peer_uid',return_value=os.getuid()+1):
            t=threading.Thread(target=self.a.serve,args=(pair,{'prs':[],'branches':[],'workflows':['open'],'done':[]},time.time()+2,w))
            t.start(); self.assertEqual(os.read(r,6),b'ready\n'); os.close(r)
            self.assertEqual(Path(self.a.sock).stat().st_mode & 0o777,0o600)
            with socket.socket(socket.AF_UNIX) as s:
                s.connect(self.a.sock); self.assertEqual(s.recv(100),b'')
            t.join(8); self.assertFalse(t.is_alive())
        self.assertNotEqual(self.server.access,pair['access_token'])
    def test_shim_routing(self):
        real=self.root/'real-gh'; real.write_text('#!/usr/bin/env python3\nimport os,json,sys\nprint(json.dumps({"has_token":bool(os.environ.get("GH_TOKEN")),"args":sys.argv[1:]}))\nsys.exit(int(os.environ.get("FAKE_EXIT","0")))\n'); real.chmod(0o700)
        env=dict(self.env,GH_AGENT_REAL_GH=str(real))
        forms=[['-R','ischemist/test-repo','pr','view'],['--repo=ischemist/test-repo','pr','view'],['-Rischemist/test-repo','pr','view'],['api','repos/ischemist/test-repo/pulls'],['pr','view','https://github.com/ischemist/test-repo/pull/1'],['api','https://api.github.com/repos/ischemist/test-repo/pulls']]
        for args in forms:
            p=subprocess.run([str(ROOT/'gh'),*args],env=env,capture_output=True,text=True)
            self.assertEqual(p.returncode,0,p.stderr); self.assertTrue(json.loads(p.stdout)['has_token'])
        for args in (['pr','merge'],['run','rerun'],['workflow','run']):
            p=subprocess.run([str(ROOT/'gh'),*args],env=dict(env,GH_REPO='ischemist/test-repo'),capture_output=True,text=True)
            self.assertNotEqual(p.returncode,0); self.assertIn('Use: gh-agent',p.stderr)
        # A machine without the merge app points agents at Anton's Mac instead of a grant it cannot open.
        plain_cfg=self.root/'plain.json'; plain_cfg.write_text(json.dumps({k:v for k,v in json.loads(Path(env['GH_AGENT_CONFIG']).read_text()).items() if k!='merge_client_id'})); plain_cfg.chmod(0o600)
        p=subprocess.run([str(ROOT/'gh'),'pr','merge','1'],env=dict(env,GH_REPO='ischemist/test-repo',GH_AGENT_CONFIG=str(plain_cfg)),capture_output=True,text=True)
        self.assertNotEqual(p.returncode,0); self.assertIn("work Mac",p.stderr); self.assertNotIn('gh-agent',p.stderr)
        here=dict(env,GH_REPO='ischemist/test-repo'); link='https://github.com/ischemist/other-repo/pull/1'
        for args in (['pr','create','--title','x','--body','see '+link],['pr','create','-b',link],['pr','comment','1','--body',link],['api','graphql','-f','query='+link]):
            p=subprocess.run([str(ROOT/'gh'),*args],env=here,capture_output=True,text=True); self.assertTrue(json.loads(p.stdout)['has_token'],args)
        for args in (['pr','view',link],['api','repos/ischemist/other-repo/pulls'],['-R','ischemist/other-repo','pr','create','-b','x']):
            p=subprocess.run([str(ROOT/'gh'),*args],env=here,capture_output=True,text=True); self.assertTrue(json.loads(p.stdout)['has_token'],args)
        for args in (['-R','someone/elsewhere','pr','merge','1'],['-R','someone/elsewhere','run','rerun','5'],['-R','someone/elsewhere','workflow','run','x.yml'],['pr','merge','https://github.com/someone/elsewhere/pull/1']):
            p=subprocess.run([str(ROOT/'gh'),*args],env=here,capture_output=True,text=True)
            self.assertNotEqual(p.returncode,0); self.assertIn('GitHub website',p.stderr); self.assertNotIn('gh-agent',p.stderr)
        # The broad login is gone: every other repo gets the narrow token too, and a failure there says why.
        other='https://github.com/genesistherapeutics/kubernetes-control-repo/pull/1'
        for args in (['pr','view',other],['api','repos/genesistherapeutics/kubernetes-control-repo/pulls']):
            p=subprocess.run([str(ROOT/'gh'),*args],env=here,capture_output=True,text=True); self.assertTrue(json.loads(p.stdout)['has_token'],args); self.assertEqual(p.stderr,'')
        p=subprocess.run([str(ROOT/'gh'),'pr','view',other],env=dict(here,FAKE_EXIT='1'),capture_output=True,text=True)
        self.assertEqual(p.returncode,1); self.assertIn('give Anton its link',p.stderr)
        p=subprocess.run([str(ROOT/'gh'),'pr','view'],env=dict(env,GH_REPO='ischemist/other-repo',FAKE_EXIT='1'),capture_output=True,text=True)
        self.assertEqual(p.returncode,1); self.assertNotIn('give Anton its link',p.stderr)
        # Tools asking gh for the github.com login (T3) get the narrow token; other hosts and login management pass through.
        token=subprocess.run([str(ROOT/'gh-agent'),'token'],env=env,capture_output=True,text=True).stdout.strip()
        for args in (['auth','token'],['auth','token','--hostname','github.com','--user','amgenesis'],['auth','token','--hostname=github.com']):
            p=subprocess.run([str(ROOT/'gh'),*args],env=env,capture_output=True,text=True); self.assertEqual(p.stdout.strip(),token,args)
        p=subprocess.run([str(ROOT/'gh'),'auth','status','--json','hosts'],env=env,capture_output=True,text=True); self.assertTrue(json.loads(p.stdout)['has_token'])
        for args in (['auth','token','--hostname','ghe.example.com'],['auth','logout'],['config','list']):
            p=subprocess.run([str(ROOT/'gh'),*args],env=env,capture_output=True,text=True); self.assertFalse(json.loads(p.stdout)['has_token'],args)
        fakegit=self.root/'git'; fakegit.write_text('#!/bin/sh\necho git@github.com:ischemist/test-repo.git\n'); fakegit.chmod(0o700)
        git_env=dict(env,PATH=str(self.root)+os.pathsep+env.get('PATH',''))
        git_env.pop('GH_REPO',None)
        p=subprocess.run([str(ROOT/'gh'),'pr','view'],env=git_env,capture_output=True,text=True)
        self.assertTrue(json.loads(p.stdout)['has_token'])
        fakegit.write_text('#!/bin/sh\necho play:/mnt/scratch/repo.git\n')  # An origin off GitHub names no GitHub repo.
        p=subprocess.run([str(ROOT/'gh'),'api','user'],env=dict(git_env,FAKE_EXIT='1'),capture_output=True,text=True)
        self.assertTrue(json.loads(p.stdout)['has_token']); self.assertNotIn('give Anton its link',p.stderr)
        (self.a.state/'everyday.json').unlink()
        p=subprocess.run([str(ROOT/'gh'),'pr','view'],env=dict(env,GH_REPO='ischemist/test-repo'),capture_output=True,text=True)
        self.assertNotEqual(p.returncode,0); self.assertEqual(p.stdout,'')
        p=subprocess.run([str(ROOT/'gh'),'pr','view'],env=dict(env,GH_REPO='ischemist/test-repo',GH_TOKEN='explicit-fake'),capture_output=True,text=True)
        self.assertTrue(json.loads(p.stdout)['has_token'])
    def test_repo_is_resolved_and_limited_to_owners(self):
        self.assertEqual(mod.resolve_repo('git@github.com:ISCHEMIST/Grow.git',['ischemist']),'ischemist/grow')
        self.assertEqual(mod.resolve_repo('https://github.com/ischemist/grow',['ischemist']),'ischemist/grow')
        for bad in ('arayadylkhan/website','genesistherapeutics/am_workspace','https://github.com/batistagroup/x.git'):
            with self.assertRaisesRegex(mod.Failure,'not covered'): mod.resolve_repo(bad,['ischemist'])
        env=dict(self.env); env.pop('GH_REPO')
        r=self.run_cli('unlock','--pr','1','--repo','someone/elsewhere',env=env)
        self.assertNotEqual(r.returncode,0); self.assertIn('not covered',r.stderr); self.assertEqual(self.server.count,0)
        self.assertFalse((self.root/'shown').exists())
    def test_grant_is_bound_to_its_repo(self):
        r=self.run_cli('unlock','--pr','1','--keep-open')  # stays open after the merge, so finally can lock it while the fake server is up
        self.assertEqual(r.returncode,0,r.stderr); self.assertEqual(json.loads(r.stdout)['repo'],TEST_REPO)
        try:
            self.assertIn(TEST_REPO,(self.root/'shown').read_text())
            other=self.run_cli('merge','--pr','1','--expect-head','abc','--repo','ischemist/other-repo')
            self.assertNotEqual(other.returncode,0); self.assertIn('open grant is for '+TEST_REPO,other.stderr)
            self.assertFalse([c for c in self.server.calls if c[0]=='PUT'])
            self.assertIn(TEST_REPO,self.run_cli('status').stdout)
            ok=self.run_cli('merge','--pr','1','--expect-head','abc')
            self.assertEqual(ok.returncode,0,ok.stderr)
            self.assertEqual([c[1] for c in self.server.calls if c[0]=='PUT'],['/repos/'+TEST_REPO+'/pulls/1/merge'])
        finally:
            if Path(self.a.sock).exists(): self.run_cli('lock')
    def test_without_merge_login_grant_commands_go_nowhere(self):
        del self.c['merge_client_id']; self.config.write_text(json.dumps(self.c))
        for cmd in (['unlock','--pr','1'],['merge','--pr','1','--expect-head','abc'],['rerun','--run','7'],['dispatch','--workflow','ok.yml'],['lock'],['status']):
            r=self.run_cli(*cmd)
            self.assertNotEqual(r.returncode,0,cmd); self.assertIn("work Mac",r.stderr)
        self.assertEqual(self.server.count,0); self.assertEqual(self.server.calls,[]); self.assertFalse((self.root/'shown').exists())
        self.assertEqual(self.run_cli('token').returncode,0)
    def test_remote_client_relays_with_the_resolved_repo(self):
        del self.c['merge_client_id']
        srv=socket.socket(); srv.bind(('127.0.0.1',0)); srv.listen(4); port=srv.getsockname()[1]
        got=[]
        def serve():
            for reply in ({'exit':0,'stdout':'{"merged": true}\n','stderr':''},{'exit':3,'stdout':'','stderr':'refused\n'}):
                c,_=srv.accept()
                with c:
                    got.append(json.loads(c.makefile('rb').readline())); c.sendall(json.dumps(reply).encode()+b'\n')
        th=threading.Thread(target=serve,daemon=True); th.start()
        self.c['remote']='127.0.0.1:%d'%port; self.config.write_text(json.dumps(self.c))
        r=self.run_cli('merge','--pr','1','--expect-head','abc','--repo','https://github.com/ischemist/test-repo.git')
        self.assertEqual((r.returncode,r.stdout),(0,'{"merged": true}\n'),r.stderr)
        r=self.run_cli('status'); self.assertEqual((r.returncode,r.stderr),(3,'refused\n'))
        th.join(5); srv.close()
        self.assertEqual(got[0],{'argv':['merge','--pr','1','--expect-head','abc','--repo',TEST_REPO]})
        self.assertEqual(got[1],{'argv':['status','--repo',TEST_REPO]})
        # Foreign repos never leave this Mac; an unreachable approval Mac says so.
        r=self.run_cli('unlock','--pr','1','--repo','someone/elsewhere'); self.assertIn('not covered',r.stderr)
        r=self.run_cli('lock'); self.assertEqual(r.returncode,1); self.assertIn('Could not reach the approval Mac',r.stderr)
        self.assertEqual(self.server.calls,[]); self.assertEqual(self.server.count,0)
    def test_rerun_must_belong_to_the_granted_pr(self):
        g={'prs':['1'],'branches':[],'workflows':[],'reruns':[],'done':[],'opened':time.time()}
        self.server.runs['40']=dict(run('abc',branch='other-pr-branch'),pull_requests=[{'number':9}])
        with self.assertRaisesRegex(mod.Failure,'not a PR run on the head of PR 1'):
            self.a.authorize({'command':'rerun','pr':1,'run':40},g,time.time()+30,self.server.access)
        self.server.runs['41']=dict(run('abc',branch='other-pr-branch'),pull_requests=[{'number':1}])
        self.assertIn('rerun-failed-jobs',self.a.authorize({'command':'rerun','pr':1,'run':41},g,time.time()+30,self.server.access)[0])
    def test_merged_pr_grant_stays_open_for_its_reruns(self):
        self.server.prs['1'].update(state='closed',merged=True)
        r=self.run_cli('unlock','--pr','1'); self.assertEqual(r.returncode,0,r.stderr)
        try:
            self.assertEqual(json.loads(r.stdout)['unlocked']['rerun_prs'],['1'])
            self.assertFalse(self.a.finished(json.loads(r.stdout)['unlocked'],self.server.access))
        finally: self.run_cli('lock')
    def test_wrapper_names_gh_agent_when_approval_is_remote_and_respects_callers(self):
        real=self.root/'real-gh'; real.write_text('#!/usr/bin/env python3\nimport os,json,sys\nprint(json.dumps({"gh_token":os.environ.get("GH_TOKEN"),"args":sys.argv[1:]}))\n'); real.chmod(0o700)
        remote_cfg=self.root/'remote.json'; remote_cfg.write_text(json.dumps({k:v for k,v in self.c.items() if k!='merge_client_id'}|{'remote':'127.0.0.1:1'})); remote_cfg.chmod(0o600)
        env=dict(self.env,GH_AGENT_REAL_GH=str(real),GH_AGENT_CONFIG=str(remote_cfg))
        p=subprocess.run([str(ROOT/'gh'),'pr','merge','1'],env=env,capture_output=True,text=True)
        self.assertNotEqual(p.returncode,0); self.assertIn('gh-agent unlock --pr N --as MODEL',p.stderr)
        p=subprocess.run([str(ROOT/'gh'),'pr','view'],env=dict(env,GITHUB_TOKEN='callers-own'),capture_output=True,text=True)
        self.assertIsNone(json.loads(p.stdout)['gh_token'])
        p=subprocess.run([str(ROOT/'gh'),'auth','token'],env=dict(env,GH_HOST='ghe.example.com'),capture_output=True,text=True)
        self.assertEqual(json.loads(p.stdout)['args'],['auth','token'])
    def test_daemon_unlock_and_lock(self):
        r=self.run_cli('unlock','--pr','1')
        self.assertEqual(r.returncode,0,r.stderr)
        old=self.server.access
        try:
            status=self.run_cli('status')
            self.assertIn('minutes_left',status.stdout)
            denied=self.run_cli('merge','--pr','2','--expect-head','abc')
            self.assertNotEqual(denied.returncode,0)
            locked=self.run_cli('lock')
            self.assertEqual(locked.returncode,0,locked.stderr)
            self.assertNotEqual(old,self.server.access)
            self.assertEqual(self.a.age(self.a.read('merge.age'),'nano-id').decode(),self.server.refresh)
            for result in (r,status,denied,locked):
                self.assertNotIn('ghr_fake',result.stdout+result.stderr)
                self.assertNotIn('ghu_fake',result.stdout+result.stderr)
        finally:
            if Path(self.a.sock).exists(): self.run_cli('lock')

    def test_environment_cannot_redirect(self):
        del self.c['test_server']; self.config.write_text(json.dumps(self.c))
        with mock.patch.dict(os.environ,{'GH_AGENT_API_URL':'http://attacker.invalid'}):
            self.assertEqual(mod.Agent().api,'https://api.github.com')

if __name__=='__main__':
    try: unittest.main(verbosity=2)
    finally: shutil.rmtree(ROOT, ignore_errors=True)
