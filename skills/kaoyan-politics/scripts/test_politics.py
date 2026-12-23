"""Isolated pure-local workflow checks for kaoyan-politics/scripts/politics.py."""

import argparse
import contextlib
import csv
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).with_name("politics.py")


class PoliticsLocalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="politics-local-check-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = dict(os.environ, KAOYAN_POLITICS_DATA_DIR=str(self.root))
        with patch.dict(os.environ, self.env):
            spec = importlib.util.spec_from_file_location("politics_under_test", SCRIPT)
            self.module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.module)
        self.run_cli("init")

    def run_cli(self, *args, code=0):
        result = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(SCRIPT), *map(str, args)],
            env=self.env,
            text=True,
            encoding="utf-8",
            capture_output=True,
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result.stdout

    def read_csv(self, filename):
        with (self.root / "data" / filename).open(encoding="utf-8-sig", newline="") as handle:
            return list(csv.DictReader(handle))

    def record(self, **updates):
        record = dict(
            batch_id="batch-1",
            source_kind="模拟题",
            source_version="2027",
            source="模拟卷A",
            paper_no="第1套",
            subject="马原",
            source_chapter="",
            mapped_unit="章节 · 马原 · 第二章 唯物辩证法 · 测试知识点",
            qtype="多选",
            question_no=17,
            confirmed_concept="测试考点",
            root_cause="记忆不准",
            performance="多选漏选",
            my_answer="A",
            correct_answer="AC",
            lesson="测试教训一",
            question_text="测试题干\nA. 选项甲\nB. 选项乙\nC. 选项丙\nD. 选项丁",
            analysis="章节定位依据：测试来源。\n答案依据：测试依据。\n确认错因：测试证据。\n识别信号：测试限定。",
            seen_date="2026-11-17",
            attempt_type="initial",
            evidence_paths=[str(self.root / "photo.jpg")],
            confirmed=True,
        )
        record.update(updates)
        return record

    def upsert(self, *records, code=0):
        path = self.root / "input.jsonl"
        path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records), encoding="utf-8")
        return self.run_cli("upsert", "--input", path, code=code)

    def test_init_creates_bom_free_csv_and_validates_without_mapping(self):
        for fn in ("questions.csv", "attempts.csv", "chapter-map.csv"):
            raw = (self.root / "data" / fn).read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), f"{fn} should be BOM-free UTF-8")
        out = self.run_cli("validate", "--scope", "data")
        self.assertTrue(out.startswith("VALID:"), out)

    def test_identity_retry_and_cross_paper_isolation(self):
        first = self.record()
        self.upsert(first)
        self.upsert(first)
        self.upsert(self.record(batch_id="batch-2", paper_no="第2套"))
        self.upsert(self.record(batch_id="batch-3", source_version="2026"))
        self.assertEqual(len(self.read_csv("questions.csv")), 3)
        self.assertEqual(len(self.read_csv("attempts.csv")), 3)
        self.upsert(self.record(batch_id="batch-4", subject="新思想", mapped_unit="章节 · 新思想 · 第一章 · 测试知识点", attempt_type="redo", redo_status="重做仍错"))
        q = self.read_csv("questions.csv")[0]
        self.assertEqual(q["question_id"], "模拟题|2027|模拟卷A|第1套|多选|17")
        self.assertEqual(q["subject"], "新思想")
        self.assertEqual(q["attempt_count"], "2")
        self.run_cli("validate", "--scope", "data")

    def test_evidence_confirmation_and_answer_gates_are_atomic(self):
        invalid = [
            dict(confirmed=False),
            dict(evidence_paths=[]),
            dict(question_text=""),
            dict(analysis=""),
            dict(paper_no=""),
            dict(source_version="27"),
            dict(performance="确定做对", my_answer="AC", root_cause="", lesson=""),
            dict(my_answer="Z"),
            dict(attempt_type="redo", redo_status="重做已对"),
        ]
        for update in invalid:
            with self.subTest(update=update):
                self.upsert(self.record(), self.record(question_no=18, **update), code=2)
                self.assertEqual(self.read_csv("questions.csv"), [])
                self.assertEqual(self.read_csv("attempts.csv"), [])

    def test_successful_redo_retains_history_and_export_summary_rules(self):
        # 1. Mock initial wrong -> included in summary
        self.upsert(self.record())
        # 2. Mock redo correct -> keeps old root_cause & lesson, correct attempt not added to summary
        self.upsert(self.record(batch_id="redo-1", attempt_type="redo", redo_status="重做已对", performance="确定做对", my_answer="AC", root_cause="", lesson="", analysis="", question_text=""))
        # 3. Mock redo wrong -> included in summary
        self.upsert(self.record(batch_id="redo-2", attempt_type="redo", redo_status="重做仍错", lesson="测试教训二"))
        # 4. Workbook initial wrong -> NOT included in summary
        self.upsert(self.record(batch_id="wb-1", source_kind="肖1000", source="肖1000", paper_no="", source_chapter="第一章", mapped_unit="1. 导论", lesson="习题集首次错"))
        # 5. Workbook redo wrong -> included in summary
        self.upsert(self.record(batch_id="wb-2", source_kind="肖1000", source="肖1000", paper_no="", source_chapter="第一章", mapped_unit="1. 导论", attempt_type="redo", redo_status="重做仍错", lesson="习题集二刷仍错"))
        # 6. Mock guessed correct -> NOT included
        self.upsert(self.record(batch_id="guess-1", question_no=19, performance="蒙对", my_answer="AC", lesson="蒙对教训"))

        out = self.run_cli("export-summary")
        self.assertIn("items=3", out)
        summary = (self.root / "data/summary.md").read_text(encoding="utf-8")
        self.assertIn("测试教训一", summary)
        self.assertIn("测试教训二", summary)
        self.assertIn("习题集二刷仍错", summary)
        self.assertNotIn("习题集首次错", summary)
        self.assertNotIn("蒙对教训", summary)

        q = self.read_csv("questions.csv")[0]
        self.assertEqual((q["attempt_count"], q["wrong_count"]), ("3", "2"))
        self.run_cli("update-redo", "--question-id", q["question_id"], "--status", "重做已对", code=2)
        self.run_cli("validate", "--scope", "data")

    def test_current_event_is_required_for_current_affairs(self):
        self.upsert(self.record(subject="时政", mapped_unit="教材外时政专题 · 测试事件"), code=2)
        context = "测试事件；测试日期；测试主体；对应事实。来源：https://example.invalid/event"
        self.upsert(self.record(subject="时政", mapped_unit="教材外时政专题 · 测试事件", event_context=context))
        self.assertEqual(self.read_csv("attempts.csv")[0]["event_context"], context)
        self.run_cli("validate", "--scope", "data")

    def test_mock_chapter_gate_and_generic_prefix(self):
        for bad in ("", "待确认", "马原第二章待核实"):
            with self.subTest(bad=bad):
                self.upsert(self.record(mapped_unit=bad), code=2)
                self.assertEqual(self.read_csv("questions.csv"), [])
        self.upsert(self.record(mapped_unit="政治背诵 · 马原 · 第二章 唯物辩证法 · 测试"))
        self.assertEqual(len(self.read_csv("questions.csv")), 1)
        self.run_cli("validate", "--scope", "data")

    def frozen_batch(self):
        folder = self.root / "inbox/模拟题错题/2027 模拟卷A/第1套"
        folder.mkdir(parents=True)
        for name in ("one.jpg", "two.jpg"):
            (folder / name).write_bytes(name.encode())
        args = ("freeze-mock", "--folder", folder, "--source-version", "2027", "--source", "模拟卷A", "--paper-no", "第1套", "--date", "2026-11-17")
        manifest = json.loads(self.run_cli(*args))
        self.assertEqual(manifest, json.loads(self.run_cli(*args)))
        for number, name in ((17, "one.jpg"), (18, "two.jpg")):
            self.upsert(self.record(batch_id=manifest["batch_id"], question_no=number, evidence_paths=[str(folder / name)]))
        manifest["items"] = [
            dict(files=[name], question_id=q["question_id"], resolution="saved", confirmed=True)
            for q, name in zip(self.read_csv("questions.csv"), ("one.jpg", "two.jpg"))
        ]
        return folder, manifest

    def save_manifest(self, manifest):
        path = self.root / "manifest.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        return path

    def test_archive_gates_frozen_integrity_and_retry(self):
        folder, manifest = self.frozen_batch()
        self.run_cli("archive-mock", "--input", self.save_manifest(manifest), code=2)
        manifest["confirmed_complete"] = True
        manifest["items"][1]["resolution"] = "pending"
        self.run_cli("archive-mock", "--input", self.save_manifest(manifest), code=2)
        manifest["items"][1]["resolution"] = "saved"
        (folder / "one.jpg").write_bytes(b"changed")
        self.run_cli("archive-mock", "--input", self.save_manifest(manifest), code=2)
        (folder / "one.jpg").write_bytes(b"one.jpg")
        (folder / "late.jpg").write_bytes(b"later arrival")
        self.run_cli("archive-mock", "--input", self.save_manifest(manifest))
        self.assertEqual([p.name for p in folder.iterdir()], ["late.jpg"])
        destination = self.root / "processed" / manifest["batch_id"]
        self.assertTrue((destination / "batch.json").exists())
        self.run_cli("archive-mock", "--input", self.save_manifest(manifest))

    def test_archive_rolls_back_on_write_error(self):
        folder, manifest = self.frozen_batch()
        manifest["confirmed_complete"] = True
        original = (self.root / "data/questions.csv").read_bytes()
        with patch.object(self.module, "write_two_csv_atomic", side_effect=OSError("test failure")):
            with self.assertRaises(OSError), contextlib.redirect_stdout(io.StringIO()):
                self.module.cmd_archive_mock(argparse.Namespace(input=str(self.save_manifest(manifest))))
        self.assertEqual((folder / "one.jpg").read_bytes(), b"one.jpg")
        self.assertFalse((self.root / "processed" / manifest["batch_id"]).exists())
        self.assertEqual((self.root / "data/questions.csv").read_bytes(), original)

    def test_stats_and_weak_commands(self):
        self.upsert(self.record())
        self.assertIn("马原", self.run_cli("stats") + self.run_cli("weak", "--by", "concept", "--top", "3"))

    def test_custom_workbook_coexists_and_update_redo_warns(self):
        # Issue #4 P2-2: copying valid 肖1000 record and changing only source + batch_id works,
        # and custom workbooks coexist with 肖1000 on the same chapter + question number.
        xiao = self.record(
            batch_id="xiao-1", source_kind="肖1000", source="肖1000", paper_no="",
            source_chapter="第一章", mapped_unit="1. 导论", question_no=1, lesson="肖1000教训",
        )
        custom_copied = dict(xiao, batch_id="custom-1", source="自编习题集", lesson="自编书教训")
        custom_omitted = dict(
            xiao, batch_id="custom-2", source="腿姐刷题计划", source_kind="", lesson="腿姐教训",
        )
        self.upsert(xiao, custom_copied, custom_omitted)
        qs = self.read_csv("questions.csv")
        self.assertEqual(len(qs), 3)
        by_src = {q["source"]: q for q in qs}
        self.assertEqual(by_src["肖1000"]["source_kind"], "肖1000")
        self.assertEqual(by_src["自编习题集"]["source_kind"], "习题集")
        self.assertEqual(by_src["腿姐刷题计划"]["source_kind"], "习题集")
        self.run_cli("validate", "--scope", "data")

        # Issue #4 P2-3: update-redo warns and export-summary flags status_only_redo without inventing lessons.
        upd_out = self.run_cli("update-redo", "--question-id", by_src["肖1000"]["question_id"], "--status", "重做仍错", "--date", "2026-11-18")
        self.assertIn("export-summary", upd_out)
        exp_out = self.run_cli("export-summary")
        self.assertIn("items=0", exp_out)
        self.assertIn("status_only_redo=1", exp_out)
        summary_md = (self.root / "data/summary.md").read_text(encoding="utf-8")
        self.assertIn("待补录重做证据", summary_md)
        self.assertNotIn("**肖1000教训**", summary_md)
        # Full redo upsert enters formal summary
        redo = dict(xiao, batch_id="xiao-redo-1", attempt_type="redo", redo_status="重做仍错", lesson="完整重做教训", seen_date="2026-11-19")
        self.upsert(redo)
        exp_out2 = self.run_cli("export-summary")
        self.assertIn("items=1", exp_out2)
        self.assertIn("status_only_redo=0", exp_out2)
        self.assertIn("**完整重做教训**", (self.root / "data/summary.md").read_text(encoding="utf-8"))

    def test_chronology_weak_root_cause_and_later_status_only_redo(self):
        # Workbook: Nov 1 initial wrong (记忆不准), Nov 3 redo wrong (审题失误)
        base_wb = self.record(
            batch_id="wb-1", source_kind="习题集", source="自编习题集", paper_no="",
            source_chapter="第一章", mapped_unit="1. 导论", qtype="单选", question_no=1,
            my_answer="A", correct_answer="B", performance="单选误选", root_cause="记忆不准",
            lesson="初错教训", seen_date="2026-11-01",
        )
        redo_nov3 = dict(
            base_wb, batch_id="wb-2", attempt_type="redo", redo_status="重做仍错",
            my_answer="C", root_cause="审题失误", lesson="3日重做教训", seen_date="2026-11-03",
        )
        self.upsert(base_wb, redo_nov3)
        # Backdated Nov 2 right must be rejected and redo-list still contains the question
        back_nov2 = dict(
            base_wb, batch_id="wb-back", attempt_type="redo", redo_status="重做已对",
            my_answer="B", performance="确定做对", root_cause="", lesson="", seen_date="2026-11-02",
        )
        self.upsert(back_nov2, code=2)
        self.run_cli("update-redo", "--question-id", base_wb["question_id"] if "question_id" in base_wb else self.read_csv("questions.csv")[0]["question_id"], "--status", "重做已对", "--date", "2026-11-02", code=2)
        self.assertIn("重做仍错", self.run_cli("redo-list"))
        # Same-day mock chronology: 18:00 wrong -> 08:00 right must be rejected
        mock_18 = self.record(
            batch_id="mk-18", seen_date="2026-11-04", timestamp="2026-11-04T18:00:00",
            paper_no="第2套", performance="多选漏选", my_answer="A", correct_answer="AC",
        )
        mock_08 = dict(
            mock_18, batch_id="mk-08", attempt_type="redo", redo_status="重做已对",
            timestamp="2026-11-04T08:00:00", performance="确定做对", my_answer="AC", root_cause="", lesson="",
        )
        self.upsert(mock_18)
        self.upsert(mock_08, code=2)
        # weak --by root-cause counts per attempt: 记忆不准=2 (wb initial + mock_18), 审题失误=1 (wb redo)
        weak_out = self.run_cli("weak", "--by", "root-cause", "--top", "10")
        self.assertIn("记忆不准: 题目 2，错误次数 2，重复错题 0，总作答 2", weak_out)
        self.assertIn("审题失误: 题目 1，错误次数 1，重复错题 0，总作答 1", weak_out)
        # Nov 5 status-only update-redo after Nov 3 full redo must keep Nov 3 lesson AND flag status_only_redo=1
        wb_qid = [q["question_id"] for q in self.read_csv("questions.csv") if q["source"] == "自编习题集"][0]
        self.run_cli("update-redo", "--question-id", wb_qid, "--status", "重做仍错", "--date", "2026-11-05")
        exp = self.run_cli("export-summary")
        self.assertIn("status_only_redo=1", exp)
        self.assertIn("**3日重做教训**", (self.root / "data/summary.md").read_text(encoding="utf-8"))

    def test_existing_workbook_rejects_second_initial_and_keeps_idempotency(self):
        wb1 = self.record(
            batch_id="init-nov1", source_kind="习题集", source="自编习题集", paper_no="",
            source_chapter="第二章", mapped_unit="2. 认识论", qtype="单选", question_no=5,
            my_answer="A", correct_answer="B", performance="单选误选", root_cause="概念混淆",
            lesson="初错", seen_date="2026-11-01",
        )
        wb2 = dict(
            wb1, batch_id="redo-nov2", attempt_type="redo", redo_status="重做已对",
            my_answer="B", performance="确定做对", root_cause="", lesson="", seen_date="2026-11-02",
        )
        wb3_bad = dict(
            wb1, batch_id="init-nov3", my_answer="C", seen_date="2026-11-03", lesson="再次误选",
        )
        self.upsert(wb1, wb2)
        # Same batch_id replay stays idempotent
        self.assertIn("skipped_idempotent=1", self.upsert(wb1))
        # Second initial with new batch_id must be rejected
        self.upsert(wb3_bad, code=2)
        # Redo wrong brings question back into redo-list
        wb3_redo = dict(wb3_bad, attempt_type="redo", redo_status="重做仍错")
        self.upsert(wb3_redo)
        self.assertIn("重做仍错", self.run_cli("redo-list"))


if __name__ == "__main__":
    unittest.main()
