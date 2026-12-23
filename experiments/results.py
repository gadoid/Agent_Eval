"""M9.3 单题实验结果。隔离的 v10 库，按已选尝试关联，不调用模型。"""
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from scoring.chain import answer_sha
from scoring.paired import metrics, summarize
from scoring.items import build_context, extract_items, item_sha_of, SCALES
from scoring.store import Store, evalset_version_of
from .journal import isolated
from .manifest import digest, require
from .preview import ROOT, normalize, effective_cases, _base_case


@contextmanager
def results(preview, *, retries=None, fixture=False):
    """真实结果按计划分库。合成数据只能进入临时库。单写者，成功退出时原子备份。"""
    require(type(fixture) is bool, "invalid fixture mode")
    manifest = normalize(preview, retries)
    require(manifest["design"] == "paired-followup@1.0.0", "only paired follow-up supported")
    cases = effective_cases(preview["design"], _base_case())
    with TemporaryDirectory(prefix="m93-") as tmp:
        root = Path(tmp).resolve() if fixture else ROOT/"archive/experiment-results"
        folder = isolated(root/manifest["plan_id"])
        folder.mkdir(parents=True, exist_ok=True)
        path = isolated(folder/"scores.sqlite")
        # Store 的写方法会自行提交，先在内存工作副本上处理，避免半批入库。
        with closing(sqlite3.connect(isolated(folder/"writer.sqlite"),timeout=0)) as guard:
            guard.execute("BEGIN IMMEDIATE")
            with closing(sqlite3.connect(path)) as disk, closing(Store(":memory:")) as store:
                version = disk.execute("PRAGMA data_version").fetchone()
                if disk.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
                    require(disk.execute("SELECT value FROM meta WHERE key='experiment_plan'").fetchone()
                            == (manifest["plan_id"],), "wrong experiment database")
                    disk.backup(store.conn)
                else:
                    with store.conn:
                        store.conn.execute("INSERT INTO meta VALUES ('experiment_plan',?)",(manifest["plan_id"],))
                        store.conn.executescript("""
                        CREATE TABLE bindings(answer TEXT PRIMARY KEY, sample TEXT NOT NULL,
                          attempt TEXT UNIQUE NOT NULL, session TEXT UNIQUE NOT NULL, fp TEXT NOT NULL);
                        CREATE TABLE abstentions(id INTEGER PRIMARY KEY, answer TEXT NOT NULL,
                          value INTEGER NOT NULL, reviewer TEXT NOT NULL, reason TEXT NOT NULL);
                        CREATE TABLE reports(id TEXT PRIMARY KEY, body TEXT NOT NULL);
                        """)
                yield Results(manifest,cases,store,fixture,preview["design"])
                require(disk.execute("PRAGMA data_version").fetchone()==version, "concurrent scoring change")
                store.conn.backup(disk)


class Results:
    def __init__(self,manifest,cases,store,fixture,design):
        self.manifest,self.cases,self.store = manifest,cases,store
        self.fixture,self.model = fixture,design["runtime"]["model"]
        self.runtime=design["runtime"]
        self.persona=design["fixed"]["controls"]["persona"]
        self.samples = {s["sample_id"]:s for s in manifest["samples"]}

    def ingest(self, sample_id, record, run):
        s = self.samples[sample_id]
        aid = s["answer_id"]
        case = self.cases[s["group"]]
        require(record.get("synthetic",False) is self.fixture and
                run.get("synthetic",False) is self.fixture, "mixed evidence")
        require(record["run_id"]==run["run_id"]==s["run_id"] and
                record["episode_id"]==s["episode_id"] and record["trial"]==s["trial"] and
                record["uid"]==case["uid"] and record["mode"]=="natural" and
                record["evalset_version"]==evalset_version_of(run)==case["evalset_version"],
                "wrong attempt")
        require(record["case"]==case and record["skills_sha256"]==self.manifest["source_fp"],
                "input or source drift")
        fields=run["subject"]["fields"]
        version = self.runtime["version"]
        if fields["agent"].get("name")=="fake-dsh":
            require(self.fixture, "not production evidence")
            version = "0.2.1-test"
        require(fields["model"]==self.model and fields["reasoning_effort"]==self.runtime["effort"]
                and fields["skills_mode"]=="isolated" and fields["agent"]["version"]==version
                and fields["dsh_profile"]==self.persona, "runtime drift")
        # 只登记所需字段，避免把原始 profile 和环境配置带入实验库。
        run={k:run[k] for k in ("run_id","subject","snapshot","started_at","diagnostic") if k in run}
        turns = record["turns"]
        require(record["status"]=="ok" and len(turns)==2 and
                all(t["status"]=="ok" and t["source"]=="live" and t["output"].strip() and
                    t["input"]==case["turns"][i]["content"] and t["observations"]["model"]==self.model
                    for i,t in enumerate(turns)) and record["final_output"]==turns[-1]["output"],
                "incomplete or wrong model")
        session = record["artifacts"]["session_id"]
        require(isinstance(session,str) and session.strip(),"missing session")
        require(self.fixture or not session.startswith("demo-"),"not production evidence")
        conn = self.store.conn
        old = conn.execute("SELECT fp FROM bindings WHERE answer=?",(aid,)).fetchone()
        fp = digest("episode/v1",record,run)
        if old:
            require(old["fp"]==fp and self._answer(s)==record,"conflicting reimport")
            return False
        require(not self.store.answer(aid) and not self.store.run(s["run_id"]),"occupied identity")
        require(not conn.execute("SELECT 1 FROM bindings WHERE session=?",(session,)).fetchone(),
                "session reuse")
        self.store.register_run(s["run_id"],s["run_id"],run)
        require(self.store.ingest_answer(record,s["run_id"],run)==aid,"answer mismatch")
        with conn:
            conn.execute("INSERT INTO bindings VALUES(?,?,?,?,?)",
                         (aid,sample_id,s["attempt_id"],session,fp))
        return True

    def _answer(self,s):
        aid=s["answer_id"]
        binding=self.store.conn.execute("SELECT * FROM bindings WHERE answer=?",(aid,)).fetchone()
        a=self.store.answer(aid)
        if not binding and not a:
            return None
        require(binding and a and binding["sample"]==s["sample_id"] and
                binding["attempt"]==s["attempt_id"] and a["qkey"]==s["qkey"],"wrong binding")
        record=json.loads(a["record_json"])
        run=json.loads(self.store.run(s["run_id"])["snapshot_json"])
        require(binding["fp"]==digest("episode/v1",record,run),"answer drift")
        return record

    def annotate(self,sample_id,value,reviewer,reason):
        s=self.samples[sample_id]
        require(self._answer(s) and type(value) is bool and reviewer.strip() and reason.strip(),
                "invalid refusal annotation")
        self.store.annotate_abstention(s["answer_id"],value,reviewer,reason)

    def bind_verdicts(self,sample_id,chain,rows):
        """关联评分链已有输出。重复提交相同判定无副作用，改口径需另选版本。"""
        s=self.samples[sample_id]
        record=self._answer(s)
        require(record and chain.strip() and rows, "missing answer, chain or verdicts")
        ctx=build_context(record)
        items={i.id:i for i in extract_items(ctx)}
        seen=set()
        for row in rows:
            key=row["item"]["id"]
            require(key in items and key not in seen, "duplicate or unknown item")
            seen.add(key)
            item=items[key]
            require(row["run_id"]==s["run_id"] and row["episode_id"]==s["episode_id"]
                    and row["uid"]==record["uid"] and row["item"]["turn"]==item.turn
                    and row["item"]["kind"]==item.kind and row["item_sha"]==item_sha_of(item)
                    and row["answer_sha"]==answer_sha(ctx.answer_for(item)), "wrong verdict target")
            machine=row["machine"]
            require(row.get("synthetic",False) is self.fixture and
                    (self.fixture or machine.get("source") not in ("synthetic","human")),
                    "invalid verdict source")
            require((row["status"]=="ok" and machine.get("value") in SCALES[item.kind])
                    or (row["status"] in ("undecided","error") and machine.get("value") is None),
                    "invalid verdict")
        args=(s["answer_id"],s["standard_fp"],chain)
        old=self.store.verdicts(*args)
        if old:
            old_by_id={v["item_id"]:v for v in old}
            require(set(old_by_id)==seen, "conflicting verdict batch")
            for row in rows:
                v=old_by_id[row["item"]["id"]]
                require(all(v[k]==row[k] for k in ("status","answer_sha","item_sha"))
                        and all(v[k]==row["machine"].get(k,"") for k in ("source","operator","reason"))
                        and all(v[k]==row["machine"].get(k) for k in ("value","score"))
                        and json.loads(v["trace_json"])==(row.get("trace") or []), "conflicting verdict")
            return False
        self.store.write_verdicts(*args,rows)
        return True

    def _metrics(self,s,chain):
        record=self._answer(s)
        if record is None:
            return {k:{"excluded":"missing_answer"} for k in ("X1","F1","abstention")}
        return metrics(self.store,s,chain,record)

    def report(self,chain):
        require(isinstance(chain,str) and chain.strip(),"choose one scoring chain")
        pairs={}
        for s in self.samples.values():
            pair=pairs.setdefault(s["pair_id"],{})
            pair[s["group"]]=dict(sample_id=s["sample_id"],attempt_id=s["attempt_id"],
                                  answer_id=s["answer_id"],metrics=self._metrics(s,chain))
        subjects=set()
        tools=set()
        for pair in pairs.values():
            records=[self.store.answer(x["answer_id"]) for x in pair.values()]
            if all(records):
                for record in records:
                    tools.add(record["tools_sha"])
                    subjects.add(self.store.run(record["run_id"])["subject_json"])
                require(records[0]["tools_sha"] and len(tools)==1,"observed tools drift")
                require(len(subjects)==1,"subject drift")
        body=dict(synthetic=self.fixture,plan_id=self.manifest["plan_id"],
                  manifest_id=self.manifest["manifest_id"],chain=chain,pairs=pairs,
                  policy="turn2-strict-v1",summary=summarize(pairs))
        key=digest("paired-report/v1",body)
        with self.store.conn as conn:
            conn.execute("INSERT OR IGNORE INTO reports VALUES(?,?)",(key,json.dumps(body)))
        return self.replay(key)

    def replay(self,key):
        saved=self.store.conn.execute("SELECT body FROM reports WHERE id=?",(key,)).fetchone()
        require(saved,"unknown report")
        body=json.loads(saved["body"])
        require(key==digest("paired-report/v1",body) and body["summary"]==summarize(body["pairs"]),
                "report drift")
        return dict(body,report_id=key)
