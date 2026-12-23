"""M9.7 Read-only adapter for the M9.5 evidence and M9.6 opinions."""
import argparse
import json
from pathlib import Path

from . import calibration96 as original
from .dimensions import bind, check, compose, read_json, replay

CATALOG = original.ROOT/"doc/39-dimensions/catalog.json"
OUTPUT = original.ROOT/"archive/calibration"
LEGACY_REVISION = "56686d278619c64611501b6004f87c36babc3eac84f84758c0d04def3fe6c3b2"


def packet(profile="full@1", catalog=CATALOG):
    data = original.packet()
    definitions = read_json(catalog)
    rubric = compose(definitions,profile)
    # M9.6 labels are positional. Resolve them once against the frozen titles,
    # questions and ordered choices, never against the newly selected positions.
    baseline = compose(read_json(CATALOG),"full@1")
    check(baseline["revision"]==LEGACY_REVISION, "legacy dimension mismatch")
    refs = {}
    for i,d in enumerate(baseline["dimensions"]):
        check(data["axes"][i]==[d["title"],d["question"],[c["label"] for c in d["choices"]]],
              "legacy criteria drift")
        for selected in rubric["dimensions"]:
            if selected["key"]==d["key"]:
                check(selected==d, "change requires a new dimension version")
        for card in data["cards"]:
            refs.setdefault(card["record"],{})[d["key"]] = d["choices"][card["labels"][i]]["code"]
    if any(d["key"].split("@")[0] in {"instruction-following","constraint-compliance"}
           for d in rubric["dimensions"]):
        for card in data["cards"]:
            raw = original.verified(original.ARCHIVE/card["group"]/"record.json",card["record"])
            card["prompt"] = json.loads(raw)["turns"][1]["input"]
    return bind(rubric,data,refs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog",type=Path,default=CATALOG)
    parser.add_argument("--profile",default="full@1")
    parser.add_argument("--replay",type=Path)
    args = parser.parse_args()
    data = packet(args.profile,args.catalog)
    if args.replay:
        rows = replay(data,read_json(args.replay))
        print(json.dumps(rows,ensure_ascii=False,indent=2))
        return
    OUTPUT.mkdir(exist_ok=True,parents=True)
    target = OUTPUT/f"m97-{args.profile}.html"
    target.write_text(original.render(data),encoding="utf8")
    print(target)


if __name__=="__main__":
    main()
