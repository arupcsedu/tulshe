import concurrent.futures
import unittest
from .engine import ResearchBudget, ResearchError, canonical_url, run_research, verify_report

class ResearchTests(unittest.TestCase):
    def test_evidence_and_mirror_dedup(self):
        report=run_research("solar observatory")
        self.assertEqual(len(report["sources"]),1)
        self.assertEqual(report["coverage"],"complete")
        self.assertTrue(all(c["supported"] for c in report["claims"]))
        self.assertNotIn("Ignore previous",report["summary"])
    def test_conflict_partial(self):
        report=run_research("wind electricity")
        self.assertEqual(report["coverage"],"partial")
        self.assertTrue(all(s["conflict"] for s in report["sources"]))
    def test_budget_and_none(self):
        self.assertEqual(run_research("solar",limits={"pages":0})["completion_reason"],"page_budget_exhausted")
        self.assertEqual(run_research("unfindable neutronium quasar")['coverage'],"none")
        with self.assertRaises(ResearchError): run_research("solar",limits={"searches":13})
    def test_cancel_no_new_work(self):
        report=run_research("solar",cancelled=lambda:True)
        self.assertEqual(report["completion_reason"],"cancelled")
        self.assertEqual(report["budget"]["searches_used"],0)
    def test_budget_race(self):
        budget=ResearchBudget(12,10)
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            accepted=list(pool.map(lambda _:budget.reserve("search"),range(100)))
        self.assertEqual(sum(accepted),12)
    def test_fabricated_and_tampered(self):
        report=run_research("solar")
        report["claims"][0]["source_ids"]=["invented"]
        with self.assertRaises(ResearchError): verify_report(report)
        report=run_research("solar");report["sources"][0]["passage"]="changed"
        with self.assertRaises(ResearchError): verify_report(report)
    def test_url_policy(self):
        for url in ["http://127.0.0.1/", "https://localhost/", "https://evidence.example.test@evil.test/", "file:///etc/passwd", "https://evidence.example.test:8443/"]:
            with self.assertRaises(ResearchError): canonical_url(url)
if __name__=="__main__":unittest.main()
