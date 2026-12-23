"""Offline behavioral checks for review_bundle.py and local_store.py; no network writes."""
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path

import review_bundle as r


@contextmanager
def test_directory():
    # ponytail: this Windows runtime denies mode-0700 TemporaryDirectory; explicit test root if needed.
    base = Path(os.environ.get("MATH_REVIEW_TEST_TMP", tempfile.gettempdir())).resolve()
    base.mkdir(parents=True, exist_ok=True)
    path = base / ("math-review-test-" + uuid.uuid4().hex)
    path.mkdir()
    try:
        yield path
    finally:
        need_path = path.resolve()
        assert need_path.parent == base and need_path.name.startswith("math-review-test-")
        shutil.rmtree(need_path)


def observation(day="2026-09-09", outcome="独立做对"):
    return {"attempt_at": day + "", "outcome": outcome,
            "no_hints": outcome != "提示后做对", "key_steps_complete": outcome == "独立做对",
            "verified": True, "evidence": "独立写出导数零点并完成区间符号表。" if outcome == "独立做对" else "已核对本次草稿中的实际过程。"}


def diagnosis():
    return {"错误类型": "方向正确但中途卡住", "深层错因": ["条件—方法映射"],
            "核心诊断": "求出导数后没有立即画符号表。",
            "错因机制指纹": "F1{机制族=控制关系未转为分区动作｜最早误判=求导后仍等待新公式｜决定性关系=导数零点划分区间｜缺失动作=画符号表｜失分后果=未得单调性}"}


def fixture():
    source = {"page_id": "source", "page_title": "导数应用", "question_label": "第 1 题", "url": "https://example.invalid/source"}
    q = {"key": "q1", "title": "导数应用第 1 题", "module": "高等数学", "chapter": "导数应用",
         "stem": "求函数的单调区间。", "feedback": "本次已独立完成。", "old_cause_change": "旧卡点本次未复发。",
         "next_action": "保留先找零点再分区的顺序。", "write": True, "source": source,
         "observation": observation(), "prior_attempts": [observation("2026-09-08")],
         "history_complete": True, "unresolved_causes": [], "event": "new", "mastery": r.B,
         "recurrence": "有所改善但未稳定", "history": {"coverage_complete": True,
              "reason": "与原题完整历史比较，本次无原卡点。", "references": [source["url"]]}}
    key = r.stable_key(source)
    props = {"题目": q["title"], "题目标识": key, "模块": "高等数学", "章节": "导数应用", "题号": "第 1 题",
             "来源页": source["url"], **diagnosis(), "掌握等级": r.B, "重复状态": "仍在重复", "高价值题": True,
             "首次复盘": "2026-08-01", "最近复盘": "2026-09-08", "复盘次数": 3,
             "最近报告": "https://example.invalid/legacy-report", "用户额外属性": "保留"}
    snap = {"page_id": "row1", "url": "https://example.invalid/row1", "parent_id": "database",
            "title": q["title"], "properties": props, "body": "我的笔记：不能删除。\n\n### 早期复盘\n\n先找零点。"}
    batch = {"protocol": r.BUNDLE_PROTOCOL, "batch_id": "offline-test", "questions": [q], "summaries": [], "transfers": []}
    live = {"schema_signature": "schema-preserved", "database_page_id": "database", "rows": {key: [snap]}, "pages": {}, "readonly_page_ids": ["readonly-history"]}
    return batch, live, key


def summary():
    return {"page_id": "paper", "kind": "paper", "user_designated": True, "body": "### 考法\n\n第 1 题：从导数零点进入符号分析。",
            "coverage_note": "仅覆盖 2026 数学二第 1 题；其余未提供。", "source_refs": ["https://example.invalid/source"],
            "covered_questions": ["2026数学二-1"], "submitted_questions": ["2026数学二-1"], "personal_questions": ["2026数学二-1"], "complete_paper": False}


def readback(manifest, expected=True):
    targets = {}
    for op in manifest["operations"]:
        value = copy.deepcopy(op["expected"] if expected else op["before"])
        if value and value["page_id"] is None:
            value.update(page_id="new-row", url="https://example.invalid/new-row")
        targets[op["key"]] = [] if value is None else [value]
    return {"schema_signature": manifest["schema_signature"], "targets": targets, "mutation_page_ids": []}


def run():
    checks = []

    def reject(fn):
        try:
            fn()
        except (r.ValidationError, ValueError):
            return
        raise AssertionError("unsafe input was accepted")

    batch, live, key = fixture()
    q = batch["questions"][0]
    manifest = r.build_manifest(batch, live)
    op = manifest["operations"][0]
    assert op["expected"]["properties"]["掌握等级"] == r.A
    assert op["expected"]["properties"]["重复状态"] != r.NEW_VALIDATED
    assert op["expected"]["properties"]["复盘次数"] == 4
    assert op["expected"]["properties"]["最近报告"] == live["rows"][key][0]["properties"]["最近报告"]
    assert op["expected"]["body"].startswith(live["rows"][key][0]["body"])
    assert op["expected"]["properties"]["用户额外属性"] == "保留"
    assert "F1{" not in r.preview(manifest) and key not in r.preview(manifest)
    checks.append("no PDF/report; two-day A; legacy link, schema fields and user content preserved")

    for change in (lambda x: x.update(observation=observation(outcome="提示后做对")),
                   lambda x: x.update(observation=observation(outcome="蒙对")),
                   lambda x: x.update(history_complete=False),
                   lambda x: x.update(unresolved_causes=["尚未解决的另一个错因"]),
                   lambda x: x.update(prior_attempts=[{**observation(), "attempt_at": "2026-09-09"}])):
        changed = copy.deepcopy(q)
        change(changed)
        assert r.mastery(changed) != r.A
    gap = copy.deepcopy(batch)
    gap["questions"][0]["observation"] = observation(outcome="证据不足")
    reject(lambda: r.gate(gap))
    checks.append("hints/guess/same-day/incomplete history/remaining cause cannot manufacture A")

    failed = copy.deepcopy(batch)
    failed["questions"][0].update(observation=observation(outcome="做错"), mastery=r.C,
                                 diagnosis=diagnosis(), diagnosis_confirmed=True, recurrence="仍在重复")
    failed["questions"][0]["diagnosis"]["核心诊断"] = "旧因已消失，本次新错为忽略端点。"
    failed_live = copy.deepcopy(live)
    failed_live["rows"][key][0]["properties"]["掌握等级"] = r.A
    failure = r.build_manifest(failed, failed_live)["operations"][0]
    assert failure["property_patch"]["掌握等级"] == r.C
    assert "历史原诊断" in failure["entry"]
    assert "求出导数后没有立即画符号表" in failure["entry"]
    checks.append("A regresses after failure; new cause preserves historical diagnosis")

    corrected = copy.deepcopy(batch)
    corrected["questions"][0].update(event="correction", old_entry=op["entry"], prior_attempts=q["prior_attempts"] + [q["observation"]])
    current_live = copy.deepcopy(live)
    current_live["rows"][key] = [op["expected"]]
    corrected["questions"][0]["feedback"] = "补充说明，同一次作答。"
    correction = r.build_manifest(corrected, current_live)["operations"][0]
    assert correction["expected"]["properties"]["复盘次数"] == 4
    assert correction["expected"]["body"].count("### 作答记录｜2026-09-09") == 1
    assert correction["expected"]["properties"]["最近复盘"] == "2026-09-09"
    reject(lambda: r.build_manifest(batch, current_live))
    reject(lambda: r.replace_entry(op["expected"]["body"], op["entry"], op["entry"].splitlines()[0], key))
    checks.append("correction/retry do not add counts; partial section replacement rejected")
    retro = copy.deepcopy(batch)
    retro["questions"][0]["prior_attempts"].append(observation("2026-09-10", "做错"))
    reject(lambda: r.gate(retro))

    assert r.reconcile(manifest, readback(manifest))["mismatch_count"] == 0
    assert r.reconcile(manifest, readback(manifest, False))["retry"] == [key]
    partial = readback(manifest)
    partial["targets"][key][0]["body"] = live["rows"][key][0]["body"]
    assert r.reconcile(manifest, partial)["conflicts"] == [key]
    duplicate = readback(manifest)
    duplicate["targets"][key] *= 2
    assert r.reconcile(manifest, duplicate)["conflicts"] == [key]
    polluted = readback(manifest)
    polluted["mutation_page_ids"] = ["readonly-history"]
    reject(lambda: r.reconcile(manifest, polluted))
    mutated_manifest = copy.deepcopy(manifest)
    mutated_manifest["operations"][0]["property_patch"]["复盘次数"] = 99
    reject(lambda: r.preview(mutated_manifest))
    checks.append("full readback, duplicate query, partial writes, readonly targets and frozen manifest")

    new_batch, new_live, new_key = fixture()
    new_live["rows"][new_key] = []
    reject(lambda: r.build_manifest(new_batch, new_live))
    new_batch["questions"][0].update(observation=observation(outcome="卡住"), prior_attempts=[],
           diagnosis=diagnosis(), diagnosis_confirmed=True, mastery=r.D, recurrence=None)
    reject(lambda: r.build_manifest(new_batch, new_live))
    new_batch["questions"][0]["deep_dive"] = "#### 题眼\n\n导数零点把区间分成三段。"
    stuck_b = copy.deepcopy(new_batch)
    stuck_b["questions"][0]["mastery"] = r.B
    reject(lambda: r.gate(stuck_b))
    bad_heading = copy.deepcopy(new_batch)
    bad_heading["questions"][0]["deep_dive"] = "### 题眼\n\n越级标题。"
    reject(lambda: r.gate(bad_heading))
    new_manifest = r.build_manifest(new_batch, new_live)
    assert "**深讲**" in new_manifest["operations"][0]["entry"]
    assert new_manifest["operations"][0]["expected"]["properties"]["复盘次数"] == 1
    assert new_manifest["operations"][0]["expected"]["properties"]["重复状态"] is None
    assert r.reconcile(new_manifest, readback(new_manifest))["mismatch_count"] == 0
    checks.append("ordinary correct new question excluded; new mistake needs deep dive; stuck cannot be B")

    dup = copy.deepcopy(new_batch)
    rec = "\n\n**同因强化题**\n- <mention-page url=\"https://example.invalid/p/abc?pvs=204\"/>｜共同点：代回原方程｜B"
    dup["questions"][0]["deep_dive"] += rec
    second = copy.deepcopy(dup["questions"][0])
    second.update(key="q2", source={**second["source"], "question_label": "第 2 题"})
    second["deep_dive"] = second["deep_dive"].replace("abc?pvs=204", "abc")
    dup["questions"].append(second)
    reject(lambda: r.gate(dup))
    second["deep_dive"] = second["deep_dive"].replace("/p/abc", "/p/xyz")
    r.gate(dup)
    checks.append("same practice question cannot be recommended twice in one batch")

    local_batch = copy.deepcopy(batch)
    local_batch["questions"][0]["source"]["url"] = "sources/2024-math.md"
    local_batch["questions"][0]["history"]["references"] = ["sources/2024-math.md"]
    r.gate(local_batch)
    local_dup = copy.deepcopy(new_batch)
    local_dup["questions"][0]["deep_dive"] += "\n\n**同因强化题**\n- [题A](正文/错题/2023~4.md)｜共同点：代回原方程｜B"
    local_second = copy.deepcopy(local_dup["questions"][0])
    local_second.update(key="q2", source={**local_second["source"], "question_label": "第 2 题"})
    local_dup["questions"].append(local_second)
    reject(lambda: r.gate(local_dup))
    checks.append("local path source.url accepted and duplicate local practice links rejected")

    transfer_batch, transfer_live, target = fixture()
    transfer_batch["questions"][0]["write"] = False
    transfer_batch["questions"][0]["source"]["question_label"] = "第 2 题"
    transfer_batch["transfers"] = [{"target_key": target, "question_key": "q1", "verified_at": "2026-09-09",
        "target_history_complete": True, "target_latest_attempt_at": "2026-09-08", "tracked_mechanisms": ["符号表", "端点"], "verified_mechanisms": ["符号表"],
        "remaining_mechanisms": ["端点"], "old_evidence": "原题作答停在导数式。", "relation_action": "零点决定符号分区，必须画表。",
        "new_evidence": "新题独立完成符号表。", "feedback": "符号分区已验证，端点仍待验证。"}]
    partial_transfer = r.build_manifest(transfer_batch, transfer_live)["operations"][0]
    assert not partial_transfer["property_patch"]
    full = copy.deepcopy(transfer_batch)
    full["transfers"][0].update(verified_mechanisms=["符号表", "端点"], remaining_mechanisms=[], feedback="两项机制均通过新题验证。")
    transfer = r.build_manifest(full, transfer_live)["operations"][0]
    assert transfer["property_patch"] == {"重复状态": r.NEW_VALIDATED, "掌握等级": r.A}
    for field in ("首次复盘", "最近复盘", "复盘次数", "核心诊断", "错因机制指纹"):
        assert transfer["expected"]["properties"][field] == transfer["before"]["properties"][field]
    same_question = copy.deepcopy(full)
    same_question["questions"][0]["source"]["question_label"] = "第 1 题"
    reject(lambda: r.gate(same_question))
    bad_partition = copy.deepcopy(full)
    bad_partition["transfers"][0]["verified_mechanisms"] = ["符号表"]
    reject(lambda: r.gate(bad_partition))
    stale = copy.deepcopy(full)
    stale["transfers"][0]["target_latest_attempt_at"] = "2026-09-10"
    reject(lambda: r.gate(stale))
    combined = copy.deepcopy(full)
    combined["questions"].append(copy.deepcopy(q))
    combined["questions"][-1]["key"] = "current-old"
    combined["transfers"][0]["target_latest_attempt_at"] = "2026-09-09"
    combined["questions"][0]["observation"]["attempt_at"] = "2026-09-09"
    combined_manifest = r.build_manifest(combined, transfer_live)
    assert len(combined_manifest["operations"]) == 1
    assert combined_manifest["operations"][0]["expected"]["properties"]["复盘次数"] == 4
    checks.append("partial/full transfer, all-mechanism accounting, distinct identity and unchanged old counts/dates")

    sb, sl, sk = fixture()
    sb["questions"] = []
    sb["summaries"] = [summary()]
    sl["pages"]["paper"] = {"page_id": "paper", "title": "2026 数学二", "url": "https://example.invalid/paper", "parent_id": "root", "properties": {}, "body": "用户试卷和批注。"}
    sm = r.build_manifest(sb, sl)
    assert sm["operations"][0]["expected"]["body"].startswith("用户试卷和批注。")
    unsubmitted = copy.deepcopy(sb)
    unsubmitted["summaries"][0]["submitted_questions"] = []
    reject(lambda: r.gate(unsubmitted))
    falsely_complete = copy.deepcopy(sb)
    falsely_complete["summaries"][0].update(complete_paper=True, inventory_verified=True, expected_questions=["2026数学二-1", "2026数学二-2"])
    reject(lambda: r.gate(falsely_complete))
    sb["summaries"][0].update(old_entry=sm["operations"][0]["entry"], body="### 考法\n\n保留第 1 题，新补第 2 题。", covered_questions=["2026数学二-1", "2026数学二-2"])
    sl["pages"]["paper"] = sm["operations"][0]["expected"]
    merged = r.build_manifest(sb, sl)
    assert merged["operations"][0]["expected"]["body"].count("## 数学二真题归纳") == 1
    sb["summaries"][0].update(kind="cross_year", old_entry="", coverage_note="仅归纳已提供的 2025 与 2026 数学二题目。")
    assert "跨年归纳" in r.build_manifest(sb, sl)["operations"][0]["entry"]
    linked, linked_live, linked_key = fixture()
    linked["summaries"] = [summary()]
    linked_live["pages"]["paper"] = {"page_id": "paper", "title": "2026 数学二", "url": "https://example.invalid/paper", "parent_id": "root", "properties": {}, "body": "试卷原文"}
    linked["questions"][0]["summary_page_id"] = "paper"
    linked_manifest = r.build_manifest(linked, linked_live)
    assert linked_manifest["operations"][0]["property_patch"]["最近报告"] == "https://example.invalid/paper"
    mixed_actual = readback(linked_manifest)
    mixed_actual["targets"]["paper"] = [linked_live["pages"]["paper"]]
    assert r.reconcile(linked_manifest, mixed_actual)["retry"] == ["paper"]
    checks.append("summary-only, partial coverage, unsubmitted evidence, in-place additions and cross-year section")

    with test_directory() as tmp:
        path = Path(tmp) / "bundle.json"
        path.write_text(json.dumps(batch, ensure_ascii=False), encoding="utf-8")
        completed = subprocess.run([sys.executable, "-X", "utf8", str(Path(r.__file__)), "gate", str(path)], capture_output=True, text=True, encoding="utf-8")
        assert completed.returncode == 0, completed.stdout + completed.stderr
        invalid = copy.deepcopy(batch)
        invalid["questions"][0]["observation"]["attempt_at"] = "2026-02-30"
        path.write_text(json.dumps(invalid, ensure_ascii=False), encoding="utf-8")
        failed_cli = subprocess.run([sys.executable, "-X", "utf8", str(Path(r.__file__)), "gate", str(path)], capture_output=True, text=True, encoding="utf-8")
        assert failed_cli.returncode == 2 and "BLOCKED" in failed_cli.stdout
    checks.append("UTF-8 CLI acceptance and invalid-date failure")

    # Smoke-test pure-local store (local_store.py): save, BOM-free CSV, score, --check
    with test_directory() as tmp:
        store = tmp / "math-db"
        rows_file = tmp / "rows.json"
        ident = "2024-math2|第1题"
        rows_file.write_text(json.dumps([{
            "题目": "2024数二第1题",
            "题号": "第1题",
            "题目标识": ident,
            "模块": "高等数学",
            "章节": "极限",
            "错误类型": "条件、概念或计算错误",
            "掌握等级": r.C,
            "复盘次数": "1",
        }], ensure_ascii=False), encoding="utf-8")
        ls = Path(r.__file__).with_name("local_store.py")
        c1 = subprocess.run([sys.executable, "-B", "-X", "utf8", str(ls), "--store-dir", str(store), "--table", f"数学错题复盘记录={rows_file}"], capture_output=True, text=True, encoding="utf-8")
        assert c1.returncode == 0, c1.stdout + c1.stderr
        assert not (store / "数学错题复盘记录.csv").read_bytes().startswith(b"\xef\xbb\xbf")
        assert (store / "索引.md").exists() and (store / "manifest.json").exists()
        body_dir = store / "正文" / "错题"
        body_dir.mkdir(parents=True)
        (body_dir / "2024-math2~第1题.md").write_text("# 深讲\n\n测试正文。\n", encoding="utf-8")
        c2 = subprocess.run([sys.executable, "-B", "-X", "utf8", str(ls), "--store-dir", str(store), "--check"], capture_output=True, text=True, encoding="utf-8")
        assert c2.returncode == 0, c2.stdout + c2.stderr
        c3 = subprocess.run([sys.executable, "-B", "-X", "utf8", str(ls), "--store-dir", str(store), "--score", "2024", "118", "126", "2026-10-11", "--exam", "数学二", "--basis", "测试"], capture_output=True, text=True, encoding="utf-8")
        assert c3.returncode == 0 and (store / "真题估分.csv").exists(), c3.stdout + c3.stderr
        assert not (store / "真题估分.csv").read_bytes().startswith(b"\xef\xbb\xbf")
        # Same-year Math I and Math II scores must coexist without overwriting
        c4 = subprocess.run([sys.executable, "-B", "-X", "utf8", str(ls), "--store-dir", str(store), "--score", "2024", "105", "115", "2026-10-12", "--exam", "数学一", "--basis", "数一测试"], capture_output=True, text=True, encoding="utf-8")
        assert c4.returncode == 0, c4.stdout + c4.stderr
        score_txt = (store / "真题估分.csv").read_text(encoding="utf-8")
        assert "数学一" in score_txt and "数学二" in score_txt
    checks.append("pure-local store save, BOM-free CSV, dual-exam scores, and body check")

    # Math III probability module + exam-aware summary heading + empty-dir manifest save + idempotency
    prob_batch, prob_live, prob_key = fixture()
    prob_batch["exam"] = "数学三"
    prob_batch["questions"][0].update(
        module="概率统计",
        chapter="随机变量的数字特征",
        exam="数学三",
        stem="设随机变量 $X$ 服从参数为 $\\lambda$ 的泊松分布，求 $E(X^2)$。",
        observation=observation(outcome="做错"),
        prior_attempts=[],
        diagnosis=diagnosis(),
        diagnosis_confirmed=True,
        mastery=r.C,
        recurrence=None,
        deep_dive="#### 完整推导\n\n利用方差公式 $E(X^2)=D(X)+[E(X)]^2=\\lambda+\\lambda^2$。",
    )
    prob_live["rows"][prob_key] = []
    prob_summary = summary()
    prob_summary.update(exam="数学三", covered_questions=["2026数学三-1"], submitted_questions=["2026数学三-1"], personal_questions=["2026数学三-1"], coverage_note="仅覆盖 2026 数学三第 1 题。")
    prob_batch["summaries"] = [prob_summary]
    prob_live["pages"]["paper"] = {"page_id": "paper", "title": "2026 数学三", "url": "sources/2026-m3.md", "parent_id": "root", "properties": {}, "body": "试卷原页。"}
    prob_manifest = r.build_manifest(prob_batch, prob_live)
    assert prob_manifest["operations"][0]["property_patch"]["模块"] == "概率论与数理统计"
    assert prob_manifest["operations"][0]["property_patch"]["卷种"] == "数学三"
    assert "## 数学三真题归纳" in prob_manifest["operations"][1]["entry"]
    with test_directory() as tmp:
        mpath = tmp / "manifest.json"
        mpath.write_text(json.dumps(prob_manifest, ensure_ascii=False), encoding="utf-8")
        empty_store = tmp / "empty-math-db"
        (empty_store / "正文" / "报告").mkdir(parents=True)
        (empty_store / "正文" / "报告" / "paper.md").write_text("试卷原页。\n", encoding="utf-8")
        ls = Path(r.__file__).with_name("local_store.py")
        import hashlib
        hashed = f"source~第 1 题__{hashlib.sha256(prob_key.encode('utf-8')).hexdigest()[:8]}.md"
        m1 = subprocess.run([sys.executable, "-B", "-X", "utf8", str(ls), "--store-dir", str(empty_store), "--manifest", str(mpath)], capture_output=True, text=True, encoding="utf-8")
        assert m1.returncode == 0, m1.stdout + m1.stderr
        # Body, pure stem, report must ALL exist automatically under collision-free hashed filenames
        paper_hashed = f"paper__{hashlib.sha256('paper'.encode('utf-8')).hexdigest()[:8]}.md"
        assert (empty_store / "正文" / "错题" / hashed).is_file()
        assert (empty_store / "正文" / "题干" / hashed).is_file()
        assert "完整推导" not in (empty_store / "正文" / "题干" / hashed).read_text(encoding="utf-8")
        assert (empty_store / "正文" / "报告" / paper_hashed).is_file()
        # Re-apply manifest idempotently
        m2 = subprocess.run([sys.executable, "-B", "-X", "utf8", str(ls), "--store-dir", str(empty_store), "--manifest", str(mpath)], capture_output=True, text=True, encoding="utf-8")
        assert m2.returncode == 0 and "ALREADY APPLIED" in m2.stdout, m2.stdout + m2.stderr
        snap = json.loads((empty_store / "记录快照.json").read_text(encoding="utf-8"))
        assert len(snap["tables"][0]["rows"]) == 1
        assert snap["tables"][0]["rows"][0]["date:首次复盘:start"] == "2026-09-09"
        c_chk = subprocess.run([sys.executable, "-B", "-X", "utf8", str(ls), "--store-dir", str(empty_store), "--check"], capture_output=True, text=True, encoding="utf-8")
        assert c_chk.returncode == 0, c_chk.stdout + c_chk.stderr
    checks.append("Math III probability module, exam-aware summary heading, full --manifest save, pure stem isolation, and idempotency")

    # Issue #5.1: crash recovery when CSV replace or snapshot replace fails + post-crash edit conflict
    import hashlib as _h5
    import importlib.util as _ilu5
    from unittest.mock import patch as _patch5
    ls_path = Path(r.__file__).with_name("local_store.py")
    spec5 = _ilu5.spec_from_file_location("local_store_issue5", ls_path)
    ls_mod = _ilu5.module_from_spec(spec5)
    spec5.loader.exec_module(ls_mod)

    def _run_ls(store_dir, args):
        return subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(ls_path), "--store-dir", str(store_dir), *args],
            capture_output=True, text=True, encoding="utf-8",
        )

    for fail_target in ("数学错题复盘记录.csv", "记录快照.json"):
        with test_directory() as tmp:
            st = tmp / "crash-db"
            b1, l1, k1 = fixture()
            b1["questions"][0].update(
                observation=observation("2026-09-08", outcome="卡住"),
                prior_attempts=[],
                diagnosis=diagnosis(),
                diagnosis_confirmed=True,
                mastery=r.D,
                recurrence=None,
                deep_dive="#### 题眼\n先找零点。",
            )
            l1["rows"][k1] = []
            m1_obj = r.build_manifest(b1, l1)
            m1_p = tmp / "d1.json"
            m1_p.write_text(json.dumps(m1_obj, ensure_ascii=False), encoding="utf-8")
            res1 = _run_ls(st, ["--manifest", str(m1_p)])
            assert res1.returncode == 0, res1.stdout + res1.stderr

            live2_p = tmp / "live2.json"
            assert _run_ls(st, ["--export-live", str(live2_p)]).returncode == 0
            live2 = json.loads(live2_p.read_text(encoding="utf-8"))
            b2, _, _ = fixture()
            b2["batch_id"] = "day2"
            b2["questions"][0].update(
                observation=observation("2026-09-09", outcome="独立做对"),
                prior_attempts=[observation("2026-09-08", outcome="卡住")],
                mastery=r.B,
                recurrence="有所改善但未稳定",
                history={"coverage_complete": True, "reason": "次日独立完成。", "references": [b2["questions"][0]["source"]["url"]]},
            )
            m2_obj = r.build_manifest(b2, live2)
            m2_p = tmp / "d2.json"
            m2_p.write_text(json.dumps(m2_obj, ensure_ascii=False), encoding="utf-8")

            real_replace = ls_mod.os.replace
            def _fail_once(src, dst, _tgt=fail_target, _hit={"n": 0}):
                if Path(dst).name == _tgt and _hit["n"] == 0:
                    _hit["n"] += 1
                    raise OSError(f"simulated lock on {_tgt}")
                return real_replace(src, dst)

            try:
                with _patch5.object(ls_mod.os, "replace", side_effect=_fail_once):
                    ls_mod.apply_manifest(st, m2_p, "数学错题复盘记录")
                raise AssertionError("expected simulated replace failure")
            except OSError:
                pass
            # --check MUST fail before recovery!
            chk_fail = _run_ls(st, ["--check"])
            assert chk_fail.returncode != 0, f"--check falsely passed after {fail_target} failure"
            # Retry same manifest recovers cleanly
            rec = _run_ls(st, ["--manifest", str(m2_p)])
            assert rec.returncode == 0 and "MANIFEST RECOVERED" in rec.stdout, rec.stdout + rec.stderr
            chk_ok = _run_ls(st, ["--check"])
            assert chk_ok.returncode == 0, chk_ok.stdout + chk_ok.stderr
            csv_txt = (st / "数学错题复盘记录.csv").read_text(encoding="utf-8")
            assert "B｜基本掌握但不稳定" in csv_txt and "2026-09-09" in csv_txt
            assert not (st / ".manifest-pending.json").exists()

            # Test post-crash manual edit conflict preserves user edit
            if fail_target == "记录快照.json":
                st2 = tmp / "crash-edit-db"
                assert _run_ls(st2, ["--manifest", str(m1_p)]).returncode == 0
                l2b_p = tmp / "live2b.json"
                assert _run_ls(st2, ["--export-live", str(l2b_p)]).returncode == 0
                m2b_p = tmp / "d2b.json"
                m2b_p.write_text(json.dumps(r.build_manifest(b2, json.loads(l2b_p.read_text(encoding="utf-8"))), ensure_ascii=False), encoding="utf-8")
                try:
                    with _patch5.object(ls_mod.os, "replace", side_effect=lambda s, d, _h={"n": 0}: (_h.__setitem__("n", 1), (_ for _ in ()).throw(OSError("snap fail")))[1] if Path(d).name == "记录快照.json" and _h["n"] == 0 else real_replace(s, d)):
                        ls_mod.apply_manifest(st2, m2b_p, "数学错题复盘记录")
                except OSError:
                    pass
                b_file = next((st2 / "正文" / "错题").glob("*.md"))
                b_file.write_text(b_file.read_text(encoding="utf-8") + "\n手写保留备注。\n", encoding="utf-8")
                rec_conf = _run_ls(st2, ["--manifest", str(m2b_p)])
                assert rec_conf.returncode == 2 and "手写保留备注" in b_file.read_text(encoding="utf-8"), rec_conf.stdout + rec_conf.stderr
    checks.append("Issue #5.1: crash recovery after CSV/snapshot replace failure, --check detects inconsistency, post-crash user edits preserved")

    # Issue #5.2: two colliding report IDs (paper/a vs paper_a) in same batch stay separate
    with test_directory() as tmp:
        st_rep = tmp / "rep-col-db"
        live_rep_p = tmp / "live-rep.json"
        assert _run_ls(st_rep, ["--export-live", str(live_rep_p), "--summary-ids", "paper/a,paper_a"]).returncode == 0
        live_rep = json.loads(live_rep_p.read_text(encoding="utf-8"))
        sa = summary()
        sa.update(page_id="paper/a", body="### 考法\n\n甲卷内容。")
        sb_s = summary()
        sb_s.update(page_id="paper_a", body="### 考法\n\n乙卷内容。")
        rb = {"protocol": r.BUNDLE_PROTOCOL, "batch_id": "rep-col", "questions": [], "summaries": [sa, sb_s], "transfers": []}
        rm = r.build_manifest(rb, live_rep)
        rm_p = tmp / "rep-manifest.json"
        rm_p.write_text(json.dumps(rm, ensure_ascii=False), encoding="utf-8")
        assert _run_ls(st_rep, ["--manifest", str(rm_p)]).returncode == 0
        assert _run_ls(st_rep, ["--check"]).returncode == 0
        live_back_p = tmp / "live-back.json"
        assert _run_ls(st_rep, ["--export-live", str(live_back_p), "--summary-ids", "paper/a,paper_a"]).returncode == 0
        back = json.loads(live_back_p.read_text(encoding="utf-8"))
        assert "甲卷内容" in back["pages"]["paper/a"]["body"] and "乙卷内容" in back["pages"]["paper_a"]["body"]
        # Re-apply idempotently
        rm_re = _run_ls(st_rep, ["--manifest", str(rm_p)])
        assert rm_re.returncode == 0 and "ALREADY APPLIED" in rm_re.stdout
        # Ambiguous legacy file preserved & rejected
        st_amb = tmp / "rep-amb-db"
        (st_amb / "正文" / "报告").mkdir(parents=True)
        (st_amb / "正文" / "报告" / "paper_a.md").write_text("旧文件歧义内容", encoding="utf-8")
        amb_exp = _run_ls(st_amb, ["--export-live", str(tmp / "amb.json"), "--summary-ids", "paper/a,paper_a"])
        assert amb_exp.returncode != 0 and "歧义" in amb_exp.stderr
        assert "旧文件歧义内容" in (st_amb / "正文" / "报告" / "paper_a.md").read_text(encoding="utf-8")
    checks.append("Issue #5.2: colliding report IDs stored separately, idempotent replay, ambiguous legacy preserved")

    # Issue #5.3: correction omitting deep_dive preserves it; explicit remove_deep_dive warns in preview
    cb, cl, ck = fixture()
    cb["questions"][0].update(
        observation=observation("2026-09-08", outcome="做错"),
        prior_attempts=[],
        diagnosis=diagnosis(),
        diagnosis_confirmed=True,
        mastery=r.C,
        recurrence=None,
        deep_dive="#### 题眼\n\n必须保留的深讲段落。",
    )
    cl["rows"][ck] = []
    cm1 = r.build_manifest(cb, cl)
    co1 = cm1["operations"][0]
    assert "**深讲**" in co1["entry"]
    cl2 = copy.deepcopy(cl)
    cl2["rows"][ck] = [{**co1["expected"], "page_id": "row-c", "url": "local:row-c"}]
    cb_corr = copy.deepcopy(cb)
    cb_corr["questions"][0].pop("deep_dive", None)
    cb_corr["questions"][0].update(
        event="correction",
        feedback="仅更正核对结论。",
        prior_attempts=[observation("2026-09-08", outcome="做错")],
        old_entry=co1["entry"],
    )
    cm_keep = r.build_manifest(cb_corr, cl2)
    assert "必须保留的深讲段落。" in cm_keep["operations"][0]["expected"]["body"]
    cb_rm = copy.deepcopy(cb_corr)
    cb_rm["questions"][0]["remove_deep_dive"] = True
    cm_rm = r.build_manifest(cb_rm, cl2)
    assert "**深讲**" not in cm_rm["operations"][0]["expected"]["body"]
    assert "将删除既有深讲段" in r.preview(cm_rm)
    # Non-correction remove_deep_dive rejected
    cb_bad_rm = copy.deepcopy(cb)
    cb_bad_rm["questions"][0]["remove_deep_dive"] = True
    reject(lambda: r.gate(cb_bad_rm))
    checks.append("Issue #5.3: correction preserves omitted deep_dive and explicit removal warns in preview")

    # Issue #5 follow-ups: CSV post-crash manual edit conflict, legacy report migration ref rewrite, empty body / mismatched stem
    with test_directory() as tmp:
        # FU-1: edit CSV after CSV replace fails -> retry exits 2 preserving edit
        st_fu1 = tmp / "fu1-db"
        b1, l1, k1 = fixture()
        b1["questions"][0].update(
            exam="数学二",
            observation=observation("2026-09-08", outcome="卡住"),
            prior_attempts=[], diagnosis=diagnosis(), diagnosis_confirmed=True,
            mastery=r.D, recurrence=None, deep_dive="#### 题眼\n先找零点。",
        )
        l1["rows"][k1] = []
        m1_p = tmp / "fu1-d1.json"
        m1_p.write_text(json.dumps(r.build_manifest(b1, l1), ensure_ascii=False), encoding="utf-8")
        assert _run_ls(st_fu1, ["--manifest", str(m1_p)]).returncode == 0
        lv2_p = tmp / "fu1-live.json"
        assert _run_ls(st_fu1, ["--export-live", str(lv2_p)]).returncode == 0
        b2, _, _ = fixture()
        b2["batch_id"] = "fu1-d2"
        b2["questions"][0].update(
            exam="数学二",
            observation=observation("2026-09-09", outcome="独立做对"),
            prior_attempts=[observation("2026-09-08", outcome="卡住")],
            mastery=r.B, recurrence="有所改善但未稳定",
            history={"coverage_complete": True, "reason": "次日独立完成。", "references": [b2["questions"][0]["source"]["url"]]},
        )
        m2_p = tmp / "fu1-d2.json"
        m2_p.write_text(json.dumps(r.build_manifest(b2, json.loads(lv2_p.read_text(encoding="utf-8"))), ensure_ascii=False), encoding="utf-8")
        real_rep = ls_mod.os.replace
        def _fail_csv(src, dst, _hit={"n": 0}):
            if Path(dst).name == "数学错题复盘记录.csv" and _hit["n"] == 0:
                _hit["n"] += 1
                raise OSError("simulated csv lock")
            return real_rep(src, dst)
        try:
            with _patch5.object(ls_mod.os, "replace", side_effect=_fail_csv):
                ls_mod.apply_manifest(st_fu1, m2_p, "数学错题复盘记录")
            raise AssertionError("expected csv replace failure")
        except OSError:
            pass
        csv_p = st_fu1 / "数学错题复盘记录.csv"
        csv_p.write_text(csv_p.read_text(encoding="utf-8").replace("求出导数后没有立即画符号表。", "中断后手工补充的诊断"), encoding="utf-8")
        r_fu1 = _run_ls(st_fu1, ["--manifest", str(m2_p)])
        assert r_fu1.returncode == 2 and "中断后手工补充的诊断" in csv_p.read_text(encoding="utf-8"), r_fu1.stdout + r_fu1.stderr

        # FU-2: summary-only migration of legacy paper.md rewrites 最近报告 and passes final --check
        st_fu2 = tmp / "fu2-db"
        assert _run_ls(st_fu2, ["--manifest", str(m1_p)]).returncode == 0
        (st_fu2 / "正文" / "报告").mkdir(parents=True, exist_ok=True)
        (st_fu2 / "正文" / "报告" / "paper.md").write_text("旧报告正文。", encoding="utf-8")
        snap2 = json.loads((st_fu2 / "记录快照.json").read_text(encoding="utf-8"))
        snap2["tables"][0]["rows"][0]["最近报告"] = "local:正文/报告/paper.md"
        ls_mod._write_store_snapshot(st_fu2, snap2)
        assert _run_ls(st_fu2, ["--check"]).returncode == 0
        lv_rep_p = tmp / "fu2-live-rep.json"
        assert _run_ls(st_fu2, ["--export-live", str(lv_rep_p), "--summary-ids", "paper"]).returncode == 0
        b_rep = {"protocol": r.BUNDLE_PROTOCOL, "batch_id": "fu2-rep", "questions": [], "summaries": [summary()], "transfers": []}
        m_rep_p = tmp / "fu2-rep.json"
        m_rep_p.write_text(json.dumps(r.build_manifest(b_rep, json.loads(lv_rep_p.read_text(encoding="utf-8"))), ensure_ascii=False), encoding="utf-8")
        assert _run_ls(st_fu2, ["--manifest", str(m_rep_p)]).returncode == 0
        assert not (st_fu2 / "正文" / "报告" / "paper.md").exists()
        assert _run_ls(st_fu2, ["--check"]).returncode == 0

        # FU-3: 0-byte body and mismatched stem fail --check; appended handwritten note passes --check
        st_fu3 = tmp / "fu3-db"
        assert _run_ls(st_fu3, ["--manifest", str(m1_p)]).returncode == 0
        bp3 = next((st_fu3 / "正文" / "错题").glob("*.md"))
        sp3 = next((st_fu3 / "正文" / "题干").glob("*.md"))
        orig_b3 = bp3.read_text(encoding="utf-8")
        bp3.write_text(orig_b3 + "\n我的额外笔记。\n", encoding="utf-8")
        assert _run_ls(st_fu3, ["--check"]).returncode == 0
        bp3.write_bytes(b"")
        chk_empty = _run_ls(st_fu3, ["--check"])
        assert chk_empty.returncode != 0 and "空正文" in chk_empty.stdout, chk_empty.stdout
        bp3.write_text(orig_b3, encoding="utf-8")
        sp3.write_text("另一道题的题干。\n", encoding="utf-8")
        chk_stem = _run_ls(st_fu3, ["--check"])
        assert chk_stem.returncode != 0 and "题干与快照不一致" in chk_stem.stdout, chk_stem.stdout

    # Issue #11: same source page/label with Math II then Math I rejected; disambiguated page_id succeeds
    with test_directory() as tmp:
        st11 = tmp / "issue11-db"
        b_m2, l_m2, k_m2 = fixture()
        b_m2["questions"][0].update(
            exam="数学二", stem="求函数的单调区间。", prior_attempts=[],
            observation=observation("2026-09-08", "卡住"),
            diagnosis=diagnosis(), diagnosis_confirmed=True, mastery=r.D, recurrence=None,
            deep_dive="#### 数二\n求导分区。",
        )
        l_m2["rows"][k_m2] = []
        m_m2_p = tmp / "m2.json"
        m_m2_p.write_text(json.dumps(r.build_manifest(b_m2, l_m2), ensure_ascii=False), encoding="utf-8")
        assert _run_ls(st11, ["--manifest", str(m_m2_p)]).returncode == 0
        lv11_p = tmp / "live11.json"
        assert _run_ls(st11, ["--export-live", str(lv11_p)]).returncode == 0
        lv11 = json.loads(lv11_p.read_text(encoding="utf-8"))
        b_m1, _, _ = fixture()
        b_m1["batch_id"] = "m1-collide"
        b_m1["questions"][0].update(
            exam="数学一", stem="求新题的积分。", prior_attempts=[],
            observation=observation("2026-09-09", "卡住"),
            diagnosis=diagnosis(), diagnosis_confirmed=True, mastery=r.D, recurrence=None,
            deep_dive="#### 新题\n分部积分。",
        )
        reject(lambda: r.build_manifest(b_m1, lv11))
        # Empty prior_attempts on same-exam existing row also rejected
        b_empty_prior = copy.deepcopy(b_m1)
        b_empty_prior["questions"][0]["exam"] = "数学二"
        reject(lambda: r.build_manifest(b_empty_prior, lv11))
        # Legacy unknown-exam row with mismatched stem rejected
        lv11_legacy = copy.deepcopy(lv11)
        lv11_legacy["rows"][k_m2][0]["properties"]["卷种"] = "数学"
        lv11_legacy["rows"][k_m2][0]["properties"]["复盘次数"] = 0
        reject(lambda: r.build_manifest(b_m1, lv11_legacy))
        # Disambiguated source.page_id allows both Math II and Math I to coexist cleanly
        b_m1_ok = copy.deepcopy(b_m1)
        b_m1_ok["questions"][0]["source"]["page_id"] = "source-m1"
        lv11_ok_p = tmp / "live11-ok.json"
        assert _run_ls(st11, ["--export-live", str(lv11_ok_p), "--keys", f"{k_m2},source-m1|第 1 题"]).returncode == 0
        m_m1_p = tmp / "m1-ok.json"
        m_m1_p.write_text(json.dumps(r.build_manifest(b_m1_ok, json.loads(lv11_ok_p.read_text(encoding="utf-8"))), ensure_ascii=False), encoding="utf-8")
        assert _run_ls(st11, ["--manifest", str(m_m1_p)]).returncode == 0
        assert _run_ls(st11, ["--check"]).returncode == 0
        rows11 = json.loads((st11 / "记录快照.json").read_text(encoding="utf-8"))["tables"][0]["rows"]
        assert len(rows11) == 2 and {rw["卷种"] for rw in rows11} == {"数学一", "数学二"}

    # Issue #12: --table rejects count/date regression atomically, blocks while pending, check detects body/snapshot mismatch
    with test_directory() as tmp:
        st12 = tmp / "issue12-db"
        b1, l1, k1 = fixture()
        b1["questions"][0].update(
            exam="数学二", observation=observation("2026-09-08", "卡住"), prior_attempts=[],
            diagnosis=diagnosis(), diagnosis_confirmed=True, mastery=r.D, recurrence=None,
            deep_dive="#### 题眼\n先找零点。",
        )
        l1["rows"][k1] = []
        m1_p = tmp / "d1.json"
        m1_p.write_text(json.dumps(r.build_manifest(b1, l1), ensure_ascii=False), encoding="utf-8")
        assert _run_ls(st12, ["--manifest", str(m1_p)]).returncode == 0
        old_rows = json.loads((st12 / "记录快照.json").read_text(encoding="utf-8"))["tables"][0]["rows"]
        lv2_p = tmp / "lv2.json"
        assert _run_ls(st12, ["--export-live", str(lv2_p)]).returncode == 0
        b2, _, _ = fixture()
        b2["batch_id"] = "d2"
        b2["questions"][0].update(
            exam="数学二", observation=observation("2026-09-09", "独立做对"),
            prior_attempts=[observation("2026-09-08", "卡住")], mastery=r.B, recurrence="有所改善但未稳定",
            history={"coverage_complete": True, "reason": "次日独立完成。", "references": [b2["questions"][0]["source"]["url"]]},
        )
        m2_p = tmp / "d2.json"
        m2_p.write_text(json.dumps(r.build_manifest(b2, json.loads(lv2_p.read_text(encoding="utf-8"))), ensure_ascii=False), encoding="utf-8")
        assert _run_ls(st12, ["--manifest", str(m2_p)]).returncode == 0
        snap_before = (st12 / "记录快照.json").read_bytes()
        # Mix 1 regressed row + 1 brand new row -> whole batch rejected, snapshot untouched
        mixed_rows = old_rows + [{
            "题目": "新题X", "题号": "99", "题目标识": "new|99", "卷种": "数学二",
            "模块": "高等数学", "章节": "极限", "掌握等级": r.C, "复盘次数": "1",
        }]
        old_rows_p = tmp / "old-rows.json"
        old_rows_p.write_text(json.dumps(mixed_rows, ensure_ascii=False), encoding="utf-8")
        r_reg = _run_ls(st12, ["--table", f"数学错题复盘记录={old_rows_p}"])
        assert r_reg.returncode == 2 and "倒退" in r_reg.stderr and (st12 / "记录快照.json").read_bytes() == snap_before
        # Explicit --allow-regression permits intentional downgrade, and --check catches body(2) vs snapshot(1) contradiction
        r_allow = _run_ls(st12, ["--table", f"数学错题复盘记录={old_rows_p}", "--allow-regression"])
        assert r_allow.returncode == 0, r_allow.stdout + r_allow.stderr
        chk_contra = _run_ls(st12, ["--check"])
        assert chk_contra.returncode != 0 and "正文与快照矛盾" in chk_contra.stdout, chk_contra.stdout
        # Pending transaction blocks --table
        (st12 / ".manifest-pending.json").write_text('{"manifest_hash":"x"}', encoding="utf-8")
        r_pend = _run_ls(st12, ["--table", f"数学错题复盘记录={old_rows_p}", "--allow-regression"])
        assert r_pend.returncode == 2 and ".manifest-pending.json" in r_pend.stderr
    checks.append("Issues #5-FU, #11, #12: CSV recovery conflict, legacy report rewrite, empty/stem/body check, exam collision guard, non-regressive --table")

    # P0/P1 regressions: fail-closed manifest_hash, dead-PID stale lock recovery, cross-table duplicate guard,
    # lazy KAOYAN_PROFILE, non-dict profile guard, Etc/GMT+12 timezone, --score validation, BOM JSON & escaped \$
    with test_directory() as tmp:
        def _run_ls_env(args, env_extra=None):
            env = {k: v for k, v in os.environ.items() if not k.startswith("KAOYAN_")}
            env["PYTHONUTF8"] = "1"
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            if env_extra:
                env.update(env_extra)
            return subprocess.run(
                [sys.executable, "-B", str(ls_path), *args],
                env=env, capture_output=True, text=True, encoding="utf-8",
            )

        # 1. manifest_hash deleted / empty / wrong protocol rejected, tampered diagnosis NOT written
        st_mh = tmp / "mh-db"
        b_mh, l_mh, k_mh = fixture()
        b_mh["questions"][0].update(
            exam="数学二", observation=observation("2026-09-08", "卡住"), prior_attempts=[],
            diagnosis=diagnosis(), diagnosis_confirmed=True, mastery=r.D, recurrence=None,
            deep_dive="#### 题眼\n先找零点。",
        )
        l_mh["rows"][k_mh] = []
        valid_mh = r.build_manifest(b_mh, l_mh)
        for case_name, mut in (
            ("deleted", lambda m: m.pop("manifest_hash", None)),
            ("empty", lambda m: m.__setitem__("manifest_hash", "")),
            ("bad_proto", lambda m: m.__setitem__("protocol", "bad-proto-v1")),
        ):
            tampered = copy.deepcopy(valid_mh)
            tampered["operations"][0]["expected"]["properties"]["核心诊断"] = "被篡改的诊断内容"
            mut(tampered)
            tp = tmp / f"tampered-{case_name}.json"
            tp.write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
            res_mh = _run_ls_env(["--store-dir", str(st_mh), "--manifest", str(tp)])
            assert res_mh.returncode != 0, f"{case_name} manifest should be rejected: {res_mh.stdout}"
            assert not (st_mh / "记录快照.json").exists(), f"tampered {case_name} manifest wrote snapshot"

        # 2. Stale .store.lock with dead PID 99999999 reclaimed cleanly and write succeeds
        st_lk = tmp / "lock-db"
        st_lk.mkdir(parents=True)
        (st_lk / ".store.lock").write_text("99999999\n", encoding="utf-8")
        res_lk = _run_ls_env([
            "--store-dir", str(st_lk),
            "--score", "2024", "110", "120", "2026-10-11", "--exam", "数学二", "--basis", "stale-lock-test",
        ])
        assert res_lk.returncode == 0, res_lk.stdout + res_lk.stderr
        assert not (st_lk / ".store.lock").exists() and (st_lk / "真题估分.csv").is_file()

        # 3. Cross-table duplicate 题目标识 (with normalized exam alias 数二 vs 数学二) rejected in --table
        st_xd = tmp / "xdup-db"
        r_xd1 = tmp / "xd1.json"
        r_xd2 = tmp / "xd2.json"
        r_xd1.write_text(json.dumps([{
            "题目": "2024数二第1题", "题号": "1", "题目标识": "2024-m2|第1题", "卷种": "数二",
            "模块": "高等数学", "章节": "极限", "掌握等级": r.C, "复盘次数": "1",
        }], ensure_ascii=False), encoding="utf-8")
        r_xd2.write_text(json.dumps([{
            "题目": "2024数二第1题真题表", "题号": "1", "题目标识": "2024-m2|第1题", "卷种": "数学二",
            "模块": "高等数学", "章节": "极限", "掌握等级": r.C, "复盘次数": "1",
        }], ensure_ascii=False), encoding="utf-8")
        assert _run_ls_env(["--store-dir", str(st_xd), "--table", f"数学错题复盘记录={r_xd1}"]).returncode == 0
        snap_xd_before = (st_xd / "记录快照.json").read_bytes()
        res_xd = _run_ls_env(["--store-dir", str(st_xd), "--table", f"数学真题错题复盘记录={r_xd2}"])
        assert res_xd.returncode == 2 and "跨表重复" in res_xd.stderr, res_xd.stdout + res_xd.stderr
        assert (st_xd / "记录快照.json").read_bytes() == snap_xd_before
        assert not (st_xd / "数学真题错题复盘记录.csv").exists()

        # 4. --help and --store-dir succeed even when KAOYAN_PROFILE points to a nonexistent file
        stale_env = {"KAOYAN_PROFILE": str(tmp / "nonexistent-profile.json")}
        res_help = _run_ls_env(["--help"], stale_env)
        assert res_help.returncode == 0, res_help.stdout + res_help.stderr
        st_exp = tmp / "explicit-store-db"
        res_exp_tbl = _run_ls_env(["--store-dir", str(st_exp), "--table", f"数学错题复盘记录={r_xd1}"], stale_env)
        assert res_exp_tbl.returncode == 0, res_exp_tbl.stdout + res_exp_tbl.stderr
        res_exp_sc = _run_ls_env(["--store-dir", str(st_exp), "--score", "2025", "115", "125", "2026-10-12"], stale_env)
        assert res_exp_sc.returncode == 0, res_exp_sc.stdout + res_exp_sc.stderr

        # 5. Truthy non-dict profile.json (paths: ["bad"]) -> clean SystemExit, no AttributeError traceback
        bad_prof = tmp / "bad-profile.json"
        bad_prof.write_text(json.dumps({"schema": "kaoyan-skills-profile-v1", "paths": ["bad"]}), encoding="utf-8")
        res_bp = _run_ls_env(["--check"], {"KAOYAN_PROFILE": str(bad_prof)})
        assert res_bp.returncode != 0 and "Traceback" not in res_bp.stderr and "AttributeError" not in res_bp.stderr, res_bp.stderr

        # 6. _now_iso() respects Etc/GMT+12 timezone
        tz_prof = tmp / "tz-profile.json"
        tz_prof.write_text(json.dumps({"schema": "kaoyan-skills-profile-v1", "timezone": "Etc/GMT+12", "paths": {"math_dir": "./math"}}), encoding="utf-8")
        with _patch5.dict(os.environ, {"KAOYAN_PROFILE": str(tz_prof)}):
            iso_val = ls_mod._now_iso()
            assert iso_val.endswith("-12:00"), f"expected -12:00 for Etc/GMT+12, got {iso_val}"

        # 7. --score validation rejects NOT_YEAR, non-numeric scores, NaN, invalid date cleanly without traceback
        st_sc = tmp / "score-bad-db"
        for bad_sc in (
            ["NOT_YEAR", "110", "120", "2026-10-11"],
            ["2024", "abc", "120", "2026-10-11"],
            ["2024", "NaN", "120", "2026-10-11"],
            ["2024", "130", "120", "2026-10-11"],
            ["2024", "110", "120", "2026-02-30"],
        ):
            r_bad_sc = _run_ls_env(["--store-dir", str(st_sc), "--score", *bad_sc, "--exam", "数学二"])
            assert r_bad_sc.returncode != 0 and "Traceback" not in r_bad_sc.stderr, (bad_sc, r_bad_sc.stderr)
        assert not (st_sc / "真题估分.csv").exists()

        # 8. review_bundle.py reads UTF-8 BOM JSON and accepts escaped \$100 in stem
        bom_batch = copy.deepcopy(batch)
        bom_batch["questions"][0]["stem"] = "某商品定价为 \\$100，按折扣 $x$ 出售，求利润最大值。"
        bom_path = tmp / "bom-bundle.json"
        bom_path.write_text(json.dumps(bom_batch, ensure_ascii=False), encoding="utf-8-sig")
        assert bom_path.read_bytes().startswith(b"\xef\xbb\xbf")
        res_bom = subprocess.run(
            [sys.executable, "-B", str(Path(r.__file__)), "gate", str(bom_path)],
            capture_output=True, text=True, encoding="utf-8",
        )
        assert res_bom.returncode == 0, res_bom.stdout + res_bom.stderr
        esc_errs = []
        r.validate_math_markdown("某商品定价为 \\$100。", "stem", esc_errs)
        assert not esc_errs, esc_errs
        unesc_errs = []
        r.validate_math_markdown("某商品定价为 $100。", "stem", unesc_errs)
        assert unesc_errs, "unclosed $100 must still fail"
    checks.append("P0/P1 hardening: fail-closed manifest_hash, dead-PID lock reclaim, cross-table duplicate guard, lazy profile, non-dict profile, Etc/GMT+12, score validation, BOM JSON & escaped \\$")
    return {"status": "PASS", "count": len(checks), "checks": checks}


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8")
    print(json.dumps(run(), ensure_ascii=False, indent=2))
