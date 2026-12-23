"""Read-only links between a frozen experiment, diagnostic dimensions and evidence."""
from copy import deepcopy

from .dimensions import check, compose, fingerprint, text


def compile_measurement(spec, manifest, catalog, *, factors, constants, evidence_keys):
    """Use the adapter's supported factor and source bindings. Never modify the manifest."""
    check(isinstance(spec,dict) and set(spec)=={"kind","revision","timing","plan_id","profile",
          "profile_fp","variable","constant","hypotheses"} and spec["kind"]=="ExperimentMeasurement"
          and type(spec["revision"]) is int and spec["revision"]>0
          and spec["timing"] in ("retrospective","planned"),"invalid measurement")
    check(manifest["kind"]=="ExperimentManifest" and manifest["executable"] is False
          and spec["plan_id"]==manifest["plan_id"] and
          fingerprint(["experiment-manifest/v1",{k:v for k,v in manifest.items() if k!="manifest_id"}])
          ==manifest["manifest_id"],"manifest mismatch")
    check(spec["variable"] in factors and spec["constant"] in constants and
          spec["constant"]["source_fp"]==manifest["source_fp"],"intervention mismatch")
    rubric = compose(catalog,spec["profile"])
    check(rubric["revision"]==spec["profile_fp"],"profile drift")
    axes = {d["key"]:d for d in rubric["dimensions"]}
    seen = set()
    check(isinstance(spec["hypotheses"],list),"invalid hypotheses")
    for h in spec["hypotheses"]:
        check(isinstance(h,dict) and set(h)=={"dimension","expect","behavior","evidence"}
              and text(h["behavior"]) and text(h["dimension"]) and h["dimension"] in axes
              and h["dimension"] not in seen,"invalid dimension link")
        seen.add(h["dimension"])
        check(h["expect"] in [c["code"] for c in axes[h["dimension"]]["choices"]],"unknown outcome")
        refs = h["evidence"]
        check(isinstance(refs,list) and refs and all(text(x) and x in evidence_keys for x in refs)
              and len(refs)==len(set(refs)),"invalid evidence links")
    check(seen==set(axes),"incomplete profile")
    targets = {s["answer_id"]:s["group"] for s in manifest["samples"]}
    check(targets and len(targets)==len(manifest["samples"]), "duplicate answer target")
    result = dict(kind="MeasurementPlan",executable=False,manifest_id=manifest["manifest_id"],targets=targets,
                  spec=deepcopy(spec),rubric=rubric)
    result["measurement_id"] = fingerprint(result)
    return result


def trace(plan, packet, evidence):
    """Return separate descriptive observations. Missing references are never failures."""
    check(fingerprint({k:v for k,v in plan.items() if k!="measurement_id"})==plan["measurement_id"]
          and fingerprint({k:v for k,v in packet.items() if k!="packet_id"})==packet["packet_id"]
          and plan["rubric"]==packet["rubric"],"plan or packet drift")
    cards = packet["cards"]
    check(len(cards)==len(evidence)==len(plan["targets"])
          and {c["record"] for c in cards}==set(evidence)
          and {evidence[c["record"]].get("answer_id"):c["group"] for c in cards}==plan["targets"],
          "answer mismatch")
    links = {h["dimension"]:h for h in plan["spec"]["hypotheses"]}
    rows = []
    for i,d in enumerate(plan["rubric"]["dimensions"]):
        link = links[d["key"]]
        cells = {}
        for c in cards:
            record = c["record"]
            refs = evidence[record]
            if "turn2.answer" in refs:
                check(refs["turn2.answer"]==c["answer"], "answer evidence drift")
            check(all(key in refs and refs[key] is not None for key in link["evidence"]),
                  "missing evidence")
            index = c["labels"][i]
            choice = None if index is None else d["choices"][index]
            cells[record] = dict(observed=choice,
                matches=None if choice is None else choice["code"]==link["expect"],
                evidence={k:deepcopy(refs[k]) for k in link["evidence"]})
        rows.append(dict(dimension=d["key"],title=d["title"],behavior=link["behavior"],
                         expected=next(x for x in d["choices"] if x["code"]==link["expect"]),
                         cells=cells))
    return rows
