import unittest
import bba_timing_verifier as v
from test_bba_timing_verifier import row, CONFIG

class EmptySearchResponseTests(unittest.TestCase):
    def test_null_sources_are_an_empty_search(self):
        from types import SimpleNamespace
        response=SimpleNamespace(model_dump=lambda: {'output':[{'type':'web_search_call','status':'completed','action':{'sources':None}}]})
        self.assertEqual(v.cited_urls(response),set())

    def test_completed_search_without_sources_returns_no_claims(self):
        from types import SimpleNamespace
        response=SimpleNamespace(status='completed',model_dump=lambda: {'output':[{'type':'web_search_call','status':'completed','action':{'sources':None}}]})
        calls=[]
        client=SimpleNamespace(responses=SimpleNamespace(create=lambda **kw: calls.append(kw) or response))
        self.assertEqual(v.ai_claims(client,row(),CONFIG,'gpt-4.1'),([],set()))
        self.assertEqual(len(calls),1)

