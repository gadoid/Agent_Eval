"""单计划的本机演练日志。尝试先登记再执行，结果只允许追加一次。"""
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3

from .manifest import digest, identify, require


def isolated(path):
    require(path.resolve() == path and not path.is_symlink(), "unexpected link in rehearsal")
    if path.is_file():
        require(path.stat().st_nlink == 1, "shared rehearsal file")
    return path


@contextmanager
def journal(root: Path, manifest, *, existing=False):
    path = isolated(root.absolute() / manifest["plan_id"])
    db = isolated(path/"attempts.sqlite")
    if existing:
        require(db.is_file(), "no rehearsal to resume")
    path.mkdir(parents=True, exist_ok=True)
    # 独立的 SQLite 写锁跨越多次日志提交，进程退出后系统自动释放。
    with closing(sqlite3.connect(isolated(path/"writer.sqlite"), timeout=0)) as lock:
        try:
            lock.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            raise ValueError("rehearsal busy or unavailable") from exc
        if not db.exists():
            require(not any(path.glob("exp-*")), "missing journal for existing workspaces")
        with closing(sqlite3.connect(db)) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA synchronous=FULL")
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
                require(not existing and not any(path.glob("exp-*")), "empty rehearsal journal")
                with conn:
                    conn.execute("BEGIN IMMEDIATE")
                    conn.execute("CREATE TABLE frozen (id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL)")
                    conn.execute("INSERT INTO frozen VALUES (1,?)", (json.dumps(manifest,sort_keys=True),))
                    conn.execute("""CREATE TABLE starts (
                        ordinal INTEGER PRIMARY KEY, sample TEXT NOT NULL, attempt INTEGER NOT NULL,
                        id TEXT UNIQUE NOT NULL, run TEXT UNIQUE NOT NULL, answer TEXT UNIQUE NOT NULL,
                        started TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(sample,attempt))""")
                    conn.execute("""CREATE TABLE outcomes (
                        id TEXT PRIMARY KEY REFERENCES starts(id), body TEXT NOT NULL, fp TEXT NOT NULL,
                        finished TEXT DEFAULT CURRENT_TIMESTAMP)""")
            require(conn.execute("SELECT body FROM frozen WHERE id=1").fetchone() ==
                    (json.dumps(manifest,sort_keys=True),), "frozen manifest drift")
            yield Journal(conn, path, manifest)


class Journal:
    def __init__(self, conn, path, manifest):
        self.conn, self.path, self.manifest = conn, path, manifest
        self.samples = {s["sample_id"]: s for s in manifest["samples"]}

    def start(self, sample, number):
        row = dict(sample, **identify(self.manifest["plan_id"], sample["sample_id"],
                                      sample["episode_id"], number))
        folder = isolated(self.path / row["run_id"])
        require(not folder.exists(), "attempt workspace already exists")
        with self.conn:
            self.conn.execute("INSERT INTO starts(sample,attempt,id,run,answer) VALUES (?,?,?,?,?)",
                              (row["sample_id"],number,row["attempt_id"],row["run_id"],row["answer_id"]))
        folder.mkdir()
        (folder/"work").mkdir()
        (folder/"session").mkdir()
        return row, folder

    def finish(self, row, outcome):
        key = row["attempt_id"]
        with self.conn:
            self.conn.execute("INSERT INTO outcomes(id,body,fp) VALUES (?,?,?)",
                              (key,json.dumps(outcome),digest("demo-result/v1",key,outcome)))

    def history(self):
        result = []
        latest = {}
        sql = """SELECT sample,attempt,s.id,run,answer,started,body,fp,finished
                 FROM starts s LEFT JOIN outcomes o ON s.id=o.id ORDER BY ordinal"""
        for key,n,aid,run,answer,start,body,fp,end in self.conn.execute(sql):
            require(key in self.samples, "unknown sample in journal")
            sample = self.samples[key]
            prev = latest.get(key)
            require(n == (prev["attempt"]+1 if prev else 1) and
                    (not prev or prev["status"] != "ok"), "invalid retry history")
            ids = identify(self.manifest["plan_id"],key,sample["episode_id"],n)
            require((aid,run,answer)==(ids["attempt_id"],ids["run_id"],ids["answer_id"]),
                    "attempt identity drift")
            outcome = {"status":"interrupted"}
            if body is not None:
                outcome = json.loads(body)
                require(fp == digest("demo-result/v1",aid,outcome) and
                        outcome.get("status") in ("ok","failed"), "invalid outcome")
                folder = isolated(self.path/run)
                for name in ("work","session"):
                    require(isolated(folder/name).is_dir(), "missing workspace")
            row = dict(sample, **ids, started=start, finished=end, outcome=outcome,
                       status=outcome["status"])
            latest[key] = row
            result.append(row)
        return result, latest
