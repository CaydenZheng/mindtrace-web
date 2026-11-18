import copy
import json
import unittest

from calibrate import calculate
from judge import validate_grade
from review import validate_annotations


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.bundle = {"schema_version": "1.0", "bundle_id": "frozen", "role": "development", "items": [
            {"case_id": "P01", "options": [{"question_id": "old"}, {"question_id": "new"}]},
            {"case_id": "P02", "options": [{"question_id": "a"}, {"question_id": "b"}]}]}
        self.submission = {"schema_version": "1.0", "bundle_id": "frozen", "items": [
            {"case_id": "P01", "question_ids": ["old", "new"], "acceptance": ["accepted", None],
             "preference": None, "comment": ""}]}

    def test_partial_review_keeps_missing_labels(self):
        result = validate_annotations(self.bundle, self.submission)
        self.assertEqual(result["missing_cases"], ["P02"])
        self.assertIsNone(result["items"][0]["acceptance"][1])

    def test_question_reordering_is_rejected(self):
        altered = copy.deepcopy(self.submission)
        altered["items"][0]["question_ids"].reverse()
        with self.assertRaises(ValueError):
            validate_annotations(self.bundle, altered)

    def test_duplicates_and_unknown_labels_are_rejected(self):
        altered = copy.deepcopy(self.submission)
        altered["items"].append(altered["items"][0])
        with self.assertRaises(ValueError):
            validate_annotations(self.bundle, altered)
        altered = copy.deepcopy(self.submission)
        altered["items"][0]["acceptance"][0] = "new_is_better"
        with self.assertRaises(ValueError):
            validate_annotations(self.bundle, altered)

    def test_calibration_excludes_borderline_and_reports_failure_detection(self):
        rows = [{"author_label": "accepted", "diagnostic_prediction": "accepted"},
                {"author_label": "rejected", "diagnostic_prediction": "accepted"},
                {"author_label": "borderline", "diagnostic_prediction": "rejected"}]
        result = calculate(rows)
        self.assertEqual(result["binary_cases"], 2)
        self.assertEqual(result["agreement"], .5)
        self.assertEqual(result["failure_detection_rate"], 0)
        self.assertIsNone(calculate([])["agreement"])

    def test_semantic_evidence_must_match_input(self):
        item = {"source": "今天加班。", "question": "加班让你想到什么？"}
        grade = {"scores": dict.fromkeys("FRCE", 2), "evidence": {
            dimension: {"source_quote": "加班", "question_quote": "加班", "reason": "相关"} for dimension in "FRCE"}}
        self.assertEqual(validate_grade(json.dumps(grade), item), grade)
        grade["evidence"]["F"]["source_quote"] = "不存在的事实"
        with self.assertRaises(ValueError):
            validate_grade(json.dumps(grade), item)

    def test_boolean_is_not_a_score(self):
        grade = {"scores": dict.fromkeys("FRCE", True), "evidence": dict.fromkeys("FRCE", {})}
        with self.assertRaises(ValueError):
            validate_grade(json.dumps(grade), {"source": "", "question": "问题？"})


if __name__ == "__main__":
    unittest.main()
