"""Align main-question grades to exact historical author labels with provenance."""
import argparse
import json
from pathlib import Path


def calculate(items):
    comparable = [item for item in items if item["author_label"] in {"accepted", "rejected"}]
    counts = {key: 0 for key in ["true_accept", "true_reject", "false_accept", "false_reject"]}
    for item in comparable:
        actual, predicted = item["author_label"], item["diagnostic_prediction"]
        if actual == "accepted":
            counts["true_accept" if predicted == "accepted" else "false_reject"] += 1
        else:
            counts["true_reject" if predicted == "rejected" else "false_accept"] += 1
    def divide(value, total):
        return value / total if total else None
    return {"unit": "main_question", "binary_cases": len(comparable),
            "borderline_excluded": sum(i["author_label"] == "borderline" for i in items),
            "confusion": counts,
            "agreement": divide(counts["true_accept"] + counts["true_reject"], len(comparable)),
            "failure_detection_rate": divide(counts["true_reject"], counts["true_reject"] + counts["false_accept"]),
            "accepted_recognition_rate": divide(counts["true_accept"], counts["true_accept"] + counts["false_reject"]),
            "disagreements": [i for i in comparable if i["author_label"] != i["diagnostic_prediction"]]}


def main(args):
    diagnostics = json.loads(args.diagnostics.read_text(encoding="utf-8"))
    items = diagnostics["items"]
    provenance = "retrospective_assistant_scores_with_author_feedback_known"
    if args.grades:
        grades = [json.loads(line) for line in args.grades.read_text(encoding="utf-8").splitlines() if line.strip()]
        if any(row["mode"] != "live" for row in grades):
            raise ValueError("Stub scores cannot be used as semantic calibration evidence")
        mapping = {row["item_id"]: row for row in grades}
        if len(mapping) != len(grades):
            raise ValueError("Duplicate grade identities")
        if set(mapping) - {item["question_id"] for item in items}:
            raise ValueError("Unknown graded question")
        merged = []
        for item in items:
            grade = mapping.get(item["question_id"])
            if grade and grade.get("input_sha256") != item["judge_input_sha256"]:
                raise ValueError("Grade input fingerprint mismatch")
            if grade and grade["status"] == "valid":
                merged.append({**item, "diagnostic_prediction": "accepted" if min(grade["grade"]["scores"].values()) >= 2 else "rejected",
                               "fresh_scores": grade["grade"]["scores"],
                               "grade_trace_id": grade["trace_id"], "author_feedback_known_to_archived_rater": None})
        items = merged
        provenance = "fresh_grader_outputs_compared_with_historical_author_labels_on_development_set"
    metrics = {"provenance": provenance, "prediction_rule": "all four rubric scores >= 2",
               "prediction_unit": "rubric-derived acceptance proxy", "total_source_cases": len(diagnostics["items"]),
               "graded_cases": len(items), **calculate(items)}
    args.output.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    context = ("本轮使用新模型评分对照历史作者标签。材料为已反复用于开发的20篇，评分器泛化仍需独立样本验证。"
               if args.grades else "历史助手评分曾接触作者反馈，因此本轮历史统计属于回顾性诊断。正式模型评委效果需使用新评分验证。")
    report = ["# 主问题评分校准诊断", "", f"来源状态为{provenance}。", "",
              "采用预先声明的诊断映射，四项分数均至少2分时预测接受。该映射用于检查分数与作者体验的关系。",
              context, "",
              f"有二元作者标签的样本为{metrics['binary_cases']}篇，勉强接受单列{metrics['borderline_excluded']}篇。",
              f"混淆计数为{json.dumps(metrics['confusion'], ensure_ascii=False)}。", "",
              "| 案例 | 作者判断 | 分数映射 |", "| --- | --- | --- |"]
    for item in metrics["disagreements"]:
        report.append(f"| {item['case_id']} | {item['author_label']} | {item['diagnostic_prediction']} |")
    report += ["", "分歧包括评价目标差异与评分误差，需要逐例解释。原始评价与最新评价继续按输出和时间分别保存。"]
    args.output.with_suffix(".md").write_text("\n".join(report) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in metrics.items() if k != "disagreements"}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--diagnostics", type=Path, required=True)
    parser.add_argument("--grades", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    main(parser.parse_args())
