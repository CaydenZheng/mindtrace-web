"""Prepare blinded main-question reviews and validate exported author annotations."""
import argparse
import hashlib
import json
from pathlib import Path


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def prepare(archive, output):
    output.mkdir(parents=True, exist_ok=False)
    dataset = {r["case_id"]: r for r in jsonl(archive / "dataset.jsonl")}
    questions = jsonl(archive / "evaluation/questions.jsonl")
    annotations = jsonl(archive / "evaluation/annotations.jsonl")
    by_version = {(q["case_id"], q["template_version"]): q for q in questions if q["position"] == "main"}
    scores = {}
    for filename in ["baseline_scores_v1.1_retrospective.jsonl", "candidate34_scores_v1.1.jsonl"]:
        for row in jsonl(archive / filename):
            for question in row["questions"]:
                scores[(row["run_id"], row["case_id"], question["index"])] = question
    items, jobs, diagnostics = [], [], []
    for case_id, case in dataset.items():
        pair = [by_version[(case_id, version)] for version in ["3.2", "3.4"]]
        if int(hashlib.sha256(case_id.encode()).hexdigest(), 16) % 2:
            pair.reverse()
        items.append({"case_id": case_id, "content": case["record_create"]["content"],
                      "options": [{"question_id": q["question_id"], "text": q["text"]} for q in pair]})
        baseline = by_version[(case_id, "3.2")]
        label = next(a["label"] for a in annotations if a["unit"] == "main_question" and a["question_ids"] == [baseline["question_id"]])
        saved = scores[(baseline["run_id"], case_id, 0)]
        prediction = "accepted" if min(saved["scores"]) >= 2 else "rejected"
        diagnostics.append({"case_id": case_id, "question_id": baseline["question_id"],
                            "author_label": label, "archived_scores": saved["scores"],
                            "diagnostic_prediction": prediction, "reason": saved["reason"],
                            "author_feedback_known_to_archived_rater": True})
        jobs.append({"item_id": baseline["question_id"], "case_id": case_id,
                     "source": case["record_create"]["content"], "question": baseline["text"]})
        diagnostics[-1]["judge_input_sha256"] = digest(jobs[-1])
    bundle = {"schema_version": "1.0", "role": "development", "unit": "main_question_pair",
              "items": items, "source_dataset_sha256": hashlib.sha256((archive / "dataset.jsonl").read_bytes()).hexdigest()}
    bundle["bundle_id"] = digest(bundle)
    (output / "review_bundle.json").write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    (output / "judge_jobs.json").write_text(json.dumps({"schema_version": "1.0", "role": "development",
        "allowed_uses": ["evaluation", "judge_calibration"], "items": jobs}, ensure_ascii=False, indent=2), encoding="utf-8")
    (output / "historical_diagnostics.json").write_text(json.dumps({
        "status": "retrospective_non_independent", "prediction_rule": "all four archived scores >= 2",
        "rule_purpose": "diagnostic mapping chosen before calculating agreement; not a validated acceptance grader",
        "items": diagnostics}, ensure_ascii=False, indent=2), encoding="utf-8")
    render(bundle, output / "review.html")
    return bundle


def render(bundle, path):
    payload = json.dumps(bundle, ensure_ascii=False).replace("<", "\\u003c")
    template = (Path(__file__).parent / "review_template.html").read_text(encoding="utf-8")
    if bundle.get("unit") == "output_set_pair":
        template = template.replace("主问题复核", "整组问题比较")
        template = template.replace("只评价当前展示的主问题。", "比较主问题与延伸问题组成的整组输出。左右回答意愿可选。")
        template = template.replace("左侧问题", "左侧问题组").replace("右侧问题", "右侧问题组")
        template = template.replace("两条问题比较", "两组问题比较")
        template = template.replace('<option value="tie">差不多</option>', '<option value="tie">差不多</option><option value="mixed">各有优点</option>')
        template = template.replace("'tie','both_bad'", "'tie','mixed','both_bad'")
        template = template.replace(".muted{", "#left,#right{white-space:pre-wrap;overflow-wrap:anywhere}.muted{")
    elif bundle.get("unit") == "single_question_pair":
        template = template.replace("主问题复核", "单问题复核").replace("主问题。", "单个问题。")
    path.write_text(template.replace("__REVIEW_DATA__", payload), encoding="utf-8")


def validate_annotations(bundle, submission):
    if submission.get("schema_version") != "1.0" or submission.get("bundle_id") != bundle["bundle_id"]:
        raise ValueError("Review bundle/version mismatch")
    known = {item["case_id"]: item for item in bundle["items"]}
    seen = set()
    validated = []
    for row in submission.get("items", []):
        case_id = row.get("case_id")
        if case_id not in known or case_id in seen:
            raise ValueError("Unknown or duplicate case")
        seen.add(case_id)
        expected = [q["question_id"] for q in known[case_id]["options"]]
        if row.get("question_ids") != expected:
            raise ValueError("Question identity/order mismatch")
        ratings = row.get("acceptance")
        if not isinstance(ratings, list) or len(ratings) != 2 or any(r not in [None, "accepted", "borderline", "rejected"] for r in ratings):
            raise ValueError("Invalid absolute labels")
        allowed = [None, "left", "right", "tie", "both_bad"]
        if bundle.get("unit") == "output_set_pair":
            allowed.append("mixed")
        if row.get("preference") not in allowed:
            raise ValueError("Invalid preference")
        if not isinstance(row.get("comment", ""), str):
            raise ValueError("Comment must be text")
        validated.append({"case_id": case_id, "question_ids": expected, "acceptance": ratings,
                          "preference": row.get("preference"), "comment": row.get("comment", ""),
                          "unit": bundle.get("unit", "main_question_pair"), "rater": "author"})
    return {"schema_version": "1.0", "bundle_id": bundle["bundle_id"], "role": bundle["role"],
            "items": validated, "missing_cases": sorted(set(known) - seen)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("prepare")
    create.add_argument("--archive", type=Path, required=True)
    create.add_argument("--output", type=Path, required=True)
    accept = commands.add_parser("import")
    accept.add_argument("--bundle", type=Path, required=True)
    accept.add_argument("--submission", type=Path, required=True)
    accept.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "prepare":
        result = prepare(args.archive, args.output)
        print(json.dumps({"bundle_id": result["bundle_id"], "cases": len(result["items"])}))
    else:
        result = validate_annotations(load(args.bundle), load(args.submission))
        with args.output.open("x", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2)
        print(json.dumps({"imported": len(result["items"]), "missing": len(result["missing_cases"])}))
