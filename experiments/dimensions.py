"""Independent diagnostic dimensions. No execution, scoring or analysis clients."""
from copy import deepcopy
from hashlib import sha256
import json
import re


def check(condition, message):
    if not condition:
        raise ValueError(message)


def fingerprint(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",",":"), allow_nan=False)
    return sha256(raw.encode()).hexdigest()


def unique_keys(items):
    result = {}
    for key,value in items:
        check(key not in result, f"duplicate key {key}")
        result[key] = value
    return result


def read_json(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique_keys)


def text(value):
    return isinstance(value,str) and value.strip()==value and bool(value)


def identifier(value):
    return text(value) and re.fullmatch("[a-z][a-z0-9-]*",value)


def compose(catalog, profile):
    check(isinstance(catalog,dict) and set(catalog)=={"dimensions","profiles"}
          and isinstance(catalog["dimensions"],list) and isinstance(catalog["profiles"],dict),
          "invalid catalog")
    registry = {}
    for d in catalog["dimensions"]:
        check(isinstance(d,dict) and set(d)=={"id","version","title","question","choices"}
              and identifier(d["id"]) and type(d["version"]) is int and d["version"]>0
              and text(d["title"]) and text(d["question"]), "invalid definition")
        key = f'{d["id"]}@{d["version"]}'
        choices = d["choices"]
        check(isinstance(choices,dict) and len(choices)>=2
              and all(identifier(k) and text(v) for k,v in choices.items())
              and len(set(choices.values()))==len(choices), "invalid choices")
        check(key not in registry, "duplicate dimension version")
        registry[key] = dict(key=key,title=d["title"],question=d["question"],
                             choices=[dict(code=k,label=v) for k,v in choices.items()])
    profiles = catalog["profiles"]
    check(profile in profiles, "unknown profile")
    for name,keys in profiles.items():
        check(text(name) and re.fullmatch("[a-z][a-z0-9-]*@[1-9][0-9]*",name)
              and isinstance(keys,list) and keys and all(text(k) and k in registry for k in keys),
              "invalid profile or unresolved dimension")
        check(len({k.split("@")[0] for k in keys})==len(keys)
              and len({registry[k]["title"] for k in keys})==len(keys), "ambiguous dimensions")
    selected = [registry[k] for k in profiles[profile]]
    return dict(profile=profile,dimensions=selected,revision=fingerprint([profile,selected]))


def bind(rubric, evidence, references):
    """Attach optional reference codes by immutable record ID and dimension key."""
    packet = deepcopy(evidence)
    cards = packet["cards"]
    check(cards and all(text(c["record"]) and text(c["answer"].strip()) for c in cards)
          and len({c["record"] for c in cards})==len(cards), "invalid records")
    check(set(references)<=set(c["record"] for c in cards), "unknown reference target")
    dimensions = rubric["dimensions"]
    packet["axes"] = [[d["title"],d["question"],[x["label"] for x in d["choices"]]]
                      for d in dimensions]
    for card in cards:
        labels = []
        for d in dimensions:
            code = references.get(card["record"],{}).get(d["key"])
            codes = [x["code"] for x in d["choices"]]
            check(code is None or code in codes, "invalid reference code")
            labels.append(None if code is None else codes.index(code))
        card["labels"] = labels
    packet.update(version="diagnostic-review@1",rubric=deepcopy(rubric))
    packet["packet_id"] = fingerprint(packet)
    return packet


def replay(packet, exported):
    """Recompute differences against the frozen references. Ignore no missing cells."""
    check(isinstance(exported,dict) and set(exported)=={"version","packet_id","reviews"}
          and exported["version"]==packet["version"]
          and exported["packet_id"]==packet["packet_id"]==
          fingerprint({k:v for k,v in packet.items() if k!="packet_id"}), "packet mismatch")
    rows = exported["reviews"]
    cards = {c["record"]:c for c in packet["cards"]}
    check(isinstance(rows,list) and len(rows)==len(cards), "missing reviews")
    dims = packet["rubric"]["dimensions"]
    comparisons = []
    for row in rows:
        check(isinstance(row,dict) and set(row)=={"record","values","note"}
              and text(row["record"]) and row["record"] in cards and text(row["note"]),
              "invalid review or repeated record")
        card = cards.pop(row["record"])
        values = row["values"]
        check(isinstance(values,dict) and set(values)=={d["key"] for d in dims}, "dimension mismatch")
        for i,d in enumerate(dims):
            value = values[d["key"]]
            codes = [x["code"] for x in d["choices"]]
            check(value in codes, "invalid choice")
            index = card["labels"][i]
            ref = None if index is None else codes[index]
            state = "unreferenced" if ref is None else "same" if value==ref else "different"
            comparisons.append(dict(record=row["record"],dimension=d["key"],value=value,
                                    reference=ref,state=state,note=row["note"]))
    return comparisons
