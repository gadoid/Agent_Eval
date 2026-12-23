"""ec-0401 单对诊断。默认只做副本预检。生产评测库和原始 Skill 只读。"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from copy import deepcopy

import yaml

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "25-execution"), str(HERE.parent / "24-case")]
import rehearse as m3
from trace_case import index_cases
from reference import compile_source, read_yaml, digest, identity, select, require
from scoring import items

ROOT = HERE.parents[1]
PROFILE = ROOT / "runner/profile.sparkseed.yaml"
AUTH_PROFILE = ROOT / "runner/profile.sparkseed-rc5.yaml"
SCOPE = HERE / "scope.yaml"
BINARY = "D:/sparkseed/sparkseed-test.exe"
CLI = "D:/sparkseed/resources/app.asar/dsh/node_modules/@deepseek-ai/dsh-desktop-host/lib/cli.js"
HOST = [BINARY, "--expose-internals", CLI]
ARCHIVE = ROOT / "archive/experiments/m5-ec0401-rc5-pair01-v2"
ORIGINAL = ARCHIVE.with_name("m5-ec0401-rc5-pair01")
EVAL_AUTH = ARCHIVE.with_name("m5-ec0401-rc5-pair01-v3")
RECOVERY = ARCHIVE.with_name("m5-ec0401-rc5-pair01-v4")
FLASH = ARCHIVE.with_name("m5-ec0401-rc5-deepseek-v4-flash-pair01")
FLASH_MODEL = "deepseek-v4-flash"


def read(path):
    return json.loads(path.read_bytes())


def save(path, obj):
    with path.open("x", encoding="utf8") as stream:
        json.dump(obj, stream, ensure_ascii=False, indent=2)


def sources(profile):
    roots = [Path(root) for root in profile["skills_roots"]]
    require(roots == [ROOT / ".eval-skills" / f"sparkseed-{name}" for name in ("trade", "lvyue")],
            "unexpected roots")
    inventory = read_yaml(Path(profile["skills_inventory"]))
    expected = {Path(s["root"]).name + "/" + s["file"]: s["sha256"] for s in inventory["skills"]}
    files = {}
    for root in roots:
        require(root.resolve() == root, "linked root")
        for f in root.iterdir():
            require(f.is_file() and f.resolve() == f, "unexpected file")
            files[root.name + "/" + f.name] = f.read_bytes()
    require(len(files) == len(expected) == 39 and {k:digest(b) for k,b in files.items()} == expected,
            "inventory drift")
    return files


def scope_check(scope, row, data):
    require(scope["review"] == "confirmed" and row["uid"] == scope["uid"] == "ec-0401#0"
            and row["evalset_version"] == scope["evalset"]
            and identity("case/v1", row) == scope["case_fp"], "case drift or missing approval")
    require(scope["origin"] == "sparkseed-lvyue/lvyue-ticket-settlement.md"
            and digest(data) == scope["sha256"], "source drift")
    op, = row["injections"]
    require(len(scope["ranges"]) == 6 and data.count(op["key"].encode()) == 6, "count drift")
    for start, end in scope["ranges"]:
        require(data[start:end] == op["key"].encode() and data[:start].count(b"\n") == 66, "range drift")


def experiment(scope, files, controls):
    ctx = m3.plan.inputs(True)
    uid = scope["uid"]
    row = ctx["cases"][uid]
    source = files[scope["origin"]]
    scope_check(scope, row, source)
    index_cases({uid:row})
    config = ctx["config"]
    config["targets"] = [t for t in config["targets"] if t["uid"] == uid]
    config["runtime"]["trials"] = 1
    config["factor"]["groups"].pop("C")
    config["factor"]["contrasts"] = ["B-A"]
    data = ctx["data"]
    data["bindings"] = [b for b in data["bindings"] if b["id"] == scope["binding"]]
    binding, = data["bindings"]
    binding["review"] = "confirmed"
    data["components"] = [c for c in data["components"] if c["id"] == binding["component"]]
    data["information"] = [i for i in data["information"] if i["id"] == binding["information"]]
    ctx["files"] = {scope["origin"]:source}
    ctx["lock"] = compile_source(data, ctx["files"])
    pos = select(ctx["lock"], data, ctx["files"], [scope["binding"]])
    require([[p["start"],p["end"]] for p in pos] == scope["ranges"], "approval mismatch")
    ctx["controls"] = controls
    ctx["capabilities"] = config["runtime"]["required"]
    preview = m3.plan.compile_plan(**ctx)
    task, = preview["tasks"]
    block, = preview["blocks"]
    require(not preview["issues"] and not task["blocked"] and preview["preview_count"] == 2,
            "incomplete design")
    op, = row["injections"]
    edits = [dict(position=p["id"], file=scope["origin"], start=p["start"], end=p["end"],
                  old=op["key"], new=op["value"]) for p in pos]
    return row, task, block, edits, preview


def call(args, env, cwd=ROOT):
    result = subprocess.run(args, cwd=cwd, capture_output=True, env=env,
                            creationflags=subprocess.CREATE_NO_WINDOW, timeout=60)
    if result.returncode:
        raise RuntimeError(f"local check failed: {Path(args[0]).name} ({result.returncode})")
    return result.stdout.decode("utf8").strip()


def config(env, patch=None):
    args = HOST + ["--profile", "evalmin"]
    if patch:
        args.extend(["--patch", str(patch)])
    return yaml.load(call(args + ["--dump-config"], env), Loader=yaml.BaseLoader)


def entry(tree, name):
    item, = [x for x in tree if x["id"] == name]
    require(item.get("disabled") != "true", "disabled plugin " + name)
    return item["config"]


def audit_copy(folder, workspace, original, edits, env, expected_model):
    meta = read(folder / "copy.json")
    dirs = [folder / "skills" / str(i) for i in range(2)]
    require([Path(d) for d in meta["dirs"]] == dirs, "unexpected directories")
    actual = {}
    for d, label in zip(dirs, ("sparkseed-trade", "sparkseed-lvyue")):
        require(d.resolve() == d, "linked copy")
        for f in d.iterdir():
            require(f.resolve() == f and f.is_file() and f.stat().st_nlink == 1, "shared copy")
            actual[label+"/"+f.name] = f.read_bytes()
    evidence = m3.audit(original, actual, edits)
    require([x["found"] for x in meta["applied"]] == ([6] if edits else []), "injection count")
    tree = config(env, folder / "overlay.patch.yml")
    skill = entry(tree, "skill-filesystem")
    require(skill["includeDefaultRoots"] == "false" and skill["customSkillDirs"] == meta["dirs"]
            and not skill.get("bundledSkillDir"), "unexpected overlay")
    require(Path(entry(tree,"session-persistence-jsonl")["root"]) == folder / "session",
            "session path")
    model = entry(tree, "agent-default-model")
    require((model["model"],model["reasoningEffort"],model["provider"]) ==
            (expected_model,"high","deepseek-account"), "model mismatch")
    check = json.loads(call(HOST[:2]+[str(HERE/"provider.mjs"), str(workspace), *meta["dirs"]], env))
    require(check == dict(count=39,roots=2,before=6-len(edits),after=len(edits)), "provider mismatch")
    normalized = deepcopy(tree)
    prompt = entry(normalized, "system-prompt")
    require(prompt["personaSuffix"] == f"Your working directory is {workspace}.", "cwd mismatch")
    prompt["personaSuffix"] = "Your working directory is {{cwd}}."
    require(prompt == entry(config(env),"system-prompt"), "persona drift")
    entry(normalized, "session-persistence-jsonl")["root"] = "<session>"
    entry(normalized, "skill-filesystem")["customSkillDirs"] = ["<trade>","<lvyue>"]
    actual_fp = identity("composed/v1",normalized)
    # 实际模型已计入 auth_config_fp。还原基准值后检查其他字段是否完全一致。
    entry(normalized,"agent-default-model")["model"] = "glm-5.3-flash"
    desktop = read(folder/"spec.json").get("accountSource") == "desktop"
    for plugin in ("credentials","authorization","deepseek-account"):
        service, = [x for x in normalized if x["id"] == plugin]
        require(service.get("disabled") == "false", "inactive account component")
        if desktop and plugin == "credentials":
            require(service.pop("config") == {"dshHome":str(Path.home()/".sparkseed")},
                    "wrong account home")
        # 还原旧版禁用标记，只用于核对除此以外的设置；实际配置另存指纹。
        service["disabled"] = "true"
    return dict(tree_fp=meta["sha256"], config_fp=identity("composed/v1",normalized), auth_config_fp=actual_fp,
                provider=check, evidence=evidence)


def check_transition(previous, current, *, desktop=False, live=True):
    require(previous["diagnostic_id"] == identity("single-pair/v1",
            {k:v for k,v in previous.items() if k!="diagnostic_id"}), "previous receipt drift")
    require(current["diagnostic_id"] == identity("single-pair/v1",
            {k:v for k,v in current.items() if k!="diagnostic_id"}), "new receipt drift")
    baseline = deepcopy(current)
    baseline.pop("diagnostic_id")
    require(baseline.pop("account_source", "evaluation") == ("desktop" if desktop else "evaluation"),
            "account scope drift")
    require(baseline.pop("auth_profile_fp") == digest(AUTH_PROFILE.read_bytes()), "auth profile drift")
    fps = {g.pop("auth_config_fp") for g in baseline["checks"].values()}
    require(len(fps)==1 and all(fps), "inconsistent account settings")
    # 预检也核对实跑基准，唯一可不同的执行标志为 live。
    require(previous["live"] is True and current["live"] is live, "execution mode drift")
    baseline["live"] = previous["live"]
    require(baseline == {k:v for k,v in previous.items() if k!="diagnostic_id"}, "diagnostic controls drift")


def check_recovery():
    for parent, marker in ((ORIGINAL, "unknown prompt variable"), (ARCHIVE, "ACCOUNT_SIGN_IN_REQUIRED")):
        prior = read(parent/"B/record.json")
        require(prior["status"] == "error" and marker in prior["error"] and
                prior["usage"]["tokens"]["total"] == 0 and not prior["final_output"]
                and not (parent/"A/started").exists(), "not an unserved startup failure")
    require(not RECOVERY.exists(), "recovery already attempted")
    prior = read(EVAL_AUTH/"B/record.json")
    require(prior.get("error_code") == "account-sign-in-required" and not prior["final_output"]
            and prior["usage"]["tokens"]["total"] == 0 and not (EVAL_AUTH/"A/started").exists(),
            "unexpected prior account outcome")
    check_transition(read(ARCHIVE/"plan.json"), read(EVAL_AUTH/"plan.json"))


def check_flash(plan, files, *, live=True):
    old = read(RECOVERY/"plan.json")
    check_transition(read(ARCHIVE/"plan.json"), old, desktop=True)
    scope = deepcopy(old["scope"])
    scope["runtime"]["model"] = FLASH_MODEL
    controls = dict(old["controls"], model=FLASH_MODEL)
    _,task,block,_,preview = experiment(scope, files, controls)
    require(block["pair_id"] != old["pair"]["pair_id"] and
            [s["group"] for s in block["samples"]] == ["B","A"], "wrong Flash pair")
    expected = dict(old, scope=scope, controls=controls, task=task, pair=block,
                    preview_id=preview["plan_id"], live=live)
    for g in "AB":
        fp = plan["checks"][g]["auth_config_fp"]
        require(fp and fp == plan["checks"]["A"]["auth_config_fp"] and
                fp != old["checks"][g]["auth_config_fp"], "wrong Flash overlay")
        expected["checks"][g]["auth_config_fp"] = fp
    expected.pop("diagnostic_id")
    expected["diagnostic_id"] = identity("single-pair/v1",expected)
    require(plan == expected, "Flash controls drift")


def check_flash_start():
    require(not FLASH.exists(), "Flash pair already attempted")
    b = read(RECOVERY/"B/record.json")
    require(b["status"]=="error" and not b["final_output"] and b["usage"]["tokens"]["total"]==0
            and not (RECOVERY/"A/started").exists() and not (RECOVERY/"A/record.json").exists(),
            "unexpected GLM outcome")
    code = json.loads(call(["node",str(HERE/"diagnose.mjs"),str(RECOVERY/"B")],os.environ))
    require(code["errorCode"]=="account-quota", "GLM quota evidence missing")


def run(live=False, desktop=False, flash=False):
    if flash:
        desktop = True
        if live:
            check_flash_start()
    profile, scope = read_yaml(PROFILE), read_yaml(SCOPE)
    auth = read_yaml(AUTH_PROFILE)
    require(auth["dsh"].pop("auth") == "sparkseed-account" and
            auth["dsh"].pop("bin") == " ".join(HOST), "auth mode mismatch")
    auth["id"], auth["dsh"]["bin"] = profile["id"], profile["dsh"]["bin"]
    require(auth == profile, "unexpected runtime difference")
    runtime = scope["runtime"]
    require(runtime == dict(version="0.2.2-rc.5",model="glm-5.3-flash",effort="high",trials=1),
            "wrong runtime")
    env = dict(os.environ, DSH_HOME=profile["dsh"]["home"], ELECTRON_RUN_AS_NODE="1")
    env.pop("DSH_BUNDLED_SKILL_DIR",None)
    require(call(HOST + ["--version"], env) == runtime["version"], "runtime drift")
    files = sources(profile)
    tree = config(env)
    require(entry(tree,"system-prompt")["personaSuffix"] == "Your working directory is {{cwd}}.",
            "unexpected evalmin template")
    controls = dict(model=runtime["model"], provider="deepseek-account", effort="high",
                    persona="evalmin", plugins=identity("evalmin/v1", tree, runtime, digest(PROFILE.read_bytes())),
                    routing=identity("routing/v1", profile["routing"]),
                    tools=identity("configured/v1",tree, {k:digest(v) for k,v in files.items()}),
                    method="natural-live-isolated", judge="manual-diagnostic",
                    chain="second-turn-X1-C1-C2", rules=digest(Path(items.__file__).read_bytes()))
    if flash:
        # plugins 记录基础 evalmin 配置，模型覆盖单独由 model 和实际合并配置锁定。
        runtime["model"] = controls["model"] = FLASH_MODEL
    row, task, block, edits, preview = experiment(scope, files, controls)
    def audit(folder, workspace, group):
        return audit_copy(folder,workspace,files,edits if group=="B" else [],env,runtime["model"])
    with tempfile.TemporaryDirectory(prefix="m5-check-") as tmp:
        if live:
            require(desktop, "only the scoped pair can be sent")
            if not flash:
                check_recovery()
        out = (FLASH if flash else RECOVERY) if live else Path(tmp).resolve()
        if live:
            out.mkdir(parents=True,exist_ok=False)
        report = dict(kind="SinglePairDiagnostic",live=live,task=task,pair=block,scope=scope,
                      preview_id=preview["plan_id"], controls=controls,checks={})
        if desktop:
            report["account_source"] = "desktop"
        paths = {}
        for i,s in enumerate(block["samples"]):
            group = s["group"]
            folder = out / group
            folder.mkdir()
            workspace = Path(tempfile.mkdtemp(dir=tmp,prefix="isolated-")).resolve()
            paths[group] = (folder,workspace)
            effective = deepcopy(row)
            if group == "A":
                effective["injections"] = []
            require(items.qkey_of(effective) == task["groups"][group]["qkey"]
                    and items.standard_fp_of(effective) == task["standard_fp"], "case mismatch")
            save(folder / "spec.json",dict(group=group, workspace=str(workspace), bin=" ".join(HOST),
                 accountSource="desktop" if desktop else "evaluation",
                 model=runtime["model"],effort="high",run_id=out.name+"-"+group,row=effective))
            call(["node",str(HERE/"episode.mjs"),"prepare",str(folder)],env)
            check = audit(folder,workspace,group)
            report["checks"][group] = check
            print(group,check["provider"],check["tree_fp"][:12],check["config_fp"][:12],flush=True)
        require(report["checks"]["A"]["auth_config_fp"] == report["checks"]["B"]["auth_config_fp"]
                and sources(profile) == files, "controls drift")
        report["auth_profile_fp"] = digest(AUTH_PROFILE.read_bytes())
        report["diagnostic_id"] = identity("single-pair/v1",report)
        if flash:
            check_flash(report,files,live=live)
        else:
            check_transition(read(ARCHIVE/"plan.json"), report, desktop=desktop, live=live)
        save(out/"plan.json",report)
        if not live:
            return report
        for group,(folder,workspace) in paths.items():
            require(audit(folder,workspace,group)
                    == report["checks"][group] and sources(profile)==files, "preflight drift")
            subprocess.run(["node",str(HERE/"episode.mjs"),"send",str(folder)],env=env,
                           cwd=ROOT,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
            record = read(folder/"record.json")
            require(record["status"]=="ok" and len(record["turns"])==2,
                    f'{group}: episode failed ({record.get("error_code","unknown")})')
            require(audit(folder,workspace,group)
                    == report["checks"][group] and sources(profile)==files,"postflight drift")
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--desktop-once", action="store_true", help="原 GLM 试跑，不重复执行")
    modes.add_argument("--flash-check", action="store_true", help="仅核对 DeepSeek 配置和副本")
    modes.add_argument("--flash-once", action="store_true", help="本次授权的 DeepSeek 单对试跑，不重复执行")
    args = parser.parse_args()
    run(live=args.desktop_once or args.flash_once, desktop=args.desktop_once,
        flash=args.flash_check or args.flash_once)
