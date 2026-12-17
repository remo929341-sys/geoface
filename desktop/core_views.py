"""核心 11 视图（方案 06.1 / 14 阶段5）。

每个视图经注入的 DesktopFacade 取数（UI 不直接读写 JSON、不实现算法），
统一五态：loading / success / empty / partial / error。
评分双状态在 overview 与 report 并列展示（status + input_completeness_status，
SCORED+PROVISIONAL 按 D2 中性披露）。workbench 的停止任务为危险操作，二次确认。

纯新增模块，不改动任何现有业务代码。
"""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from desktop.view_models import DictTableModel, ScoreCardModel, DISCLOSURE_NEUTRAL

CORE_VIEW_IDS = frozenset({
    "overview", "engines", "competitors", "questions", "gaps", "channels",
    "facts", "plan", "workbench", "verify", "report",
})


class CoreView(QtWidgets.QWidget):
    """核心视图基类：标题 + 五态状态条 + 内容区 + 项目上下文重载钩子。"""

    def __init__(self, view_id: str, lang, facade, title: str):
        super().__init__()
        self.view_id = view_id
        self._lang = lang
        self.facade = facade
        self.slug: str | None = None
        self.state = "empty"
        self._title_text = title

        self._title = QtWidgets.QLabel()
        self._title.setObjectName("viewTitle")
        self._status = QtWidgets.QLabel()
        self._status.setObjectName("viewState")
        head = QtWidgets.QHBoxLayout()
        head.addWidget(self._title)
        head.addStretch(1)
        head.addWidget(self._status)

        self._content = QtWidgets.QWidget()
        self._content_layout = QtWidgets.QVBoxLayout(self._content)
        root = QtWidgets.QVBoxLayout(self)
        root.addLayout(head)
        root.addWidget(self._content, 1)

        self._build()
        self.retranslate()
        self._set_state("empty")

    # 子类实现：构建内容控件 + 从 facade 返回的数据填充 + 声明列名
    def _build(self) -> None:
        pass

    def _fetch(self) -> object:
        """返回 (rows, columns) 或由子类自行填充；无项目时基类拦截。"""
        return [], []

    def _render(self, data: object) -> None:
        pass

    # ---------- 项目 / 状态 ----------
    def on_project_changed(self, slug: str | None) -> None:
        self.slug = slug
        self.reload()

    def reload(self) -> None:
        if not self.slug:
            self._set_state("empty")
            self._render(None)
            return
        self._set_state("loading")
        try:
            data = self._fetch()
            self._render(data)
            # _render 可显式设置 partial（如合法双状态并存）；未被子类改写时按数据判空。
            if self.state == "loading":
                if isinstance(data, list) and len(data) == 0:
                    self._set_state("empty")
                else:
                    self._set_state("success")
        except Exception as exc:  # noqa: BLE001  视图层不得把异常冒泡到 GUI 事件循环
            self._status.setToolTip(f"{type(exc).__name__}: {exc}")
            self._set_state("error")

    def _set_state(self, state: str) -> None:
        self.state = state
        label = {"loading": "加载中", "success": "正常", "empty": "无数据",
                 "partial": "部分数据", "error": "错误"}.get(state, state)
        self._status.setText(f"{self._lang.t(label)}" if hasattr(self._lang, "t") else label)

    def retranslate(self) -> None:
        self._title.setText(f"<h3>{self._lang.t(self._title_text)}</h3>")
        self._set_state(self.state)

    # ---------- 表格工具 ----------
    @staticmethod
    def _table(parent) -> tuple[QtWidgets.QTableView, DictTableModel]:
        view = QtWidgets.QTableView(parent)
        view.setObjectName("dataTable")
        view.setAlternatingRowColors(True)
        view.horizontalHeader().setStretchLastSection(True)
        model = DictTableModel([], [], parent)
        view.setModel(model)
        return view, model


class OverviewView(CoreView):
    """总览：项目指标卡 + 双状态评分卡 + 最近任务。"""

    def __init__(self, lang, facade):
        super().__init__("overview", lang, facade, "总览")

    def _build(self):
        self._cards = QtWidgets.QLabel()
        self._cards.setObjectName("overviewCards")
        self._cards.setWordWrap(True)
        self._score = QtWidgets.QLabel()
        self._score.setObjectName("scoreCard")
        self._score.setWordWrap(True)
        self._tasks, self._tasks_model = self._table(self)
        self._content_layout.addWidget(self._cards)
        self._content_layout.addWidget(self._score)
        self._content_layout.addWidget(QtWidgets.QLabel("最近任务"))
        self._content_layout.addWidget(self._tasks, 1)

    def _fetch(self):
        projects = self.facade.projects()
        return {"projects": projects, "project": self.facade.project(self.slug),
                "score": self.facade.score(self.slug)}

    def _render(self, data):
        if not data:
            self._cards.setText("")
            self._score.setText("")
            self._tasks_model.set_rows([])
            return
        projects = data["projects"]
        self._cards.setText(f"项目数：{len(projects)}")
        card = ScoreCardModel.from_score(data["score"])
        if card is None:
            self._score.setText(self._lang.t("该项目暂无评分"))
        else:
            # 双状态并列，不合并；合法并存组合按 D2 中性披露
            self._score.setText(
                f"status={card.status} ｜ input_completeness_status={card.input_completeness_status}\n"
                f"{card.disclosure()}")
            if card.status and card.input_completeness_status and card.status.upper() != card.input_completeness_status.upper():
                self._set_state("partial")
        rows = data["project"].get("tasks", [])[-12:]
        self._tasks_model.set_rows(rows)


class EnginesView(CoreView):
    def __init__(self, lang, facade):
        super().__init__("engines", lang, facade, "引擎表现")

    def _build(self):
        self._table_view, self._model = self._table(self)
        self._content_layout.addWidget(self._table_view, 1)

    def _fetch(self):
        return self.facade.analytics(self.slug).get("engines", [])

    def _render(self, data):
        self._model.set_rows(list(data or []))


class CompetitorsView(CoreView):
    def __init__(self, lang, facade):
        super().__init__("competitors", lang, facade, "竞品对比")

    def _build(self):
        self._table_view, self._model = self._table(self)
        self._content_layout.addWidget(self._table_view, 1)

    def _fetch(self):
        cfg = self.facade.config(self.slug) if hasattr(self.facade, "config") else {}
        return {"competitors": cfg.get("competitors", []),
                "analytics": self.facade.analytics(self.slug).get("competitors", [])}

    def _render(self, data):
        if not data:
            self._model.set_rows([])
            return
        rows = data["competitors"] if data["competitors"] else data["analytics"]
        # 单一项目上下文：每行标注当前 slug，杜绝竞品上下文串用
        norm = [({"project": self.slug} | r) if isinstance(r, dict) else {"value": r} for r in rows]
        self._model.set_rows(norm)


class QuestionsView(CoreView):
    def __init__(self, lang, facade):
        super().__init__("questions", lang, facade, "问题库")

    def _build(self):
        self._table_view, self._model = self._table(self)
        self._content_layout.addWidget(self._table_view, 1)

    def _fetch(self):
        return {"analyses": self.facade.analyses(self.slug),
                "questions": self.facade.analytics(self.slug).get("questions", [])}

    def _render(self, data):
        if not data:
            self._model.set_rows([])
            return
        rows = data["questions"] or data["analyses"]
        norm = [r if isinstance(r, dict) else {"question": r} for r in rows]
        self._model.set_rows(norm)


class GapsView(CoreView):
    def __init__(self, lang, facade):
        super().__init__("gaps", lang, facade, "差距分析")

    def _build(self):
        self._table_view, self._model = self._table(self)
        self._content_layout.addWidget(self._table_view, 1)

    def _fetch(self):
        return {"block_gap": self.facade.project(self.slug).get("audit", {}).get("block_gap", []),
                "health": self.facade.analytics(self.slug).get("health", {}),
                "experiments": self.facade.experiments(self.slug)}

    def _render(self, data):
        if not data:
            self._model.set_rows([])
            return
        rows = data["block_gap"] or data["experiments"]
        norm = [r if isinstance(r, dict) else {"gap": r} for r in rows]
        self._model.set_rows(norm)


class ChannelsView(CoreView):
    def __init__(self, lang, facade):
        super().__init__("channels", lang, facade, "渠道")

    def _build(self):
        self._table_view, self._model = self._table(self)
        self._note = QtWidgets.QLabel()
        self._note.setWordWrap(True)
        self._content_layout.addWidget(self._note)
        self._content_layout.addWidget(self._table_view, 1)

    def _fetch(self):
        cfg = self.facade.config(self.slug) if hasattr(self.facade, "config") else {}
        return {"platforms": cfg.get("platforms", []),
                "distribution": self.facade.project(self.slug).get("distribution", {})}

    def _render(self, data):
        if not data:
            self._model.set_rows([])
            return
        rows = [r if isinstance(r, dict) else {"platform": r} for r in data["platforms"]]
        self._model.set_rows(rows)
        self._note.setText("外部发布仍逐篇人工确认（本视图只读呈现渠道状态）")


class FactsView(CoreView):
    def __init__(self, lang, facade):
        super().__init__("facts", lang, facade, "事实/实体")

    def _build(self):
        self._text = QtWidgets.QPlainTextEdit()
        self._text.setObjectName("factsText")
        self._text.setReadOnly(True)
        self._table_view, self._model = self._table(self)
        self._content_layout.addWidget(self._text, 2)
        self._content_layout.addWidget(self._table_view, 1)

    def _fetch(self):
        return {"text": self.facade.facts_text(self.slug) or "",
                "factcheck": self.facade.factcheck(self.slug)}

    def _render(self, data):
        if not data:
            self._text.setPlainText("")
            self._model.set_rows([])
            return
        self._text.setPlainText(data["text"][:20000])
        self._model.set_rows(data["factcheck"])


class PlanView(CoreView):
    def __init__(self, lang, facade):
        super().__init__("plan", lang, facade, "计划")

    def _build(self):
        self._table_view, self._model = self._table(self)
        self._table_view.setObjectName("planTable")
        self._content_layout.addWidget(self._table_view, 1)

    def _fetch(self):
        return self.facade.project(self.slug).get("tasks", [])

    def _render(self, data):
        self._model.set_rows(list(data or []))


class WorkbenchView(CoreView):
    """工作台：任务表 + 日志面板 + 启动/停止（危险操作二次确认）。"""

    def __init__(self, lang, facade):
        super().__init__("workbench", lang, facade, "工作台")

    def _build(self):
        bar = QtWidgets.QHBoxLayout()
        self._btn_run = QtWidgets.QPushButton("发起任务")
        self._btn_stop = QtWidgets.QPushButton("停止任务")
        self._btn_refresh = QtWidgets.QPushButton("刷新")
        self._btn_run.clicked.connect(self._on_run)
        self._btn_stop.clicked.connect(self._on_stop)
        self._btn_refresh.clicked.connect(self.reload)
        bar.addWidget(self._btn_run)
        bar.addWidget(self._btn_stop)
        bar.addWidget(self._btn_refresh)
        bar.addStretch(1)
        self._content_layout.addLayout(bar)
        self._table_view, self._model = self._table(self)
        self._table_view.setObjectName("jobTable")
        self._log = QtWidgets.QPlainTextEdit()
        self._log.setObjectName("jobLog")
        self._log.setReadOnly(True)
        self._table_view.clicked.connect(self._on_row_clicked)
        self._content_layout.addWidget(self._table_view, 2)
        self._content_layout.addWidget(self._log, 1)

    def _fetch(self):
        return self.facade.tasks(self.slug)

    def _render(self, data):
        if not data:
            self._model.set_rows([])
            return
        self._model.set_rows(data.get("jobs", []))
        running = data.get("running")
        if running:
            log = self.facade.task_log(running, 0)
            self._log.setPlainText((log.get("log") or "")[:20000])

    def _on_row_clicked(self, index):
        row = self._model.rows[index.row()]
        jid = row.get("id") or row.get("task_id")
        if jid:
            log = self.facade.task_log(jid, 0)
            self._log.setPlainText((log.get("log") or "")[:20000])

    def _on_run(self):
        if not self.slug:
            return
        actions = self.facade.actions()
        items = list(actions.keys()) if isinstance(actions, dict) else list(actions)
        action, ok = QtWidgets.QInputDialog.getItem(self, "发起任务", "选择任务动作", items, 0, False)
        if ok and action:
            self.facade.start_task(self.slug, action, {})
            self.reload()

    def _on_stop(self):
        if not self.slug:
            return
        running = self.facade.tasks(self.slug).get("running")
        if not running:
            return
        # 危险操作二次确认（方案 5.2）
        ans = QtWidgets.QMessageBox.question(
            self, "确认停止", f"确认停止任务 {running}？",
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.No)
        if ans == QtWidgets.QMessageBox.StandardButton.Yes:
            self.facade.stop_task(running)
            self.reload()


class VerifyView(CoreView):
    def __init__(self, lang, facade):
        super().__init__("verify", lang, facade, "验证")

    def _build(self):
        self._table_view, self._model = self._table(self)
        self._content_layout.addWidget(self._table_view, 1)

    def _fetch(self):
        return self.facade.project(self.slug).get("verify_history", [])

    def _render(self, data):
        self._model.set_rows(list(data or []))


class ReportView(CoreView):
    """报告：报告列表 + 预览 + 双状态评分摘要（并列展示）。"""

    def __init__(self, lang, facade):
        super().__init__("report", lang, facade, "报告")

    def _build(self):
        self._score = QtWidgets.QLabel()
        self._score.setObjectName("reportScoreCard")
        self._score.setWordWrap(True)
        self._table_view, self._model = self._table(self)
        self._table_view.setObjectName("reportTable")
        self._preview = QtWidgets.QPlainTextEdit()
        self._preview.setObjectName("reportPreview")
        self._preview.setReadOnly(True)
        self._table_view.clicked.connect(self._on_row_clicked)
        self._content_layout.addWidget(self._score)
        self._content_layout.addWidget(self._table_view, 1)
        self._content_layout.addWidget(self._preview, 2)

    def _fetch(self):
        return {"files": self.facade.files(self.slug),
                "score": self.facade.score(self.slug)}

    def _render(self, data):
        if not data:
            self._model.set_rows([])
            return
        card = ScoreCardModel.from_score(data["score"])
        if card is None:
            self._score.setText(self._lang.t("该项目暂无评分"))
        else:
            self._score.setText(
                f"status={card.status} ｜ input_completeness_status={card.input_completeness_status}\n"
                f"{card.disclosure()}")
            if card.status and card.input_completeness_status and card.status.upper() != card.input_completeness_status.upper():
                self._set_state("partial")
        rows = []
        for kind, names in data["files"].items():
            for name in names:
                rows.append({"kind": kind, "name": name, "path": f"{kind}/{name}"})
        self._model.set_rows(rows)

    def _on_row_clicked(self, index):
        path = self._model.rows[index.row()].get("path")
        if path:
            text = self.facade.report_preview(self.slug, path)
            self._preview.setPlainText((text or "")[:20000])


_VIEW_CLASSES = {
    "overview": OverviewView, "engines": EnginesView, "competitors": CompetitorsView,
    "questions": QuestionsView, "gaps": GapsView, "channels": ChannelsView,
    "facts": FactsView, "plan": PlanView, "workbench": WorkbenchView,
    "verify": VerifyView, "report": ReportView,
}


def make_view(view_id: str, lang, facade):
    """视图工厂：核心 11 视图返回真实视图；非核心返回 None（由主框架用占位页兜底）。"""
    cls = _VIEW_CLASSES.get(view_id)
    return cls(lang, facade) if cls else None
