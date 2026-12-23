import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
import json
from threading import Thread
import serve as s


class Mock(s.Handler):
    def do_POST(self):
        self.server.calls.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.respond(dict(choices=[dict(message=dict(content=s.encode(self.server.answer).decode()))],
                          usage=dict(total_tokens=51)),code=self.server.code)


class TestAnalyst(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.thread="a"*32
        self.stub=s.HTTPServer(("127.0.0.1",0),Mock)
        self.stub.calls=[]
        self.stub.code=200
        self.stub.answer=s.demo("检索")
        Thread(target=self.stub.serve_forever,args=(0.01,),daemon=True).start()
        self.addCleanup(self.stub.server_close)
        self.addCleanup(self.stub.shutdown)
        url=f"http://127.0.0.1:{self.stub.server_port}/v1/chat/completions"
        self.app=s.Analyst(self.root,s.Gateway(url,"test","dummy-test-key"))

    def test_offline(self):
        app=s.Analyst(self.root)
        self.assertEqual(app.ask(self.thread,"工具")["tokens"],0)
        self.assertEqual(self.stub.calls,[])
        self.assertEqual(self.app.history(self.thread),[])

    def test_live_contract(self):
        row=self.app.ask(self.thread,"检索")
        self.assertEqual(row["tokens"],51)
        self.assertEqual(row["status"],"ok")
        self.assertNotIn("dummy-test-key",self.app.log(self.thread).read_text("utf8"))
        self.app.ask(self.thread,"追问")
        context=json.loads(self.stub.calls[-1]["messages"][1]["content"])
        self.assertEqual(context["history"][0]["question"],"检索")
        self.assertEqual(context["evidence"],s.FACTS)
        self.assertEqual(len(self.app.history(self.thread)),2)

    def test_bad_quote(self):
        self.stub.answer["citations"][0]["quote"]="无此依据"
        row=self.app.ask(self.thread,"提问")
        self.assertEqual(row["status"],"invalid")
        self.assertNotIn("answer",row)
        self.app.ask(self.thread,"再次提问")
        self.assertEqual(json.loads(self.stub.calls[-1]["messages"][1]["content"])["history"],[])

    def test_wrong_id(self):
        self.stub.answer["citations"][0]["id"]="B.2"
        self.assertEqual(self.app.ask(self.thread,"问题")["status"],"invalid")

    def test_failure(self):
        self.stub.code=429
        self.assertEqual(self.app.ask(self.thread,"提问")["status"],"unavailable")
        self.assertEqual(len(self.stub.calls),1)

    def test_service_constraints(self):
        with self.assertRaises(ValueError):
            s.Gateway("http://remote.invalid/v1/chat/completions","x","x")
        with self.assertRaises(ValueError):
            self.app.history("../other")
        with self.assertRaises(ValueError):
            self.app.ask(self.thread,"  ")
        self.assertFalse(self.stub.calls)

    def test_trace_drift(self):
        with self.assertRaises(ValueError):
            s.evidence(dict(s.TRACE,uid="other"))

    def test_unexpected_action(self):
        self.stub.answer["execute"]=True
        self.assertEqual(self.app.ask(self.thread,"提问")["status"],"invalid")


if __name__=="__main__":
    unittest.main()
