"""M1 只读参考模型。输入来自固定的样例或本地 21 号试点，不加载外部插件。"""
import argparse
import hashlib
import json
from copy import deepcopy
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SCHEMA = HERE / "source.schema.yaml"
VALIDATOR = Draft202012Validator(yaml.safe_load(SCHEMA.read_text(encoding="utf-8")))
IMPLEMENTATIONS = {
    "utf8-document": ("component", {"source.index", "source.locate"}),
    "catalog": ("component", {"source.index"}),
    "statement": ("information", {"information.describe"}),
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def identity(tag, *parts):
    return digest(json.dumps([tag, *parts], ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8"))


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read_yaml(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def bundle(**parts):
    return dict(apiVersion="agent-eval/v2alpha1", kind="SourceBundle",
                definitions=read_yaml(HERE / "registry.yaml"), **parts)


def examples():
    data = read_yaml(HERE / "examples.yaml")
    resources = {k: v.encode("utf-8") for k, v in data.pop("resources").items()}
    return bundle(**data), resources


def pilot():
    config = read_yaml(HERE.parent / "21-pilot" / "experiment.yaml")
    dist = ROOT / "evalset" / "dist" / f"evalset-{config['evalset']}.jsonl"
    with dist.open(encoding="utf-8") as stream:
        require(json.loads(next(stream))["snapshot"]["version"] == config["evalset"], "version")
        rows = [json.loads(line) for line in stream if line.strip()]
    cases = {r["uid"]: r for r in rows}
    require(len(cases) == len(rows), "duplicate uid")
    resources, components, info, bindings = {}, {}, [], []
    for t in config["targets"]:
        row = cases[t["uid"]]
        op, = row["injections"]
        name = op["file"]
        require(Path(name).name == name and name.endswith(".md"), "invalid origin")
        files = [ROOT / ".eval-skills" / root / name
                 for root in ("sparkseed-lvyue", "sparkseed-trade")]
        path, = [f for f in files if f.is_file()]
        origin = f"{path.parent.name}/{name}"
        resources[origin] = path.read_bytes()
        cid = f"skill.{path.stem}"
        components[cid] = dict(id=cid, revision=1, definition="skill@1.0.0", origin=origin)
        info.append(dict(id=t["information"], revision=1, definition="fact@1.0.0",
                         statement=op["key"], scope=row["title"], provenance=row["uid"]))
        bindings.append(dict(id=f"j1.{row['case_id']}", component=cid, node="document",
                             information=t["information"], review="candidate",
                             locator=dict(type="exact_utf8", match=op["key"],
                                          expected_count=t["expected_count"])))
    return bundle(components=list(components.values()), information=info,
                  bindings=bindings, relations=[]), resources


def index(rows, key=lambda x: x["id"]):
    result = {key(x): x for x in rows}
    require(len(result) == len(rows), "duplicate id")
    return result


def capabilities(definition, available):
    impl = IMPLEMENTATIONS.get(definition["implementation_ref"])
    if not impl or not set(definition["requires"]) <= available:
        return set()
    require(impl[0] == definition["schema_ref"], "implementation schema mismatch")
    return impl[1].intersection(definition["provides"])


def compile_source(data, resources):
    data = deepcopy(data)
    VALIDATOR.validate(data)
    require(data["kind"] == "SourceBundle", "expected source bundle")
    defs = index(data["definitions"], lambda d: (d["kind"], d["id"] + "@" + d["version"]))
    components = index(data["components"])
    information = index(data["information"])
    index(data["bindings"])
    index(data["relations"])
    inventory = {k: digest(v) for k, v in resources.items()}
    require(set(inventory) == {c["origin"] for c in components.values()}, "inventory mismatch")
    caps = {}
    for category, instances in (("component", components), ("information", information)):
        for item in instances.values():
            definition = defs.get((category.title() + "Definition", item["definition"]))
            require(definition and definition["schema_ref"] == category, "definition mismatch")
            caps[category, item["id"]] = capabilities(definition, {"bytes.read"})
    for rel in data["relations"]:
        require(rel["from"] in information and rel["to"] in information, "dangling relation")
    ordered = dict(data)
    for field in ("definitions", "components", "information", "bindings", "relations"):
        ordered[field] = sorted(data[field], key=lambda r: (r.get("kind", ""), r["id"], r.get("version", "")))
    impl = identity("implementation/v1", digest(Path(__file__).read_bytes()), digest(SCHEMA.read_bytes()))
    fp = identity("source/v1", ordered, inventory, impl)
    occurrences = []
    for b in ordered["bindings"]:
        cid, iid = b["component"], b["information"]
        require(cid in components and iid in information, "dangling binding")
        require("source.locate" in caps["component", cid] and
                "information.describe" in caps["information", iid], "missing capability")
        origin = components[cid]["origin"]
        text = resources[origin]
        text.decode("utf-8")
        match = b["locator"]["match"].encode("utf-8")
        start, count = text.find(match), 0
        while start >= 0:
            end = start + len(match)
            occurrences.append(dict(id=identity("occurrence/v1", fp, b["id"], origin, start, end),
                                    binding=b["id"], component=cid, information=iid,
                                    start=start, end=end, text_fp=digest(match),
                                    context_fp=digest(text[max(0, start-48):end+48])))
            count += 1
            start = text.find(match, start + 1)
        require(count == b["locator"]["expected_count"], f"count mismatch {b['id']} ({count})")
    snapshot = dict(ordered, kind="SourceSnapshot", inventory=inventory, source_fp=fp,
                    implementation_fp=impl, occurrences=occurrences)
    VALIDATOR.validate(snapshot)
    return snapshot


def lookup(snapshot, **filters):
    return [o for o in snapshot["occurrences"] if all(o[k] == v for k, v in filters.items())]


def discover(previous, current):
    """已声明资源的变化。清单范围之外的资源不能据此判定为已删除。"""
    def manifest(snapshot):
        definitions = index(snapshot["definitions"], lambda d: (d["kind"], d["id"] + "@" + d["version"]))
        return {c["id"]: (c, snapshot["inventory"][c["origin"]],
                          definitions["ComponentDefinition", c["definition"]],
                          snapshot["implementation_fp"])
                for c in snapshot["components"]}

    a, b = manifest(previous), manifest(current)
    return dict(added=sorted(b.keys() - a.keys()), removed=sorted(a.keys() - b.keys()),
                changed=sorted(k for k in a.keys() & b.keys() if a[k] != b[k]))


def select(snapshot, data, resources, binding_ids):
    """返回可供计划审查的位置。只核验绑定和位置，不授予真实写入能力。"""
    require(snapshot == compile_source(data, resources), "stale snapshot")
    bindings = index(snapshot["bindings"])
    require(binding_ids and len(set(binding_ids)) == len(binding_ids), "invalid selection")
    for bid in binding_ids:
        require(bid in bindings and bindings[bid]["review"] == "confirmed", "unreviewed binding")
    selected = [o for o in snapshot["occurrences"] if o["binding"] in binding_ids]
    origins = {c["id"]: c["origin"] for c in snapshot["components"]}
    ends = {}
    for o in sorted(selected, key=lambda r: r["start"]):
        origin = origins[o["component"]]
        require(o["start"] >= ends.get(origin, 0), "overlap")
        ends[origin] = o["end"]
    return selected


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--pilot", action="store_true")
    parser.add_argument("--information")
    parser.add_argument("--component")
    args = parser.parse_args()
    source, files = pilot() if args.pilot else examples()
    lock = compile_source(source, files)
    query = {k: v for k, v in vars(args).items() if k != "pilot" and v}
    print("source_fp", lock["source_fp"])
    print("components", len(lock["components"]), "information", len(lock["information"]),
          "occurrences", len(lock["occurrences"]))
    reviews = {b["id"]: b["review"] for b in lock["bindings"]}
    for row in lookup(lock, **query):
        print(row["component"], row["information"], row["start"], row["end"],
              reviews[row["binding"]], row["id"][:12])
