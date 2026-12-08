"""Local evidence for the selected snapshot, including explicit passive cavity inputs."""
from copy import deepcopy
from PySide6 import QtWidgets as W
from backend.app.performance.evidence import compare_claims, passive_mode, quantities


class EvidencePanel(W.QWidget):
    def __init__(self):
        super().__init__()
        layout = W.QVBoxLayout(self)
        self.text = W.QPlainTextEdit(readOnly=True)
        layout.addWidget(self.text)
        box = W.QGroupBox("无源FP腔模（可选，本机计算）")
        form = W.QFormLayout(box)
        self.controls = []
        for label in ("腔长（μm）", "相位折射率", "纵模阶数", "参数来源或假设"):
            edit = W.QLineEdit()
            edit.textChanged.connect(self.clear_mode)
            form.addRow(label, edit)
            self.controls.append(edit)
        self.mode_status = W.QLabel()
        calc = W.QPushButton("计算该阶腔模")
        calc.clicked.connect(self.calculate_mode)
        form.addRow(calc, self.mode_status)
        layout.addWidget(box)
        self.cavity_box = box
        self.mode = None
        self.data = {}
        self.source_id = None

    def clear_mode(self):
        self.mode = None
        self.mode_status.clear()

    def calculate_mode(self):
        self.clear_mode()
        try:
            length, index, order, basis = (e.text().strip() for e in self.controls)
            if not basis:
                raise ValueError("请填写腔参数来源或假设")
            self.mode = passive_mode(float(length), float(index), int(order))
            self.mode["basis"] = basis
            self.mode_status.setText(f"{self.mode['value']:.6g}nm · 无源腔共振")
        except (ValueError, OverflowError):
            self.mode_status.setText("请核对正腔长、折射率、整数阶数和参数来源")

    def update_result(self, context, analysis, materials):
        if self.source_id != context["fingerprint"]:
            self.source_id = context["fingerprint"]
            for control in self.controls:
                control.clear()
            self.clear_mode()
        self.cavity_box.setVisible(context["kind"] != "figure")
        rows = quantities(context)
        claims = compare_claims(analysis.report if analysis.source == "cloud_structured" else None,
                                rows, analysis.cloud_text if analysis.source == "cloud_text" else "")
        fields = []
        for material in materials:
            for key, item in (material.get("field_evidence") or {}).items():
                fields.append(dict(material=material["material"], field=key, value=material.get(key), **item))
        self.data = dict(snapshot=self.source_id, analysis_source=analysis.source, local_quantities=rows,
                         structured_claims=claims, material_fields=fields)
        lines = ["本机可复算指标"]
        lines.extend(f"{r['name']}　{r['value']:.7g}{r['unit']}　{r['scope']}（{r['source']}）" for r in rows)
        if not rows:
            lines.append("请在曲线统计或本地报告中查看当前区域的数据依据。")
        if analysis.source.startswith("cloud"):
            lines += ["", "AI数值核对（同名指标归一单位，允许0.1%舍入差，层数精确匹配）"]
            lines.extend(f"{c['name']}　{c['status']}" for c in claims)
            if not claims:
                lines.append("文本回答供解释参考，未逐项核对。可与上方本机值比较。")
        if context["kind"] != "figure":
            lines += ["", "实际激射条件待补：增益谱、注入条件、光学损耗及腔模匹配。"]
        if fields:
            kinds = {"reference":"参考来源","estimate":"估算","placeholder":"探索占位","user":"用户输入","unverified":"待核验"}
            lines += ["", "当前材料参数依据"]
            for f in fields:
                lines.append(f"{f['material']} · {f['field']}　{f['value']}　{ kinds.get(f.get('kind'),'待核验') }　{f.get('source','')}　{f.get('conditions','')}")
        self.text.setPlainText("\n".join(lines))

    def export(self):
        return dict(deepcopy(self.data), passive_cavity=deepcopy(self.mode))
