import functools
import http.client
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from scripts.local_server import LineLensHandler


class LocalServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = TemporaryDirectory()
        root=Path(cls.directory.name)
        (root/'index.html').write_text('public app',encoding='utf8')
        (root/'.env').write_text('private-test-sentinel',encoding='utf8')
        (root/'.git').mkdir()
        (root/'.git'/'config').write_text('private-test-sentinel',encoding='utf8')
        (root/'data').mkdir()
        (root/'data'/'env_state.json').write_text('private-test-sentinel',encoding='utf8')
        cls.server=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(LineLensHandler,directory=cls.directory.name))
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.directory.cleanup()

    def request(self,path,method='GET',body=None,headers=None):
        connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=3)
        try:
            connection.request(method,path,body=body,headers=headers or {})
            response=connection.getresponse()
            return response.status,response.read().decode()
        finally:
            connection.close()

    def test_public_home_and_secret_free_health(self):
        self.assertEqual(self.request('/'),(200,'public app'))
        status,body=self.request('/api/health')
        self.assertEqual(status,200)
        self.assertNotIn('root',json.loads(body))

    def test_private_files_encoded_paths_and_directories_are_blocked(self):
        for path in ['/.env','/%2eenv','/.git/config','/data/env_state.json','/data/','/../.env','/%2e%2e/.env','/data/..%5c.env','/index.html:secret']:
            for method in ['GET','HEAD']:
                status,body=self.request(path,method)
                self.assertEqual(status,403,(path,method))
                self.assertNotIn('private-test-sentinel',body)

    def test_untrusted_host_and_origin_never_start_refresh(self):
        body=json.dumps({'command_name':'nfl_current'})
        with patch('scripts.local_server.run_refresh') as refresh:
            for headers in [{'Host':'attacker.invalid'}, {'Origin':'https://attacker.invalid'}, {'Origin':'null'}, {'Sec-Fetch-Site':'cross-site'}]:
                self.assertEqual(self.request('/api/refresh','POST',body,{'Content-Type':'application/json',**headers})[0],403)
            refresh.assert_not_called()

    def test_bad_payloads_and_oversize_body_are_rejected(self):
        with patch('scripts.local_server.run_refresh') as refresh:
            for body in ['{}','[]','null','{bad','{"command_name":"arbitrary-shell"}']:
                self.assertEqual(self.request('/api/refresh','POST',body,{'Content-Type':'application/json'})[0],400)
            # Announce an oversized body without transmitting it: the server must
            # refuse before reading. Sending it anyway can produce Windows TCP RST.
            self.assertEqual(self.request('/api/refresh','POST','',{'Content-Type':'application/json','Content-Length':'9000'})[0],413)
            self.assertEqual(self.request('/api/refresh','POST','{}',{'Content-Type':'text/plain'})[0],415)
            refresh.assert_not_called()

    def test_same_origin_named_command_is_allowed(self):
        headers={'Content-Type':'application/json','Origin':f'http://127.0.0.1:{self.server.server_port}'}
        with patch('scripts.local_server.run_refresh',return_value={'success':True}) as refresh:
            status,body=self.request('/api/refresh','POST',json.dumps({'command_name':'nfl_current'}),headers)
            self.assertEqual(status,200)
            refresh.assert_called_once_with('nfl_current')
