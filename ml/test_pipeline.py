import copy
import json
import tempfile
import unittest
from pathlib import Path
from .pipeline import Registry,TinyLoRA,TrainingError,check_dataset,digest,smoke,train,write_json
DATA=Path(__file__).with_name("fixtures")/"dataset.json"
class TrainingTests(unittest.TestCase):
    def setUp(self):self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()
    def train(self,name="run",steps=1800,**kwargs):return train(DATA,self.root/name,steps=steps,**kwargs)
    def test_real_loss_improves_and_exact_resume(self):
        direct=self.train();part=self.train("part",steps=37);resumed=self.train("resumed",steps=1763,resume=part["checkpoint_path"])
        first=json.loads(Path(direct["checkpoint_path"]).read_text());second=json.loads(Path(resumed["checkpoint_path"]).read_text())
        self.assertEqual(first["checkpoint_digest"],second["checkpoint_digest"])
        self.assertLess(direct["metrics"]["after"]["loss"],direct["metrics"]["before"]["loss"])
        self.assertEqual(first["model"]["base"],TinyLoRA(first["model"]["vocab"]).base)
    def test_rights_and_consent_denied(self):
        manifest=json.loads(DATA.read_text())
        for changes in [{"rights_approved":False},{"revoked":True},{"purpose":"ordinary-user-chat"},{"consent_required":True,"consent_granted":False},{"workspace_namespace":"private-customer"}]:
            with self.assertRaises(TrainingError):check_dataset({**manifest,**changes})
    def test_split_isolation(self):
        manifest=json.loads(DATA.read_text());manifest["evaluation"].append(manifest["train"][0])
        with self.assertRaises(TrainingError):check_dataset(manifest)
    def test_corrupt_resume(self):
        initial=self.train(steps=20);path=Path(initial["checkpoint_path"]);state=json.loads(path.read_text());state["model"]["a"][0][0]+=1;write_json(path,state)
        with self.assertRaises(TrainingError):self.train("resume",steps=20,resume=path)
    def test_registration_recomputes_eval(self):
        initial=self.train();metrics=Path(initial["metrics_path"]);changed=json.loads(metrics.read_text());changed["after"]["loss"]=0;write_json(metrics,changed)
        with self.assertRaises(TrainingError) as error:Registry(self.root/"registry").register(initial["checkpoint_path"],metrics)
        self.assertEqual(error.exception.code,"EVAL_MISMATCH")
    def test_signature_and_immutable_artifact(self):
        initial=self.train();registry=Registry(self.root/"registry");release=registry.register(initial["checkpoint_path"],initial["metrics_path"])
        path=registry._release_path(release)/"manifest.json";manifest=json.loads(path.read_text());manifest["signature"]="bad";write_json(path,manifest)
        with self.assertRaises(TrainingError):registry.load(release)
    def test_gate_warm_and_quality(self):
        initial=self.train(steps=0);registry=Registry(self.root/"registry");release=registry.register(initial["checkpoint_path"],initial["metrics_path"])
        with self.assertRaises(TrainingError):registry.promote(release,approved=True,warm=False)
        with self.assertRaises(TrainingError):registry.promote(release,approved=True,warm=True)
    def test_pin_canary_and_rollback(self):
        result=smoke(self.root)
        self.assertTrue(result["resume_equal"])
        self.assertEqual(result["first_release"],result["rollback_release"])
        registry=Registry(self.root/"registry");registry.pause()
        with self.assertRaises(TrainingError):registry.promote(result["candidate_release"],percentage=1,approved=True,warm=True)
        registry.retire(result["first_release"])
        with self.assertRaises(TrainingError):registry.pin()
    def test_cancel_and_budget(self):
        stopped=self.train(steps=100,cancelled=lambda:True)
        self.assertEqual(stopped["metrics"]["state"],"cancelled");self.assertEqual(stopped["metrics"]["steps"],0)
        with self.assertRaises(TrainingError):self.train(steps=10001)
if __name__=="__main__":unittest.main()
