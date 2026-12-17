"""辅助 6 视图（方案 06.2 / 14 阶段6）。

samples / siteaudit / assets / settings / publishing / onboard。
每个视图经注入的 DesktopFacade 取数（UI 不直接读写业务 JSON、不实现算法），
统一五态：loading / success / empty / partial / error。

横切能力（危险写 / 密钥 / 发布 / 建项目）设计：
- 7 类危险动作统一走 confirm_dangerous() 二次确认后才调 facade，UI 不静默写入。
- SettingsView 密钥输入框 echoMode=Password；只显示"已配置/缺失"，不回显明文，
  不写 QSettings（QSettings 只由 theme.py 存 ui/theme、ui/lang 非秘密偏好）。
- PublishingView 逐篇发布：每篇独立按钮 + 二次确认；无后台自动发布。
- OnboardView 独立入口（不在 NAV），建项目成功后发 project_created 信号给主框架重载。
- 评分双状态：本阶段辅助视图不展示评分摘要，故不存在合并/隐藏 status 与
  input_completeness_status 的风险；如需展示必须复用 ScoreCardModel 中性披露。

纯新增模块，不改动任何现有业务代码。
"""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from desktop.view_models import DictTableModel

AUX_VIEW_IDS = frozenset({
    "samples", "siteaudit", "assets", "settings", "publishing", "onboard",
})


def _tr(lang, text: str) -> str:
    return lang.t(text) if hasattr(lang, "t") else text


class AuxView(QtWidgets.QWidget):
    """辅助视图基类：标题 + 五态状态条 + 内容区 + 项目上下文重载钩子。

    与 core_views.CoreView 同构，使主框架可用统一的 hasattr(on_project_changed) 分流。
    """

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

    # ---------- 子类实现 ----------
    def _build(self) -> None:
        pass

    def _fetch(self) -> object:
        return []

    def _render(self, data: object) -> None:
        pass

    # ---------- 项目 / 状态（与 CoreView 同构） ----------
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
            if self.state == "loading":
                if isinstance(data, list) and len(data) == 0:
                    self._set_state("empty")
                else:
                    self._set_state("success")
        except Exception as exc:  # noqa: BLE001  视图异常不冒泡到 GUI 事件循环
            self._status.setToolTip(f"{type(exc).__name__}: {exc}")
            self._set_state("error")

    def _set_state(self, state: str) -> None:
        self.state = state
        label = {"loading": "加载中", "success": "正常", "empty": "无数据",
                 "partial": "部分数据", "error": "错误"}.get(state, state)
        self._status.setText(_tr(self._lang, label))

    def retranslate(self) -> None:
        self._title.setText(f"<h3>{_tr(self._lang, self._title_text)}</h3>")
        self._set_state(self.state)

    # ---------- 通用工具 ----------
    @staticmethod
    def _table(parent) -> tuple[QtWidgets.QTableView, DictTableModel]:
        view = QtWidgets.QTableView(parent)
        view.setObjectName("dataTable")
        view.setAlternatingRowColors(True)
        view.horizontalHeader().setStretchLastSection(True)
        model = DictTableModel([], [], parent)
        view.setModel(model)
        return view, model

    def confirm_dangerous(self, action: str, detail: str = "") -> bool:
        """危险写操作统一二次确认。测试/证据可 patch 本方法避免弹窗。"""
        title = _tr(self._lang, "确认操作")
        text = f"{_tr(self._lang, '此操作将写入数据或对外发布，确认继续？')}\n\n{action}"
        if detail:
            text += f"\n{detail}"
        answer = QtWidgets.QMessageBox.question(
            self, title, text,
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No)
        return answer == QtWidgets.QMessageBox.Yes


class SamplesView(AuxView):
    """样本库：待复核列表 + 样本全文 + 人工复核提交（只追加 Annotation）。"""

    def __init__(self, lang, facade):
        super().__init__("samples", lang, facade, "样本库")

    def _build(self):
        self._pending, self._pending_model = self._table(self)
        self._pending.clicked.connect(self._on_pending_clicked)
        self._content_layout.addWidget(QtWidgets.QLabel(_tr(self._lang, "待人工复核（低置信度 / 部分 / 失败）")))
        self._content_layout.addWidget(self._pending, 1)
        self._full = QtWidgets.QPlainTextEdit()
        self._full.setReadOnly(True)
        self._full.setObjectName("sampleFull")
        self._content_layout.addWidget(QtWidgets.QLabel(_tr(self._lang, "样本原文")))
        self._content_layout.addWidget(self._full, 1)
        form = QtWidgets.QFormLayout()
        self._f_field = QtWidgets.QLineEdit()
        self._f_old = QtWidgets.QLineEdit()
        self._f_new = QtWidgets.QLineEdit()
        self._f_reason = QtWidgets.QLineEdit()
        form.addRow(_tr(self._lang, "字段"), self._f_field)
        form.addRow(_tr(self._lang, "原值"), self._f_old)
        form.addRow(_tr(self._lang, "新值"), self._f_new)
        form.addRow(_tr(self._lang, "原因"), self._f_reason)
        self._btn_review = QtWidgets.QPushButton(_tr(self._lang, "提交人工复核"))
        self._btn_review.setObjectName("btnSubmitReview")
        self._btn_review.clicked.connect(self._on_submit_review)
        self._content_layout.addLayout(form)
        self._content_layout.addWidget(self._btn_review)
        self._selected: dict = {}
        self._note = QtWidgets.QLabel()
        self._content_layout.addWidget(self._note)

    def _fetch(self):
        return self.facade.review_pending(self.slug)

    def _render(self, data):
        rows = data or []
        self._pending_model.set_rows(rows)
        if rows and not self._selected:
            self._select(rows[0])

    def _select(self, row: dict):
        self._selected = row
        key = row.get("sample_id") or row.get("analysis_id")
        text = ""
        if key:
            try:
                sample = self.facade.sample_get(self.slug, str(key)) or {}
                text = str(sample.get("text") or sample.get("raw") or sample.get("answer") or "")
            except Exception:  # noqa: BLE001
                text = ""
        self._full.setPlainText(text)

    def _on_pending_clicked(self, index):
        row = self._pending_model.rows[index.row()] if index.isValid() else None
        if row:
            self._select(row)

    def _on_submit_review(self):
        if not self.slug:
            return
        aid = self._selected.get("analysis_id")
        if not aid:
            self._note.setText(_tr(self._lang, "请先选择一条待复核项"))
            return
        payload = {
            "analysis_id": aid,
            "sample_key": self._selected.get("sample_id"),
            "field": self._f_field.text().strip(),
            "old_value": self._f_old.text().strip(),
            "new_value": self._f_new.text().strip(),
            "reason": self._f_reason.text().strip(),
        }
        detail = f"{payload['field']}: {payload['old_value']} → {payload['new_value']}"
        if not self.confirm_dangerous(_tr(self._lang, "提交人工复核（只追加审核留痕）"), detail):
            return
        try:
            self.facade.review_submit(self.slug, payload)
            self._note.setText(_tr(self._lang, "已提交，原始样本未被覆盖"))
            self.reload()
        except Exception as exc:  # noqa: BLE001
            self._note.setText(f"{_tr(self._lang, '提交失败')}: {exc}")


class SiteAuditView(AuxView):
    """站点审计：审计配置/进度/问题清单（只读，复用 project() 的 audit 段）。"""

    def __init__(self, lang, facade):
        super().__init__("siteaudit", lang, facade, "站点体检")

    def _build(self):
        self._summary = QtWidgets.QLabel()
        self._summary.setWordWrap(True)
        self._summary.setObjectName("auditSummary")
        self._issues, self._issues_model = self._table(self)
        self._content_layout.addWidget(self._summary)
        self._content_layout.addWidget(QtWidgets.QLabel(_tr(self._lang, "问题清单")))
        self._content_layout.addWidget(self._issues, 1)

    def _fetch(self):
        return self.facade.project(self.slug)

    def _render(self, data):
        audit = (data or {}).get("audit") or {}
        self._summary.setText(
            f"{_tr(self._lang, '平均分')}: {audit.get('avg_score')} · "
            f"{_tr(self._lang, '页面')}: {audit.get('page_count')} · "
            f"{_tr(self._lang, '站点')}: {(audit.get('site') or {}).get('host', '')}")
        issues = audit.get("site_issues") or audit.get("block_gap") or []
        self._issues_model.set_rows(issues if isinstance(issues, list) else [])


class AssetsView(AuxView):
    """资产：列表 + 全文查看 + 受控编辑（路径穿越校验 + 二次确认）。"""

    def __init__(self, lang, facade):
        super().__init__("assets", lang, facade, "部署资产")

    def _build(self):
        self._tree, self._tree_model = self._table(self)
        self._tree.clicked.connect(self._on_asset_clicked)
        self._content_layout.addWidget(self._tree, 1)
        self._editor = QtWidgets.QPlainTextEdit()
        self._editor.setObjectName("assetEditor")
        self._content_layout.addWidget(QtWidgets.QLabel(_tr(self._lang, "资产内容")))
        self._content_layout.addWidget(self._editor, 1)
        self._btn_save = QtWidgets.QPushButton(_tr(self._lang, "保存资产"))
        self._btn_save.setObjectName("btnAssetSave")
        self._btn_save.clicked.connect(self._on_save)
        self._content_layout.addWidget(self._btn_save)
        self._note = QtWidgets.QLabel()
        self._content_layout.addWidget(self._note)
        self._current: str | None = None

    def _fetch(self):
        return self.facade.asset_tree(self.slug)

    def _render(self, data):
        self._tree_model.set_rows(data or [])

    def _on_asset_clicked(self, index):
        row = self._tree_model.rows[index.row()] if index.isValid() else None
        if not row:
            return
        rel = row.get("path")
        try:
            content = self.facade.asset_read(self.slug, rel)
            self._editor.setPlainText(content.get("text", ""))
            self._current = rel
        except Exception as exc:  # noqa: BLE001  路径穿越/越权在此静默拒绝
            self._note.setText(f"{_tr(self._lang, '无法读取')}: {exc}")
            self._current = None

    def _on_save(self):
        if not self.slug or not self._current:
            self._note.setText(_tr(self._lang, "请先选择一份资产"))
            return
        if not self.confirm_dangerous(_tr(self._lang, "保存资产（写入工作区）"), self._current):
            return
        try:
            self.facade.asset_write(self.slug, self._current, self._editor.toPlainText())
            self._note.setText(_tr(self._lang, "已保存"))
        except Exception as exc:  # noqa: BLE001
            self._note.setText(f"{_tr(self._lang, '保存失败')}: {exc}")


class SettingsView(AuxView):
    """设置：项目非敏感配置 + 密钥（掩码、不回显、不进 QSettings）。"""

    def __init__(self, lang, facade):
        super().__init__("settings", lang, facade, "设置")

    def _build(self):
        self._cfg_note = QtWidgets.QLabel()
        form = QtWidgets.QFormLayout()
        self._f_name = QtWidgets.QLineEdit()
        self._f_market = QtWidgets.QLineEdit()
        form.addRow(_tr(self._lang, "品牌名"), self._f_name)
        form.addRow(_tr(self._lang, "市场"), self._f_market)
        self._btn_cfg = QtWidgets.QPushButton(_tr(self._lang, "保存配置"))
        self._btn_cfg.setObjectName("btnSaveConfig")
        self._btn_cfg.clicked.connect(self._on_save_config)

        self._secret_note = QtWidgets.QLabel()
        self._secret_note.setWordWrap(True)
        self._secret_key = QtWidgets.QComboBox()
        self._secret_val = QtWidgets.QLineEdit()
        self._secret_val.setEchoMode(QtWidgets.QLineEdit.Password)  # 密钥掩码，不回显
        self._secret_val.setObjectName("secretValue")
        sform = QtWidgets.QFormLayout()
        sform.addRow(_tr(self._lang, "配置项"), self._secret_key)
        sform.addRow(_tr(self._lang, "值（不回显）"), self._secret_val)
        self._btn_secret = QtWidgets.QPushButton(_tr(self._lang, "保存密钥到 .env"))
        self._btn_secret.setObjectName("btnSaveSecret")
        self._btn_secret.clicked.connect(self._on_save_secret)

        self._content_layout.addWidget(self._cfg_note)
        self._content_layout.addLayout(form)
        self._content_layout.addWidget(self._btn_cfg)
        self._content_layout.addWidget(self._secret_note)
        self._content_layout.addLayout(sform)
        self._content_layout.addWidget(self._btn_secret)
        self._cfg: dict = {}
        self._env_names: list[str] = []

    def _fetch(self):
        cfg = self.facade.config(self.slug)
        pub = self.facade.publish_info(self.slug) if hasattr(self.facade, "publish_info") else {}
        return cfg, pub

    def _render(self, data):
        if not data:
            return
        cfg, pub = data
        self._cfg = cfg or {}
        brand = self._cfg.get("brand") or {}
        self._f_name.setText(str(brand.get("name") or ""))
        self._f_market.setText(str(self._cfg.get("market") or ""))
        # 只收集凭证变量名（非值）；plus 常见引擎 Key 名
        names = []
        for p in (pub or {}).get("publishers", []):
            for n in p.get("env", []):
                if n not in names:
                    names.append(n)
        for n in ("GOOGLE_API_KEY", "OPENAI_API_KEY", "GEOLOOK_TOKEN"):
            if n not in names:
                names.append(n)
        self._env_names = names
        self._secret_key.clear()
        self._secret_key.addItems(names)
        missing = set()
        for p in (pub or {}).get("publishers", []):
            missing.update(p.get("missing", []))
        self._secret_note.setText(
            _tr(self._lang, "密钥只写入 .env（chmod 600），不写入 QSettings，不回显，不进日志。")
            + " " + _tr(self._lang, "当前缺失")
            + ": " + (", ".join(sorted(missing)) or "—"))

    def _on_save_config(self):
        if not self.slug:
            return
        cfg = dict(self._cfg)
        brand = dict(cfg.get("brand") or {})
        brand["name"] = self._f_name.text().strip()
        cfg["brand"] = brand
        cfg["market"] = self._f_market.text().strip()
        if not self.confirm_dangerous(_tr(self._lang, "保存项目配置"), self.slug or ""):
            return
        try:
            self.facade.save_config(self.slug, cfg)
            self._cfg_note.setText(_tr(self._lang, "配置已保存"))
        except Exception as exc:  # noqa: BLE001
            self._cfg_note.setText(f"{_tr(self._lang, '保存失败')}: {exc}")

    def _on_save_secret(self):
        key = self._secret_key.currentText()
        val = self._secret_val.text()
        if not key or not val:
            self._secret_note.setText(_tr(self._lang, "请选择配置项并输入值"))
            return
        if not self.confirm_dangerous(_tr(self._lang, "保存密钥到 .env"), key):
            return
        try:
            self.facade.write_env({key: val})
            self._secret_val.clear()  # 保存后立即清空，永远不留存明文
            self._secret_note.setText(f"{_tr(self._lang, '已写入 .env')}: {key}")
        except Exception as exc:  # noqa: BLE001
            self._secret_note.setText(f"{_tr(self._lang, '保存失败')}: {exc}")


class PublishingView(AuxView):
    """发布渠道：渠道状态（凭证名非值）+ 逐篇发布（每篇确认）+ 历史记录。"""

    def __init__(self, lang, facade):
        super().__init__("publishing", lang, facade, "发布渠道")

    def _build(self):
        self._pubs, self._pubs_model = self._table(self)
        self._content_layout.addWidget(QtWidgets.QLabel(_tr(self._lang, "渠道（缺凭证仅显示变量名）")))
        self._content_layout.addWidget(self._pubs, 1)
        controls = QtWidgets.QHBoxLayout()
        self._chapter = QtWidgets.QLineEdit()
        self._chapter.setPlaceholderText("content/xxx.md")
        self._chapter.setObjectName("publishPath")
        self._code = QtWidgets.QComboBox()
        controls.addWidget(self._chapter)
        controls.addWidget(self._code)
        self._btn_publish = QtWidgets.QPushButton(_tr(self._lang, "发布这一篇"))
        self._btn_publish.setObjectName("btnPublishOne")
        self._btn_publish.clicked.connect(self._on_publish)
        controls.addWidget(self._btn_publish)
        self._content_layout.addLayout(controls)
        self._records, self._records_model = self._table(self)
        self._content_layout.addWidget(QtWidgets.QLabel(_tr(self._lang, "发布记录")))
        self._content_layout.addWidget(self._records, 1)
        self._note = QtWidgets.QLabel()
        self._content_layout.addWidget(self._note)

    def _fetch(self):
        return self.facade.publish_info(self.slug)

    def _render(self, data):
        data = data or {}
        pubs = data.get("publishers", [])
        self._pubs_model.set_rows([
            {"渠道": p.get("name"), "代码": p.get("code"),
             "市场": p.get("market"), "缺失凭证": ", ".join(p.get("missing", [])) or "—"}
            for p in pubs])
        self._records_model.set_rows(data.get("records", []))
        current = self._code.currentText()
        codes = [p.get("code") for p in pubs]
        self._code.clear()
        self._code.addItems(codes)
        if current in codes:
            self._code.setCurrentText(current)

    def _on_publish(self):
        if not self.slug:
            return
        rel = self._chapter.text().strip()
        code = self._code.currentText()
        if not rel or not code:
            self._note.setText(_tr(self._lang, "请填写成稿路径并选择渠道"))
            return
        if not self.confirm_dangerous(_tr(self._lang, "发布到外部渠道（逐篇确认）"), f"{code} · {rel}"):
            return
        try:
            res = self.facade.publish_now(self.slug, code, rel)
            self._note.setText(str(res.get("error") or res.get("note") or _tr(self._lang, "已发布")))
            self.reload()
        except Exception as exc:  # noqa: BLE001
            self._note.setText(f"{_tr(self._lang, '发布失败')}: {exc}")


class OnboardView(AuxView):
    """新用户接入（独立入口，不在 NAV）：工作区选择 → 表单 → 配置检查 → 建项目。"""

    project_created = QtCore.Signal()

    def __init__(self, lang, facade):
        super().__init__("onboard", lang, facade, "新用户接入")

    def _build(self):
        self._ws = QtWidgets.QLabel()
        self._ws.setWordWrap(True)
        form = QtWidgets.QFormLayout()
        self._f_url = QtWidgets.QLineEdit()
        self._f_name = QtWidgets.QLineEdit()
        self._f_slug = QtWidgets.QLineEdit()
        self._f_market = QtWidgets.QComboBox()
        self._f_market.addItems(["cn", "global"])
        self._f_max = QtWidgets.QSpinBox()
        self._f_max.setRange(1, 500)
        self._f_max.setValue(50)
        form.addRow(_tr(self._lang, "站点 URL（可留空=无站点）"), self._f_url)
        form.addRow(_tr(self._lang, "品牌/商品名"), self._f_name)
        form.addRow(_tr(self._lang, "项目 slug（可留空）"), self._f_slug)
        form.addRow(_tr(self._lang, "市场"), self._f_market)
        form.addRow(_tr(self._lang, "最大页面数"), self._f_max)
        self._btn_check = QtWidgets.QPushButton(_tr(self._lang, "配置检查"))
        self._btn_check.setObjectName("btnOnboardCheck")
        self._btn_check.clicked.connect(self._on_check)
        self._btn_create = QtWidgets.QPushButton(_tr(self._lang, "创建项目"))
        self._btn_create.setObjectName("btnOnboardCreate")
        self._btn_create.clicked.connect(self._on_create)
        self._note = QtWidgets.QLabel()
        self._note.setWordWrap(True)
        self._content_layout.addWidget(self._ws)
        self._content_layout.addLayout(form)
        self._content_layout.addWidget(self._btn_check)
        self._content_layout.addWidget(self._btn_create)
        self._content_layout.addWidget(self._note)

    def _fetch(self):
        # onboard 不依赖单个项目；展示工作区路径（由 facade 暴露或默认）。
        root = getattr(self.facade, "_v1_root", lambda: None)()
        return str(root) if root else ""

    def _render(self, data):
        self._ws.setText(f"{_tr(self._lang, '工作区')}: {data or '—'}")

    def _payload(self) -> dict:
        return {
            "url": self._f_url.text().strip(),
            "name": self._f_name.text().strip(),
            "slug": self._f_slug.text().strip(),
            "market": self._f_market.currentText(),
            "max_pages": int(self._f_max.value()),
        }

    def _on_check(self):
        p = self._payload()
        problems = []
        if not p["url"] and not p["name"]:
            problems.append(_tr(self._lang, "无站点模式必须填写品牌/商品名"))
        if p["url"] and not p["url"].startswith(("http://", "https://")):
            problems.append(_tr(self._lang, "URL 需以 http:// 或 https:// 开头"))
        self._note.setText(
            _tr(self._lang, "配置检查通过") if not problems
            else _tr(self._lang, "需要修正") + ": " + "；".join(problems))

    def _on_create(self):
        p = self._payload()
        if not p["url"] and not p["name"]:
            self._note.setText(_tr(self._lang, "无站点模式必须填写品牌/商品名"))
            return
        if not self.confirm_dangerous(_tr(self._lang, "创建新项目（不覆盖已有项目）"),
                                     p["slug"] or p["name"]):
            return
        try:
            res = self.facade.create_project(
                p["url"], p["name"], p["slug"], p["market"], p["max_pages"])
            self._note.setText(_tr(self._lang, "项目已创建") + f": {res.get('slug', '')}")
            self.project_created.emit()  # 通知主框架重载项目选择器
        except Exception as exc:  # noqa: BLE001
            self._note.setText(f"{_tr(self._lang, '创建失败')}: {exc}")


_VIEW_CLASSES = {
    "samples": SamplesView,
    "siteaudit": SiteAuditView,
    "assets": AssetsView,
    "settings": SettingsView,
    "publishing": PublishingView,
    "onboard": OnboardView,
}


def make_aux_view(view_id: str, lang, facade):
    """辅助视图工厂：辅助 6 返回真实视图；其余返回 None（由主框架占位兜底）。"""
    cls = _VIEW_CLASSES.get(view_id)
    return cls(lang, facade) if cls else None
