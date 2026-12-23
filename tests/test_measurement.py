from hashlib import sha256

import pytest

from experiments import calibration98 as app
from experiments.dimensions import bind, fingerprint, read_json
from experiments.measurement import compile_measurement, trace


def sample():
    spec = read_json(app.SPEC)
    manifest = dict(kind="ExperimentManifest",executable=False,plan_id=spec["plan_id"],
                    source_fp=spec["constant"]["source_fp"],
                    samples=[dict(group="control",answer_id="a")])
    manifest["manifest_id"]=fingerprint(["experiment-manifest/v1",manifest])
    return spec,manifest


def compile_local(spec,manifest):
    allowed = read_json(app.SPEC)
    return compile_measurement(spec,manifest,read_json(app.review.CATALOG),
        factors=[allowed["variable"]],constants=[allowed["constant"]],evidence_keys=app.KEYS)


@pytest.mark.parametrize("change",["plan","manifest","profile","factor","constant","missing",
                                    "duplicate","outcome","unknown","dispatch"])
def test_invalid_link(change):
    s,m = sample()
    h = s["hypotheses"][0]
    if change=="plan":
        s["plan_id"]="other"
    elif change=="manifest":
        m["samples"][0]["answer_id"]="other"
    elif change=="profile":
        s["profile_fp"]="other"
    elif change=="factor":
        s["variable"]["component"]="skill"
    elif change=="constant":
        s["constant"]["information"]="instruction"
    elif change=="missing":
        s["hypotheses"].pop()
    elif change=="duplicate":
        s["hypotheses"].append(h)
    elif change=="outcome":
        h["expect"]="unsupported"
    elif change=="unknown":
        h["evidence"]=["invented"]
    else:
        s["execute"]=True
    with pytest.raises(ValueError):
        compile_local(s,m)


def test_missing_is_not_failure():
    s,m = sample()
    p = compile_local(s,m)
    data = bind(p["rubric"],dict(cards=[dict(group="control",record="r",answer="answer")]),{})
    refs = {"r":{"answer_id":"a","turn2.answer":"answer","skill.note":"note",
                 "turn2.skills":[],"skill.body":"body"}}
    rows = trace(p,data,refs)
    assert all(r["cells"]["r"]["matches"] is None for r in rows)
    refs["r"]["answer_id"]="other"
    with pytest.raises(ValueError,match="answer mismatch"):
        trace(p,data,refs)
    refs["r"]["answer_id"]="a"
    del refs["r"]["skill.note"]
    with pytest.raises(ValueError,match="missing evidence"):
        trace(p,data,refs)


@pytest.mark.skipif(not app.source.ARCHIVE.exists(),reason="local M9.5 evidence")
def test_archived_pair():
    db = app.source.ROOT/"archive/experiment-results"/app.source.PLAN/"scores.sqlite"
    before = sha256(db.read_bytes()).digest()
    s = read_json(app.SPEC)
    result = app.build(s)
    assert result==app.build(s)
    assert not result["executable"] and result["primary"]["item"]=="X1"
    assert result["report_id"]==app.source.REPORT
    for g,expected in (("control",[True,True,True]),("candidate",[True,False,False])):
        record = result["answers"][g]["record"]
        assert [r["cells"][record]["matches"] for r in result["rows"]]==expected
    assert sha256(db.read_bytes()).digest()==before
    s["timing"]="planned"
    with pytest.raises(ValueError):
        app.build(s)
    result["rows"][0]["behavior"]="<script>alert(1)</script>"
    assert "<script>" not in app.render(result)
