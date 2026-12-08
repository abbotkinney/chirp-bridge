import json,os,subprocess,sys,tempfile,unittest
from pathlib import Path
SCRIPT=Path(__file__).with_name("oscar.py")
class OscarTests(unittest.TestCase):
 def run_cli(self,*args,code=0):
  p=subprocess.run([sys.executable,str(SCRIPT),*args],env=os.environ.copy(),text=True,capture_output=True)
  self.assertEqual(p.returncode,code,p.stderr+p.stdout); return json.loads(p.stdout)
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); os.environ["OSCAR_DB"]=str(Path(self.tmp.name)/"oscar.db")
  self.run_cli("add-pool","--provider","demo-free","--resource","api_calls","--capacity","10","--unit","calls","--source","official quota page")
  self.id=self.run_cli("report")["pools"][0]["id"]
 def tearDown(self): self.tmp.cleanup(); os.environ.pop("OSCAR_DB",None)
 def test_reserve_consume(self):
  r=self.run_cli("reserve","--pool",self.id,"--amount","4","--task","ci")
  self.run_cli("settle","--reservation",r["reservation_id"],"--action","consume")
  p=self.run_cli("report")["pools"][0]; self.assertEqual(p["used"],4); self.assertEqual(p["available"],6)
 def test_hard_stop(self):
  self.run_cli("record","--pool",self.id,"--amount","10")
  self.run_cli("reserve","--pool",self.id,"--amount","1","--task","stop",code=3)
 def test_release(self):
  r=self.run_cli("reserve","--pool",self.id,"--amount","3","--task","trial")
  self.run_cli("settle","--reservation",r["reservation_id"],"--action","release")
  self.assertEqual(self.run_cli("report")["pools"][0]["available"],10)
 def test_double_settlement_refused(self):
  r=self.run_cli("reserve","--pool",self.id,"--amount","4","--task","idempotency")
  self.run_cli("settle","--reservation",r["reservation_id"],"--action","consume")
  self.run_cli("settle","--reservation",r["reservation_id"],"--action","consume",code=3)
  p=self.run_cli("report")["pools"][0]; self.assertEqual(p["used"],4); self.assertEqual(p["reserved"],0)
 def test_conflicting_settlement_refused(self):
  r=self.run_cli("reserve","--pool",self.id,"--amount","2","--task","conflict")
  self.run_cli("settle","--reservation",r["reservation_id"],"--action","release")
  self.run_cli("settle","--reservation",r["reservation_id"],"--action","consume",code=3)
  p=self.run_cli("report")["pools"][0]; self.assertEqual(p["used"],0); self.assertEqual(p["reserved"],0)
if __name__=="__main__": unittest.main()
