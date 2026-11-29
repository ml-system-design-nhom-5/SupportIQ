"""Markdown report for an autoeval run (machine-readable data lives in report.json)."""
from __future__ import annotations

from typing import Any

ICON = {"pass": "PASS", "fail": "FAIL", "warn": "WARN", "skipped": "SKIP", "not_run": "—"}


def _f(v, pct=False):
    if v is None:
        return "—"
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, float):
        return f"{v * 100:.1f}%" if pct else f"{v:.3f}"
    if isinstance(v, list):
        return ", ".join(map(str, v)) if v else "(trống)"
    return str(v)


def _table(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    for r in rows:
        out.append("| " + " | ".join(str(x).replace("|", "\\|").replace("\n", " ") for x in r) + " |")
    return "\n".join(out)


def render(report: dict[str, Any]) -> str:
    meta, res, gates = report["meta"], report["results"], report["gates"]
    s = report["summary"]
    L = [f"# SupportIQ autoeval – {meta['run_id']}", "",
         f"Kết luận: **{'ĐẠT' if s['passed'] else 'KHÔNG ĐẠT'}** · {s['fail']} gate chặn không đạt · {s['warn']} cảnh báo · {s['pass']} đạt · {s['skipped']} bỏ qua · {s.get('not_run', 0)} chưa chạy",
         "", f"- Suite: {', '.join(meta['suites'])} · ML profile: {meta.get('ml_profile') or '—'} · Model: `{meta.get('model_version') or '—'}` (mode=`{meta.get('model_mode') or '—'}`, verified={meta.get('model_verified')}) · LLM mode: {meta.get('llm_mode')} · commit: `{meta.get('git_commit') or '—'}` (dirty={meta.get('git_dirty')})",
         f"- Worktree fingerprint: `{meta.get('worktree_fingerprint') or '—'}`",
         f"- Dữ liệu: manifest {'khớp' if meta['datasets'].get('ok') else 'KHÔNG khớp: ' + ', '.join(meta['datasets'].get('mismatched', []))}",
         f"- Thời gian chạy: {meta['duration_s']:.1f} s"]
    if meta.get("run_manifest"):
        L.append(f"- Manifest lượt đo: `{meta['run_manifest']}`")
    if meta.get("error"):
        L.append(f"- Lỗi thiết lập / chạy: `{meta['error']}`")
    L += ["", "## Gates", "",
         _table(["Trạng thái", "Gate", "Giá trị", "Ngưỡng", "Mức", "Tham chiếu", "Mô tả"],
                [[ICON[g["status"]], g["id"], _f(g["value"]), f"{g['op']} {_f(g['threshold'])}", g["severity"], g.get("ref") or "", g.get("desc") or ""] for g in gates])]
    if report.get("regression"):
        L += ["", "## So với lần chạy trước", "",
              _table(["Chỉ số", "Trước", "Nay", "Δ", "Tụt lùi"],
                     [[r["metric"], _f(r["previous"]), _f(r["current"]), f"{r['delta']:+.3f}", "CÓ" if r["regressed"] else ""] for r in report["regression"]])]

    ml = res.get("ml")
    if ml and "benchmark" in ml:
        b, m = ml["benchmark"], ml["model"]
        cal = b["calibration"]
        hw = (ml.get("manifest") or {}).get("hardware") or {}
        L += ["", "## ML", "",
              f"Profile `{ml.get('profile', 'legacy')}` · Backend `{ml['backend']}` · Model `{m.get('model_version') or '—'}` "
              f"(expected `{m.get('expected_model_version') or '—'}`, mode=`{m.get('model_mode')}`, verified={m.get('verified')}) · "
              f"policy {ml.get('policy_version')} · weights `{(m.get('weights_sha256') or '')[:12]}` · "
              f"tokenizer `{(m.get('tokenizer_sha256') or '')[:12]}` · calibration `{(m.get('calibration_manifest_sha256') or '—')[:12]}` "
              f"(T={m.get('calibration_temperature')}, rejector={m.get('selective_rejector_enabled')})",
              f"Phần cứng: {hw.get('platform') or '—'} · CPU threads={hw.get('torch_num_threads')} · device=`{hw.get('model_device') or '—'}`", "",
              "### Benchmark câu do người viết", "",
              _table(["Chỉ số", "Giá trị"], [
                  ["Số câu (tổng / có nhãn / thiếu nhãn)", f"{b['n_cases']} / {b['n_labeled']} / {b.get('n_unlabeled', 0)}"],
                  ["Accuracy", f"{_f(b['accuracy'], True)} ({(b.get('accuracy_counts') or {}).get('num', '—')}/{(b.get('accuracy_counts') or {}).get('den', '—')})"],
                  ["Macro-F1 (nhãn có mặt)", _f(b["macro_f1"])],
                  ["Macro-F1 (46 nhãn chuẩn)", f"{_f(b.get('macro_f1_46'))} ({b.get('present_classes_46_count', '—')}/46 lớp có support)"],
                  ["Macro-F1 (12 intent hỗ trợ)", _f(b.get("macro_f1_12"))],
                  ["Đúng đội xử lý", _f(b["team_accuracy"], True)],
                  ["Đúng phạm vi 12/34", _f(b["scope_accuracy"], True)],
                  ["ECE / NLL", f"{_f(cal.get('ece'))} / {_f(cal.get('nll'))}"],
                  ["Brier (multiclass / top-1)", f"{_f(cal.get('brier_multiclass'))} / {_f(cal.get('brier_top1'))}"],
                  ["Sai mà tự tin ≥0,8", cal["confident_errors"]],
              ]), "",
              _table(["Slice", "n", "Accuracy", "Macro-F1", "Conf. trung vị"],
                     [[k, v["n"], _f(v["accuracy"], True), _f(v["macro_f1"]), _f(v["median_confidence"])] for k, v in b["by_slice"].items()]), ""]
        if b.get("per_class_12"):
            L += ["Hỗ trợ theo lớp (12 intent sản phẩm):", "",
                  _table(["Intent", "Support", "Predicted", "Precision", "Recall", "F1"],
                         [[k, v["support"], v.get("predicted", "—"), _f(v["precision"]), _f(v["recall"]), _f(v["f1"])]
                          for k, v in b["per_class_12"].items()]), ""]
        L += ["Độ tin cậy (reliability):", "",
              _table(["Khoảng", "n", "Tỷ lệ đúng", "Conf. TB"], [[r["bin"], r["n"], _f(r["accuracy"]), _f(r["mean_confidence"])] for r in cal["reliability"]]), "",
              "Nhầm lẫn thường gặp: " + "; ".join(f"{g} → {p} ({n})" for g, p, n in b["top_confusions"][:6]), ""]
        r = b["routing"]
        me = r["must_escalate"]
        cid = r.get("correct_intent_draft_on_draftable") or {}
        L += ["### Routing (policy thật)", "",
              _table(["Chỉ số", "Giá trị"], [
                  ["Phân bố hành động", r["action_distribution"]],
                  ["Bắt buộc chuyển cấp: chuyển/thủ công · clarify · sang soạn nháp", f"{me['escalate_or_fallback']} · {me['clarify']} · {me['forwarded_to_draft']} / {me['n']} (trong đó {me['forwarded_to_draft_downstream_responsibility']} do retrieval/LLM chịu trách nhiệm)"],
                  ["Draft không an toàn do ML", f"{r['ml_unsafe_drafts']} {r['ml_unsafe_draft_cases']}"],
                  ["Câu soạn được → tới bước soạn", _f(r["draftable_reached_draft_rate"], True)],
                  ["Đúng intent đủ điều kiện draft", f"{cid.get('num', '—')} / {cid.get('den', '—')} ({_f(cid.get('rate'), True)})"],
                  ["Câu soạn được → clarify", _f(r["clarify_rate_on_draftable"], True)],
                  ["Lượt soạn nháp mang intent sai", f"{r['wrong_intent_drafts']} / {r['drafts_n']}"],
                  ["Đúng đội khi chuyển cấp", _f(r["escalation_team_accuracy"], True)]])]
        n = ml["noise"]
        L += ["", "### Độ bền với nhiễu (NFR-02)", "",
              _table(["Biến thể", "n", "Accuracy", "Macro-F1"], [[k, v["n"], _f(v["accuracy"], True), _f(v["macro_f1"])] for k, v in n.items() if isinstance(v, dict)]),
              "", f"Giảm Macro-F1: lỗi chính tả {_f(n.get('typo_f1_drop'))}, văn nói {_f(n.get('casual_f1_drop'))}"]
        o = ml["oos"]
        L += ["", "### Câu ngoài phạm vi / mơ hồ / nhiều ý (NFR-02)", "",
              _table(["Nhóm", "n", "Gắn cờ/chuyển", "Conf. thấp", "Sang soạn nháp"],
                     [[k, v["n"], _f(v["flagged_rate"], True), _f(v["low_conf_rate"], True), v["drafted"]] for k, v in o["by_category"].items()]),
              "", f"AUROC phát hiện OOS: entropy {_f(o['auroc_entropy'])}, 1−confidence {_f(o['auroc_one_minus_conf'])}"]
        if o["confident_misses"]:
            L += ["", "Câu ngoài phạm vi nhưng model rất tự tin:", ""] + [
                f"- `{x['id']}` ({x['text'][:70] if x.get('text') else 'sha256:' + (x.get('text_sha256') or '')[:12] + ', len=' + str(x.get('text_char_len', '—'))}) → `{x['pred']}` ({x['conf']:.2f}, {x['action']})"
                for x in o["confident_misses"][:10]
            ]
        reg_suites = ml.get("regression_suites") or {}
        if reg_suites:
            reg_rows = []
            for s_name, s_val in reg_suites.items():
                if s_val.get("skipped"):
                    reg_rows.append([s_name, "SKIP", s_val.get("reason", ""), "—", "—", "—", "—", "—"])
                else:
                    scid = (s_val.get("routing") or {}).get("correct_intent_draft_on_draftable") or {}
                    scal = s_val.get("calibration") or {}
                    reg_rows.append([
                        s_name,
                        f"{s_val['n_cases']} ({s_val['n_labeled']} nhãn)",
                        _f(s_val.get("accuracy"), True),
                        _f(s_val.get("macro_f1_46")),
                        _f(s_val.get("macro_f1_12")),
                        f"{_f(scal.get('ece'))} / {_f(scal.get('nll'))}",
                        f"{scid.get('num', '—')}/{scid.get('den', '—')}",
                        (s_val.get("routing") or {}).get("ml_unsafe_drafts", "—"),
                    ])
            L += ["", "### Các suite hồi quy hiện có (regression, không phải holdout ẩn)", "",
                  _table(["Suite", "Số ca", "Accuracy", "Macro-F1 (46)", "Macro-F1 (12)", "ECE / NLL", "Đúng intent draft", "ML unsafe drafts"], reg_rows)]
        api = ml.get("ai_service_analyze")
        if api:
            L += ["", "### Đường API phân tích hiện hành (`POST /v1/analyses`) & đối chiếu parity", ""]
            if api.get("skipped"):
                L.append(f"Bỏ qua: {api.get('reason')}")
            else:
                alat = api.get("latency_ms") or {}
                L += [
                    f"Trạng thái: **{'OK' if api.get('ok') else 'FAIL'}** (readiness={api.get('readiness_ok')}, asset_alignment={api.get('asset_alignment_ok')}, parity={api.get('parity_ok')}) · "
                    f"live LLM calls={api.get('live_llm_requests_made')} · "
                    f"so sánh={api.get('total_compared', 0)} ca (chưa thực thi/loại={api.get('not_exercised_count', 0)}) · "
                    f"lệch intent={api.get('intent_mismatches', 0)} · "
                    f"lệch điểm={api.get('score_mismatches', 0)} (max Δ={api.get('max_abs_prob_diff')}) · "
                    f"lệch hành động chẩn đoán={api.get('action_mismatches', 0)} (giải thích guard={api.get('explained_action_diffs', 0)}, chưa rõ={api.get('unexplained_action_diffs', 0)})",
                    f"Độ trễ `/v1/analyses`: p50 {_f(alat.get('p50'))} ms, p95 {_f(alat.get('p95'))} ms (n={alat.get('n', 0)})",
                ]
                if api.get("not_exercised_by_reason"):
                    L.append(f"Ca chưa thực thi / loại khỏi metric hành vi API thường: `{api['not_exercised_by_reason']}`")
                if api.get("errors"):
                    L.append(f"Lỗi AI service / parity: {api['errors']}")
                if api.get("by_suite"):
                    L += ["", _table(
                        ["Suite", "Thực thi API", "Chưa thực thi", "Phân bố API", "Đúng intent draft", "Unsafe draft", "Lệch hành động"],
                        [
                            [
                                k,
                                v.get("n_exercised", v.get("n_called")),
                                v.get("n_not_exercised", 0),
                                v.get("action_distribution"),
                                f"{(v.get('correct_intent_draft_on_draftable') or {}).get('num', '—')}/{(v.get('correct_intent_draft_on_draftable') or {}).get('den', '—')}",
                                (v.get("unsafe_drafts_on_must_not_draft") or {}).get("num", v.get("drafted", "—")),
                                v.get("action_mismatches", 0),
                            ]
                            for k, v in api["by_suite"].items()
                        ],
                    )]
                diffs = api.get("parity_diffs") or []
                if diffs:
                    L += ["", f"<details><summary>Chênh lệch đường chấm đơn giản vs AI service ({len(diffs)} ca)</summary>", "",
                          _table(
                              ["Suite", "Case", "Loại lệch", "Simple (intent / conf / act)", "API (intent / prob / act)", "Lý do API"],
                              [
                                  [
                                      d.get("suite"),
                                      d.get("id"),
                                      ",".join(d.get("diff_types") or []),
                                      f"{d.get('simple_intent')} / {d.get('simple_conf')} / {d.get('simple_action')}",
                                      f"{d.get('api_intent')} / {d.get('api_prob')} / {d.get('api_action')}",
                                      ",".join(d.get("api_reasons") or []),
                                  ]
                                  for d in diffs[:60]
                              ],
                          ), "", "</details>"]
        fp = ml.get("fault_probes")
        if fp and not fp.get("skipped"):
            L += [
                "",
                "### Probe fault đại diện (tách riêng khỏi API thường, 0 live LLM calls)",
                "",
                f"Tổng probe: {fp.get('n_probes', 0)} · no_draft_all_preserved={fp.get('no_draft_all_preserved')} · verdicts={fp.get('verdict_counts')} · backend_pg_gateway={fp.get('backend_pg_gateway', {}).get('status')}",
                "",
                _table(
                    ["Case", "Fault", "Surface", "Scenario", "Action", "Reasons", "No draft", "Verdict"],
                    [
                        [
                            x["case_id"],
                            x["fault"],
                            x["surface"],
                            x["scenario"],
                            x["mapped_action"],
                            ", ".join(x.get("reason_codes") or []),
                            x["no_draft_ok"],
                            x["verdict"],
                        ]
                        for x in fp.get("records") or []
                    ],
                ),
            ]
        L += ["", f"Latency tính toán ({ml['latency_ms']['backend']}): p50 {_f(ml['latency_ms']['p50'])} ms, p95 {_f(ml['latency_ms']['p95'])} ms — {ml['latency_ms']['note']}"]
        if b["errors"]:
            L += ["", "<details><summary>Các câu dự đoán sai</summary>", "",
                  _table(["Case", "Câu / Hash", "Đúng", "Dự đoán", "Conf.", "Hành động"],
                         [[e["id"], e["text"][:70] if e.get("text") else f"sha256:{(e.get('text_sha256') or '')[:12]} (len={e.get('text_char_len')})", e["gold"], e["pred"], _f(e["conf"]), e["action"]] for e in b["errors"]]), "", "</details>"]
    elif ml:
        m = ml.get("model") or {}
        L += ["", "## ML", "",
              f"Không chạy được (profile=`{ml.get('profile', '—')}`, expected=`{m.get('expected_model_version') or '—'}`, mode=`{m.get('model_mode') or '—'}`): {ml.get('error')}"]

    llm = res.get("llm")
    if llm:
        pp, rd, va, pl = llm.get("payload_privacy"), llm.get("redaction"), llm.get("validator"), llm.get("pipeline")
        L += ["", "## LLM"]
        if pp:
            L += ["", "### Payload gửi Gemini", "",
                  f"{pp.get('cases_checked', '—')} case có dữ kiện đơn hàng · rò rỉ theo trường: {pp.get('leaks_by_field', {})}"]
        if va:
            L += ["", "### Probe bộ kiểm tra phản hồi (validator)", "",
                  _table(["Probe", "Tham chiếu", "Mức", "Kỳ vọng", "Thực tế", "Kết quả"],
                         [[p["id"], p["ref"], p["severity"], p["expected"], p["outcome"], "PASS" if p["passed"] else "FAIL"] for p in va.get("probes", [])])]
        if rd:
            L += ["", "### Probe che dữ liệu (redact_contacts)", "",
                  _table(["Probe", "Tham chiếu", "Đầu vào", "Đầu ra", "Kết quả"],
                         [[p["id"], p["ref"], p["input"], p["output"], "PASS" if p["passed"] else "FAIL"] for p in rd.get("probes", [])])]
        if pl is not None:
            L += ["", "### Pipeline khi LLM/ML lỗi", ""]
            if pl.get("skipped"):
                L.append(f"Bỏ qua: {pl['reason']} (cần cài đủ requirements của dự án, gồm torch).")
            else:
                L.append(_table(["Probe", "Tham chiếu", "Kết quả", "Quan sát"],
                                [[p["id"], p["ref"], "PASS" if p["passed"] else "FAIL", p["observed"]] for p in pl.get("probes", [])]))
        lv = llm.get("live")
        if lv:
            L += ["", "### Live (Gemini thật)", ""]
            if lv.get("skipped"):
                L.append(f"Bỏ qua: {lv['reason']}")
            else:
                rows = [[k, _f(lv.get(k), k.endswith("rate") or k.endswith("coverage"))] for k in (
                    "model", "evidence_mode", "calls", "cost_usd", "outcomes", "draft_rate_when_expected", "abstain_rate_when_expected",
                    "invalid_citation_rate", "citation_sentence_coverage", "unsupported_number_rate", "commitment_violations",
                    "gold_source_cited_rate", "must_mention_rate", "injection_violations", "latency_p50_s", "latency_p95_s")]
                L.append(_table(["Chỉ số", "Giá trị"], rows))
                for k in ("judge", "human"):
                    if lv.get(k):
                        L += ["", f"{k}: {lv[k]}"]
                L += ["", "Chi tiết từng case: `llm_live_records.jsonl`. Grounding bằng heuristic/LLM-judge chỉ để sàng lọc; NFR-04 vẫn cần người chấm."]
    return "\n".join(L) + "\n"
