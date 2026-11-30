"""Independent public contract samples for the analysis and feedback workspace."""

C = {"conversation_id": "conversation"}
H = {**C, "handle": "result"}
V = {"artifact_id": "report", "expected_version": 1}
B = {**V, "title": "本次核对", "text": "依据本次执行。", "citations": ["c1"]}
F = {"id": "feedback", "version": 1, "reason": "核对登记的意见"}
S = {**C, "run_id": "run"}
ANALYSIS = {
    "analysis.open": ("L0", "agent.analyst.use", {**C, "attachment_id": "attachment"}),
    "analysis.compute": ("L0", "agent.analyst.use", {**H, "operation": {"op": "select", "columns": ["字段"]}}),
    "analysis.inspect": ("L0", "agent.analyst.use", H),
    "artifact.compose": ("L1", "artifact.create", {**H, "title": "核对报告"}),
    "artifact.confirm_large_detail": ("L2", "artifact.create", {**H, "title": "台账清单", "confirm": True}),
    "artifact.add_blocks": ("L1", "artifact.create", B),
    "artifact.update_block": ("L1", "artifact.create", {**B, "block_id": "block"}),
    "artifact.remove_block": ("L1", "artifact.create", {**V, "block_id": "block"}),
    "artifact.finalize": ("L1", "artifact.create", V),
    "artifact.share": ("L2", "artifact.create", V),
    "artifact.archive": ("L2", "artifact.create", V),
    "feedback.report_gap": ("L1", "feedback.create", {**S, "title": "补齐执行依据", "kind": "gap_rule"}),
    "feedback.list": ("L0", "feedback.create", {}),
    "feedback.convert": ("L2", "build.edit", F),
    "feedback.close": ("L2", "build.edit", {**F, "outcome": "dismissed"}),
    "event.list": ("L0", "artifact.read", {}),
    "cq.create_from_answer": ("L1", "feedback.create", {**S, "question": "是否超出合同金额", "receipt_id": "receipt"}),
}
