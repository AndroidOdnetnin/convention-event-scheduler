"""Reload regressions: request bursts, disconnected browsers, and busy searches."""
import socket,tempfile,threading,time,unittest
from pathlib import Path
from unittest.mock import Mock
from app import Store,create_server
from improvement import Improvement
from live import LiveSession
from test_app import export

class ReloadTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
  self.store=Store(Path(self.temp.name)/'prototype.db')
  self.store.import_csv(export('1'));self.store.generate_schedule(15,True)
 def test_browser_burst_can_queue_before_accept(self):
  server=create_server(self.store,0);self.addCleanup(server.server_close)
  clients=[]
  try:
   for _ in range(32):clients.append(socket.create_connection(server.server_address,timeout=.3))
  finally:
   for client in clients:client.close()
 def test_disconnected_reply_does_not_attempt_another_response(self):
  server=create_server(self.store,0);self.addCleanup(server.server_close)
  handler=object.__new__(server.RequestHandlerClass)
  handler.send_response=Mock();handler.send_header=Mock();handler.end_headers=Mock()
  handler.wfile=Mock();handler.wfile.write.side_effect=ConnectionAbortedError('reload')
  handler.reply(200,{'saved':True})
  self.assertEqual(handler.send_response.call_count,1)
 def test_search_yields_and_still_observes_budget(self):
  from improvement import search_check
  from unittest.mock import patch
  cancel=Mock(wraps=threading.Event())
  with patch('improvement.time.monotonic',return_value=10) as clock:
   check=search_check(cancel,11)
   check();cancel.wait.assert_not_called()
   clock.return_value=10.02;check();cancel.wait.assert_called_once_with(.001)
   clock.return_value=11
   with self.assertRaises(TimeoutError):check()
  cancel.set()
  with self.assertRaises(TimeoutError):search_check(cancel,time.monotonic()+1)()
