"""Run: python -X utf8 test_review.py. Uses only temporary stores."""
import copy
import json
from pathlib import Path
import shutil
import uuid
from contextlib import contextmanager
from unittest.mock import patch

import review as r


def rejects(fn):
    try:
        fn()
    except (ValueError, KeyError, OSError):
        return
    raise AssertionError("Expected rejection")


import tempfile

@contextmanager
def workspace():
    with tempfile.TemporaryDirectory() as td:
        yield Path(td)


def check_early_reviews(directory):
    """A fluent recall before the due date counts as a review but keeps level and due date."""
    question = {"source_page": "ch01", "source_key": "1", "title": "第1题", "chapter": "晶体缺陷",
                "kind": "简答/论述", "question": "题干", "answer": "条件 A，原因 B。"}

    def run(name, reviews):
        path = Path(directory) / f"early-{name}.json"
        qid = r.run(path, {"op": "upsert", "date": "2026-01-01", "questions": [question]})["changed"][0]
        for i, (when, rating) in enumerate(reviews):
            r.run(path, {"op": "feedback", "batch_id": f"b{i}", "date": when,
                         "entries": [{"id": qid, "rating": rating, "complete": True}]})
        row = r.run(path, {"op": "inspect", "ids": [qid]})[0]["summary"]
        return row["level"], row["next_review"], row["review_count"], row["rating"]

    first_two = [("2026-01-01", "熟练"), ("2026-01-02", "熟练")]
    # Four days in a row: day 3 and day 4 come before the due date.
    assert run("daily", first_two + [("2026-01-03", "熟练"), ("2026-01-04", "熟练")]) == (1, "2026-01-05", 4, "熟练")
    # Waiting for each due date still climbs one level per review.
    assert run("on-due", first_two + [("2026-01-05", "熟练"), ("2026-01-12", "熟练")]) == (3, "2026-01-26", 4, "熟练")
    # Reviewing late counts as due.
    assert run("late", first_two + [("2026-01-09", "熟练")]) == (2, "2026-01-16", 3, "熟练")
    # Any reported problem takes effect at once, early or not.
    assert run("early-forgot", first_two + [("2026-01-03", "忘记")]) == (-1, "2026-01-04", 3, "忘记")
    assert run("early-fuzzy", first_two + [("2026-01-03", "模糊")]) == (1, "2026-01-04", 3, "模糊")
    assert run("early-problem", first_two + [("2026-01-03", "有问题")]) == (1, "2026-01-04", 3, "有问题")


def main():
    with workspace() as directory:
        check_early_reviews(directory)
        path = Path(directory) / "review.json"
        def call(op, **kwargs):
            return r.run(path, {"op": op, **kwargs})
        def summary(qid):
            return call("inspect", ids=[qid])[0]["summary"]
        def feedback(batch, when, qid, rating, complete=True, **extra):
            return call("feedback", batch_id=batch, date=when,
                        entries=[{"id": qid, "rating": rating, "complete": complete, **extra}])

        assert call("inspect")["count"] == 0 and not path.exists()
        # Read-only ops must work even when the parent directory does not yet exist.
        missing_store = Path(directory) / "nonexistent-sub" / "recite-store.json"
        assert r.run(missing_store, {"op": "inspect"})["count"] == 0
        assert r.run(missing_store, {"op": "diff"})["changes"] == []
        assert "专业课背诵总览" in r.run(missing_store, {"op": "export-md", "scope": "index"})["markdown"]
        assert not missing_store.parent.exists()
        rejects(lambda: r.run(path, []))

        # Cross-year 408 Q1 with same source_page/source_key coexist when year differs.
        ds_2024 = {"source_page": "数据结构", "source_key": "第1题", "exam_code": "408", "year": "2024",
                   "question_no": "1", "title": "2024-408 数据结构第1题", "chapter": "栈与队列",
                   "kind": "选择题", "question": "2024 栈出栈序列？", "answer": "C"}
        ds_2025 = {"source_page": "数据结构", "source_key": "第1题", "exam_code": "408", "year": "2025",
                   "question_no": "1", "title": "2025-408 数据结构第1题", "chapter": "栈与队列",
                   "kind": "选择题", "question": "2025 队列操作复杂度？", "answer": "A"}
        cross_store = Path(directory) / "cross-year" / "recite-store.json"
        c_ids = r.run(cross_store, {"op": "upsert", "date": "2026-09-16", "questions": [ds_2024, ds_2025]})["changed"]
        assert len(c_ids) == 2 and c_ids[0] != c_ids[1]

        # Same anchor with different question/answer and NO id/revise/year distinction must be rejected.
        legacy_a = {"source_page": "数据结构", "source_key": "第1题", "title": "A", "chapter": "栈", "kind": "选择题", "question": "题干A", "answer": "A"}
        legacy_b = {"source_page": "数据结构", "source_key": "第1题", "title": "B", "chapter": "栈", "kind": "选择题", "question": "题干B", "answer": "B"}
        col_store = Path(directory) / "collision.json"
        r.run(col_store, {"op": "upsert", "date": "2026-09-16", "questions": [legacy_a]})
        rejects(lambda: r.run(col_store, {"op": "upsert", "date": "2026-09-17", "questions": [legacy_b]}))
        # Explicit revise=True allows intentional revision.
        r.run(col_store, {"op": "upsert", "date": "2026-09-17", "questions": [{**legacy_b, "revise": True}]})
        assert r.run(col_store, {"op": "inspect"})["count"] == 1

        questions = [{"source_page": "ch01", "source_key": "b" + str(i), "title": "第" + str(i) + "题",
                      "chapter": "晶体缺陷", "kind": "简答/论述", "url": f"notes/ch01.md#q{i}",
                      "question": "题干" + str(i), "answer": "条件 A，原因 B。", "minutes": 5,
                      "hint": "先条件后原因", "aid": "按因果联系回忆"} for i in range(3)]
        ids = call("upsert", date="2026-09-16", questions=questions)["changed"]
        a, b, c = ids
        assert summary(a)["review_count"] == 0
        before = path.read_bytes()
        assert call("upsert", date="2026-09-16", questions=list(reversed(questions)))["changed"] == []
        assert before == path.read_bytes()  # no-op does not rewrite
        plan = call("plan", date="2026-09-16", plan_id="first", minutes=7)
        assert plan["minutes"] == 7 and len(plan["tasks"]) == 2
        assert [t["whole"] for t in plan["tasks"]] == [True, False]
        full, partial = [t["id"] for t in plan["tasks"]]
        call("feedback", batch_id="rest", date="2026-09-16", plan_id="first", rest_completed=True)
        assert summary(full)["review_count"] == 1
        assert summary(partial)["review_count"] == 0
        assert call("plan", date="2026-09-16", plan_id="first", minutes=7) == plan
        rejects(lambda: call("plan", date="2026-09-16", plan_id="first", minutes=8))

        # A distinct same-day failure is not erased by a later successful repetition.
        one = feedback("failure", "2026-09-16", full, "忘记", issue="漏条件")
        feedback("repeat", "2026-09-16", full, "熟练")
        assert summary(full)["rating"] == "忘记" and summary(full)["review_count"] == 1
        assert summary(full)["problem_count"] == 1
        assert feedback("repeat", "2026-09-16", full, "熟练")["duplicate"]
        rejects(lambda: feedback("repeat", "2026-09-16", full, "模糊"))
        feedback("correction", "2026-09-16", full, "熟练", supersedes=one["recorded"][0]["event_id"])
        assert summary(full)["problem_count"] == 0 and summary(full)["next_review"] == "2026-09-17"
        feedback("day2", "2026-09-17", full, "熟练")
        assert summary(full)["next_review"] == "2026-09-20"
        feedback("day3", "2026-09-20", full, "模糊")
        assert summary(full)["next_review"] == "2026-09-21" and summary(full)["level"] == 1
        feedback("day4", "2026-09-21", full, "熟练")
        assert summary(full)["next_review"] == "2026-09-28"
        feedback("day5", "2026-09-28", full, "忘记")
        feedback("day6", "2026-09-29", full, "熟练")
        assert summary(full)["next_review"] == "2026-09-30"
        assert len(summary(full)["history"]) == 5
        assert call("plan", date="2026-09-29", plan_id="rehearsal", minutes=2,
                    rehearsal_ids=[full])["tasks"][0]["id"] == full

        feedback("partial", "2026-09-16", partial, "熟练", complete=False, minutes=2)
        assert summary(partial)["review_count"] == 0 and summary(partial)["level"] == -1
        assert json.loads(path.read_text(encoding="utf-8"))["questions"][partial]["minutes"] == 5
        feedback("partial-issue", "2026-09-17", partial, "有问题", complete=False, issue="只背了一半")
        assert summary(partial)["review_count"] == 0 and summary(partial)["problem_count"] == 1

        # Source revision retains old events and invalidates old aids and progress.
        old_count = summary(full)["review_count"]
        call("upsert", date="2026-09-30", questions=[{"id": full, "answer": "新条件 A，原因 B。"}])
        row = call("inspect", ids=[full], include_source=True)[0]
        assert row["version"] == 2 and row["aid"] == "" and row["hint"] == ""
        assert row["summary"]["level"] == -1 and row["summary"]["review_count"] == old_count
        assert row["summary"]["rating"] == "" and row["summary"]["next_review"] == "2026-09-30"
        assert len(json.loads(path.read_text(encoding="utf-8"))["questions"][full]["versions"]) == 1
        rejects(lambda: call("feedback", batch_id="stale", date="2026-09-30", plan_id="rehearsal",
                             entries=[{"id": full, "rating": "熟练", "complete": True}]))
        call("upsert", date="2026-09-30", questions=[{"id": full, "answer": "新条件 A， 原因 B。", "format_only": True}])
        assert call("inspect", ids=[full])[0]["version"] == 2
        rejects(lambda: call("upsert", date="2026-09-30", questions=[{"id": full, "answer": "删条件", "format_only": True}]))

        # Failed batches and failed atomic replace leave the committed ledger intact.
        before = path.read_bytes()
        rejects(lambda: call("feedback", batch_id="bad", date="2026-09-30", entries=[
            {"id": full, "rating": "熟练", "complete": True},
            {"id": partial, "rating": "未知", "complete": True}]))
        assert before == path.read_bytes()
        with patch.object(r.os, "replace", side_effect=OSError("simulated disk failure")):
            rejects(lambda: call("upsert", date="2026-09-30", questions=[{"id": full, "title": "改名"}]))
        assert before == path.read_bytes() and path.with_suffix(".json.bak").read_bytes() == before
        assert not path.with_suffix(".json.lock").exists()

        # Incremental sync: pending survives failures; ack only current, verified snapshots.
        call("bind", binding={"today_page_id": "today-page"})
        changes = call("diff")["changes"]
        assert len(changes) == 4
        receipts = [{"id": x["id"], "page_id": "today-page" if x["id"] == "TODAY" else "page-" + x["id"],
                     "digest": x["digest"], "verified": True} for x in changes]
        assert call("diff")["changes"] == changes  # no ack on failure
        bad = copy.deepcopy(receipts)
        bad[0]["verified"] = False
        rejects(lambda: call("ack", receipts=bad))
        call("ack", receipts=receipts)
        assert call("diff")["changes"] == []
        feedback("new-feedback", "2026-09-30", full, "有问题", issue="新条件难记")
        delta = call("diff")["changes"]
        assert len(delta) == 1 and delta[0]["id"] == full
        assert "记忆辅助" not in delta[0]["sections"] and "我的备注" not in delta[0]["sections"]
        assert "题目" not in delta[0]["properties"]
        rejects(lambda: call("ack", receipts=receipts))
        assert call("diff")["changes"] == delta
        call("upsert", date="2026-09-30", questions=[{"id": partial, "answer": ""}])
        assert summary(partial)["state"] == "待核对"
        final_plan = call("plan", date="2026-09-30", plan_id="last", minutes=30)
        assert partial not in [t["id"] for t in final_plan["tasks"]]
        assert sum(t["minutes"] for t in final_plan["tasks"]) <= 30
        assert len(json.loads(path.read_text(encoding="utf-8"))["events"]) > summary(full)["review_count"]
        md_today = call("export-md", scope="today")
        assert "今日专业课背诵计划" in md_today["markdown"]
        md_idx = call("export-md", scope="index")
        assert md_idx["count"] == 3 and "专业课背诵总览" in md_idx["markdown"]

        # Issue #4 P1-4 regression: expected_version blocks stale weekly writeback to updated v2 answer
        ver_store = Path(directory) / "ver-store.json"
        vq = r.run(ver_store, {"op": "upsert", "date": "2026-10-01", "questions": [
            {"source_page": "ch01", "source_key": "v1", "title": "版本题A", "chapter": "第一章", "kind": "简答/论述", "question": "题A", "answer": "旧答案v1", "minutes": 5},
            {"source_page": "ch01", "source_key": "v2", "title": "计划外题B", "chapter": "第一章", "kind": "简答/论述", "question": "题B", "answer": "答案B", "minutes": 5},
        ]})["changed"]
        va, vb = vq
        p5 = r.run(ver_store, {"op": "plan", "date": "2026-10-01", "plan_id": "p5", "minutes": 5})
        assert [t["id"] for t in p5["tasks"]] == [va]
        # Issue #4 Rule-3 regression: feedback with plan_id for B rejected unless extra=True; extra=True leaves A pending
        rejects(lambda: r.run(ver_store, {"op": "feedback", "batch_id": "out-of-plan-bad", "date": "2026-10-01", "plan_id": "p5",
                                          "entries": [{"id": vb, "rating": "熟练", "complete": True}]}))
        extra_res = r.run(ver_store, {"op": "feedback", "batch_id": "out-of-plan-ok", "date": "2026-10-01", "plan_id": "p5",
                                      "entries": [{"id": vb, "rating": "熟练", "complete": True, "extra": True}]})
        assert extra_res["recorded"][0]["source"] == "extra"
        assert r.run(ver_store, {"op": "inspect", "ids": [va]})[0]["summary"]["review_count"] == 0
        # Update va to v2 -> expected_version=1 must fail, review_count stays 0; expected_version=2 succeeds
        r.run(ver_store, {"op": "upsert", "date": "2026-10-02", "questions": [{"id": va, "answer": "新答案v2"}]})
        assert r.run(ver_store, {"op": "inspect", "ids": [va]})[0]["version"] == 2
        rejects(lambda: r.run(ver_store, {"op": "feedback", "batch_id": "stale-weekly", "date": "2026-10-02",
                                          "entries": [{"id": va, "rating": "熟练", "complete": True, "expected_version": 1, "source": "weekly_review"}]}))
        assert r.run(ver_store, {"op": "inspect", "ids": [va]})[0]["summary"]["review_count"] == 0
        ok_v2 = r.run(ver_store, {"op": "feedback", "batch_id": "fresh-weekly", "date": "2026-10-02",
                                  "entries": [{"id": va, "rating": "熟练", "complete": True, "expected_version": 2, "source": "weekly_review"}]})
        assert ok_v2["recorded"][0]["source"] == "weekly_review"
        assert r.run(ver_store, {"op": "inspect", "ids": [va]})[0]["summary"]["review_count"] == 1

        # Issue #7: weekly_review requires valid expected_version (omitted or null rejected; normal adhoc allowed)
        r.run(ver_store, {"op": "upsert", "date": "2026-10-03", "questions": [{"id": va, "answer": "新答案v3"}]})
        rejects(lambda: r.run(ver_store, {"op": "feedback", "batch_id": "wk-omit", "date": "2026-10-03",
                                          "entries": [{"id": va, "rating": "熟练", "complete": True, "source": "weekly_review"}]}))
        rejects(lambda: r.run(ver_store, {"op": "feedback", "batch_id": "wk-null", "date": "2026-10-03",
                                          "entries": [{"id": va, "rating": "熟练", "complete": True, "expected_version": None, "source": "weekly_review"}]}))
        rejects(lambda: r.run(ver_store, {"op": "feedback", "batch_id": "wk-top", "date": "2026-10-03", "source": "weekly_review",
                                          "entries": [{"id": va, "rating": "熟练", "complete": True}]}))
        assert r.run(ver_store, {"op": "inspect", "ids": [va]})[0]["summary"]["version_reviews"] == 0
        # Normal adhoc without expected_version still works
        r.run(ver_store, {"op": "feedback", "batch_id": "adhoc-v3", "date": "2026-10-03",
                          "entries": [{"id": va, "rating": "熟练", "complete": True}]})
        assert r.run(ver_store, {"op": "inspect", "ids": [va]})[0]["summary"]["version_reviews"] == 1

        # Issue #7: split-batch feedback matches single-batch feedback (half-question A stays incomplete)
        def _seed_pair(st_path):
            ids_p = r.run(st_path, {"op": "upsert", "date": "2026-10-01", "questions": [
                {"source_page": "p", "source_key": "A", "title": "题A", "chapter": "c", "kind": "简答/论述", "question": "qA", "answer": "aA", "minutes": 5},
                {"source_page": "p", "source_key": "B", "title": "题B", "chapter": "c", "kind": "简答/论述", "question": "qB", "answer": "aB", "minutes": 5},
            ]})["changed"]
            pl = r.run(st_path, {"op": "plan", "date": "2026-10-01", "plan_id": "z1", "minutes": 10})
            assert [t["whole"] for t in pl["tasks"]] == [True, True]
            return ids_p[0], ids_p[1]

        sp_store = Path(directory) / "split.json"
        sa, sb = _seed_pair(sp_store)
        r.run(sp_store, {"op": "feedback", "date": "2026-10-01", "plan_id": "z1", "batch_id": "b1",
                         "entries": [{"id": sa, "rating": "熟练", "complete": False, "raw": "A只背了一半"}]})
        r.run(sp_store, {"op": "feedback", "date": "2026-10-01", "plan_id": "z1", "batch_id": "b2",
                         "rest_completed": True, "raw": "其余整题都完成且无问题"})
        sg_store = Path(directory) / "single.json"
        ga, gb = _seed_pair(sg_store)
        r.run(sg_store, {"op": "feedback", "date": "2026-10-01", "plan_id": "z1", "batch_id": "one",
                         "rest_completed": True,
                         "entries": [{"id": ga, "rating": "熟练", "complete": False, "raw": "A只背了一半"}]})
        sp_a = r.run(sp_store, {"op": "inspect", "ids": [sa]})[0]["summary"]
        sg_a = r.run(sg_store, {"op": "inspect", "ids": [ga]})[0]["summary"]
        assert sp_a == sg_a and sp_a["review_count"] == 0 and sp_a["version_reviews"] == 0 and sp_a["level"] == -1
        assert r.run(sp_store, {"op": "inspect", "ids": [sb]})[0]["summary"]["review_count"] == 1
        assert r.run(sg_store, {"op": "inspect", "ids": [gb]})[0]["summary"]["review_count"] == 1
        # Explicit later completion of A advances A
        r.run(sp_store, {"op": "feedback", "date": "2026-10-01", "plan_id": "z1", "batch_id": "b3",
                         "entries": [{"id": sa, "rating": "熟练", "complete": True, "raw": "补背完A"}]})
        assert r.run(sp_store, {"op": "inspect", "ids": [sa]})[0]["summary"]["review_count"] == 1

        # Issue #7-FU: supersedes without plan_id inherits original plan_id; rest_completed only adds B
        sup_store = Path(directory) / "sup-plan.json"
        pa, pb = _seed_pair(sup_store)
        r.run(sup_store, {"op": "feedback", "date": "2026-10-01", "plan_id": "z1", "batch_id": "b1",
                          "entries": [{"id": pa, "rating": "熟练", "complete": True}]})
        r.run(sup_store, {"op": "feedback", "date": "2026-10-01", "batch_id": "correct",
                          "entries": [{"id": pa, "rating": "熟练", "complete": False, "raw": "A只背了一半", "supersedes": "b1:0"}]})
        # Conflicting plan_id on supersedes must be rejected
        r.run(sup_store, {"op": "plan", "date": "2026-10-01", "plan_id": "z2", "minutes": 5})
        rejects(lambda: r.run(sup_store, {"op": "feedback", "date": "2026-10-01", "plan_id": "z2", "batch_id": "bad-sup",
                                          "entries": [{"id": pa, "rating": "熟练", "complete": False, "supersedes": "correct:0"}]}))
        r.run(sup_store, {"op": "feedback", "date": "2026-10-01", "plan_id": "z1", "batch_id": "b2", "rest_completed": True})
        sup_a = r.run(sup_store, {"op": "inspect", "ids": [pa]})[0]["summary"]
        sup_b = r.run(sup_store, {"op": "inspect", "ids": [pb]})[0]["summary"]
        assert sup_a["version_reviews"] == 0 and sup_a["review_count"] == 0, sup_a
        assert sup_b["version_reviews"] == 1 and sup_b["review_count"] == 1, sup_b

        # Stale .lock containing dead PID 99999999 reclaimed automatically
        stale_store = Path(directory) / "stale-lock.json"
        stale_lock = stale_store.with_suffix(stale_store.suffix + ".lock")
        stale_lock.write_text(json.dumps({"pid": 99999999, "created": 0}) + "\n", encoding="utf-8")
        res_stale = r.run(stale_store, {"op": "upsert", "date": "2026-10-01", "questions": [
            {"source_page": "p", "source_key": "stale1", "title": "陈旧锁测试", "chapter": "c", "kind": "简答/论述", "question": "q", "answer": "a"},
        ]})
        assert res_stale["count"] == 1 and not stale_lock.exists()

        # Store JSON containing [] or null produces a clean error (no AttributeError traceback)
        import os
        import subprocess
        import sys
        script = Path(__file__).with_name("review.py")
        base_env = {k: v for k, v in os.environ.items() if not k.startswith("KAOYAN_")}
        base_env["PYTHONUTF8"] = "1"
        for bad_name, bad_content in (("list-store.json", "[]"), ("null-store.json", "null")):
            bad_store = Path(directory) / bad_name
            bad_store.write_text(bad_content, encoding="utf-8")
            rejects(lambda bs=bad_store: r.run(bs, {"op": "inspect"}))
            req_f = Path(directory) / "inspect-req.json"
            req_f.write_text('{"op":"inspect"}', encoding="utf-8")
            cli_r = subprocess.run(
                [sys.executable, "-B", str(script), "--store", str(bad_store), "--input", str(req_f)],
                env=base_env, capture_output=True, text=True, encoding="utf-8",
            )
            assert cli_r.returncode == 1 and "AttributeError" not in cli_r.stderr and "Traceback" not in cli_r.stderr, cli_r.stderr
            err_obj = json.loads(cli_r.stderr)
            assert "error" in err_obj, err_obj

        # --help under bad KAOYAN_PROFILE succeeds
        hr = subprocess.run(
            [sys.executable, "-B", str(script), "--help"],
            env=dict(base_env, KAOYAN_PROFILE=str(Path(directory) / "missing-prof.json")),
            capture_output=True, text=True, encoding="utf-8",
        )
        assert hr.returncode == 0, hr.stderr

        # Non-dict profile.json and truthy non-dict paths rejected cleanly without AttributeError
        req_f = Path(directory) / "inspect-req.json"
        req_f.write_text('{"op":"inspect"}', encoding="utf-8")
        for idx, payload in enumerate(([], {"schema": "kaoyan-skills-profile-v1", "paths": ["bad"]})):
            bp = Path(directory) / f"bad-major-prof-{idx}.json"
            bp.write_text(json.dumps(payload), encoding="utf-8")
            pr = subprocess.run(
                [sys.executable, "-B", str(script), "--input", str(req_f)],
                env=dict(base_env, KAOYAN_PROFILE=str(bp)),
                capture_output=True, text=True, encoding="utf-8",
            )
            assert pr.returncode != 0 and "AttributeError" not in pr.stderr, pr.stderr
    print("PASS: cross-year/empty-dir/collision-guard, scheduling, early reviews, partial/split/supersedes-inherit/rest/extra/expected_version/weekly feedback, correction/idempotency, source versions, atomic recovery, export-md, incremental diff/ack, stale-lock/list-store/profile")


if __name__ == "__main__":
    main()
