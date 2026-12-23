from copy import deepcopy
import json

import pytest

from experiments import calibration97 as app
from experiments.dimensions import bind, compose, read_json, replay


def catalog():
    return read_json(app.CATALOG)


def test_legacy_lock_and_composition():
    data = catalog()
    full = compose(data,"full@1")
    assert full["revision"]==app.LEGACY_REVISION
    data["dimensions"].reverse()
    assert compose(data,"full@1")==full
    data["dimensions"][0]["question"]+="?"
    assert compose(data,"full@1")==full
    data["profiles"]["full@1"].reverse()
    assert compose(data,"full@1")["revision"]!=full["revision"]


@pytest.mark.parametrize("change",["duplicate","ambiguous","unknown","boolean","choice","empty"])
def test_bad_catalog(change):
    data = catalog()
    dim = data["dimensions"][0]
    keys = data["profiles"]["full@1"]
    if change=="duplicate":
        data["dimensions"].append(dim)
    elif change=="ambiguous":
        data["dimensions"].append(dict(dim,version=2))
        keys.append("customer-deadline@2")
    elif change=="unknown":
        keys.append("not-defined@1")
    elif change=="boolean":
        dim["version"]=True
    elif change=="choice":
        dim["choices"]["unknown"]=dim["choices"]["correct"]
    else:
        keys.clear()
    with pytest.raises(ValueError):
        compose(data,"full@1")


def test_duplicate_json(tmp_path):
    path = tmp_path/"example.json"
    path.write_text('{"x":1,"x":2}')
    with pytest.raises(ValueError,match="duplicate"):
        read_json(path)


def fixture():
    rub = compose(catalog(),"customer@1")
    evidence = {"cards":[dict(record=k,answer="sample") for k in ("one","two")]}
    packet = bind(rub,evidence,{"one":{"customer-deadline@1":"correct"}})
    rows = [dict(record=k,note="checked",values={"customer-deadline@1":"unknown"}) for k in ("two","one")]
    return packet,dict(version=packet["version"],packet_id=packet["packet_id"],reviews=rows)


def test_replay():
    p,export = fixture()
    assert [x["state"] for x in replay(p,export)]==["unreferenced","different"]
    export["reviews"][1]["values"]["customer-deadline@1"]="correct"
    assert replay(p,export)[1]["state"]=="same"
    p["cards"][0]["answer"]+="!"
    with pytest.raises(ValueError,match="packet mismatch"):
        replay(p,export)


@pytest.mark.parametrize("change",["missing","duplicate","axis","choice","note","reference","version"])
def test_reject_invalid_export(change):
    p,export = fixture()
    row = export["reviews"][0]
    if change=="missing":
        export["reviews"].pop()
    elif change=="duplicate":
        row["record"]="one"
    elif change=="axis":
        row["values"]={}
    elif change=="choice":
        row["values"]["customer-deadline@1"]="bad"
    elif change=="note":
        row["note"]=" "
    elif change=="reference":
        row["reference"]="forged"
    else:
        export["version"]="future"
    with pytest.raises(ValueError):
        replay(p,export)


@pytest.mark.skipif(not app.original.ARCHIVE.exists(),reason="local M9.5 evidence")
def test_m96_adapter(tmp_path):
    old = app.original.packet()
    full = app.packet()
    assert full["axes"]==old["axes"] and full["cards"]==old["cards"]
    assert [c["labels"] for c in app.packet("reasoning@1")["cards"]]==[[0,0],[1,2]]
    assert all(c["labels"]==[None,None] and c["prompt"] for c in app.packet("behavior@1")["cards"])
    data = catalog()
    path = tmp_path/"custom.json"
    dim = deepcopy(data["dimensions"][0])
    dim["question"]+="?"
    data["dimensions"][0]=dim
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError,match="new dimension version"):
        app.packet("customer@1",path)
    dim["version"]=2
    data["profiles"]={"customer@2":["customer-deadline@2"]}
    path.write_text(json.dumps(data))
    assert all(c["labels"]==[None] for c in app.packet("customer@2",path)["cards"])
