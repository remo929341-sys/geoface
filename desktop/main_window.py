"""GeoLook 原生主框架 QMainWindow（方案 05 / 06 / 14 阶段4）。

结构：顶部（项目选择器 + 任务/设置/帮助）｜左侧分组导航（16 NAV）｜
中心 QStackedWidget（17 视图）｜状态栏四段。主题/语言切换接 ThemeManager/LangManager。

边界：本阶段只注册视图"框架页"（标题 + 迁移状态标识 + 项目上下文占位），
真实数据与操作闭环留待阶段5/6；项目选择器只读，不实现项目创建（ProjectService 无 create）。
业务层调用走 ProjectService.list()，不复制业务算法、不建第二套 Repository。
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

# 兼容两种运行形态：源码（仓库根在 sys.path）与 frozen（入口由 app.py 处理 sys.path）
_REPO_ROOT = Path(__file__).resolve().parents[1]
_SCRIPTS = _REPO_ROOT / "scripts"
# services/ 等位于 scripts/ 下；桌面从仓库根启动，须纳入 path 否则软导入失败、
# 项目选择器静默为空（阶段4测试注入 mock 掩盖了此问题）。
for _p in (str(_REPO_ROOT), str(_SCRIPTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from desktop import nav_model
from desktop.theme import LangManager, ThemeManager
from desktop.stylesheet import build_qss  # UI-F2：全局 QSS 注入
from desktop.core_views import make_view
from desktop.aux_views import make_aux_view  # 阶段6：辅助 6 视图工厂

try:
    from services.project_service import ProjectService
except Exception:  # noqa: BLE001  服务层缺失不阻断框架构建（测试可注入）
    ProjectService = None


class PlaceholderView(QtWidgets.QWidget):
    """视图框架页：标题 + 迁移状态标识 + 项目上下文占位。非空页面占位冒充完成。"""

    def __init__(self, view: nav_model.ViewDef, lang: LangManager):
        super().__init__()
        self.view_id = view.id
        self._lang = lang
        self._current_project_name: str | None = None
        self._title = QtWidgets.QLabel()
        self._title.setObjectName("viewTitle")
        self._badge = QtWidgets.QLabel()
        self._badge.setObjectName("viewBadge")
        self._context = QtWidgets.QLabel()
        self._context.setObjectName("viewContext")
        layout = QtWidgets.QVBoxLayout(self)
        layout.setAlignment(QtCore.Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self._title)
        layout.addWidget(self._badge)
        layout.addSpacing(12)
        layout.addWidget(self._context)
        layout.addStretch(1)
        self.retranslate()

    def retranslate(self) -> None:
        label = _VIEW_LABELS.get(self.view_id, self.view_id)
        self._title.setText(f"<h2>{self._lang.t(label)}</h2>")
        self._badge.setText(self._lang.t("待迁移"))
        if not self._current_project_name:
            self._context.setText(self._lang.t("未选择项目"))
        else:
            self._context.setText(f"{self._lang.t('当前项目')}：{self._current_project_name}")

    def set_project(self, name: str | None) -> None:
        self._current_project_name = name
        self.retranslate()


_VIEW_LABELS = {v.id: v.label for v in nav_model.VIEWS}


class MainWindow(QtWidgets.QMainWindow):
    """主窗口：16 NAV 分组导航 + 17 视图栈 + 项目选择器 + 状态栏 + 偏好切换。"""

    def __init__(self, theme: ThemeManager | None = None, lang: LangManager | None = None,
                 project_service=None, facade=None):
        super().__init__()
        self.setWindowTitle("GeoLook Desktop")
        self.resize(1180, 760)
        self._theme = theme or ThemeManager()
        self._lang = lang or LangManager()
        self._svc = project_service if project_service is not None else (
            ProjectService() if ProjectService else None)
        # 阶段5：核心视图经 facade 取数；未注入时延迟构造，保持阶段4测试可零依赖。
        self._facade = facade
        self._views: dict[str, QtWidgets.QWidget] = {}
        self._nav_items: dict[str, QtWidgets.QTreeWidgetItem] = {}
        self._current_slug: str | None = None

        self._build_ui()
        self._apply_theme()
        self._retranslate()
        self._load_projects()

    # ---------- 构建 ----------
    def _build_ui(self) -> None:
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        root = QtWidgets.QHBoxLayout(central)

        # 左侧分组导航
        self._nav = QtWidgets.QTreeWidget()
        self._nav.setObjectName("navTree")
        self._nav.setHeaderHidden(True)
        self._nav.setIndentation(12)
        self._nav.currentItemChanged.connect(self._on_nav_changed)
        root.addWidget(self._nav, 1)

        # 右侧：顶部栏 + 视图栈
        right = QtWidgets.QVBoxLayout()
        root.addWidget(_wrap(right), 4)

        top = QtWidgets.QHBoxLayout()
        right.addLayout(top)
        self._project_combo = QtWidgets.QComboBox()
        self._project_combo.setObjectName("projectCombo")
        self._project_combo.currentIndexChanged.connect(self._on_project_changed)
        top.addWidget(QtWidgets.QLabel(), 0)
        top.addWidget(self._project_combo, 1)

        self._btn_tasks = QtWidgets.QToolButton()
        self._btn_settings = QtWidgets.QToolButton()
        self._btn_help = QtWidgets.QToolButton()
        self._btn_theme = QtWidgets.QToolButton()
        self._btn_lang = QtWidgets.QToolButton()
        self._btn_onboard = QtWidgets.QToolButton()  # 阶段6：onboard 独立入口
        self._btn_onboard.setObjectName("btnOnboard")
        for b in (self._btn_tasks, self._btn_settings, self._btn_help,
                  self._btn_onboard, self._btn_theme, self._btn_lang):
            top.addWidget(b)
        self._btn_theme.clicked.connect(self._toggle_theme)
        self._btn_lang.clicked.connect(self._toggle_lang)
        self._btn_onboard.clicked.connect(lambda: self.navigate("onboard"))
        # UI-F2：补齐 3 颗空壳按钮（方案清单 ③）。只导航/本地关于，不联网、不写数据。
        self._btn_tasks.clicked.connect(lambda: self.navigate("workbench"))
        self._btn_settings.clicked.connect(lambda: self.navigate("settings"))
        self._btn_help.clicked.connect(self._show_help)

        # 中心视图栈：注册 17 视图（核心 11 用真实视图，辅助 6 留待阶段6）
        if self._facade is None:
            from desktop.facade import DesktopFacade
            self._facade = DesktopFacade()
        self._stack = QtWidgets.QStackedWidget()
        self._stack.setObjectName("viewStack")
        for v in nav_model.VIEWS:
            # 阶段6：核心 11 用 make_view，辅助 6 用 make_aux_view，均失败才占位兜底。
            page = make_view(v.id, self._lang, self._facade)
            if page is None:
                page = make_aux_view(v.id, self._lang, self._facade)
            if page is None:
                page = PlaceholderView(v, self._lang)
            if hasattr(page, "project_created"):
                page.project_created.connect(self._load_projects)  # onboard 建项目后重载选择器
            self._views[v.id] = page
            self._stack.addWidget(page)
        right.addWidget(self._stack, 1)

        # 状态栏四段
        sb = self.statusBar()
        self._st_ready = QtWidgets.QLabel()
        self._st_project = QtWidgets.QLabel()
        self._st_tasks = QtWidgets.QLabel()
        self._st_data = QtWidgets.QLabel()
        for w in (self._st_ready, self._st_project, self._st_tasks, self._st_data):
            sb.addWidget(w)
        self._st_tasks.setMinimumWidth(120)
        self._st_data.setMinimumWidth(180)

        self._build_nav()
        self._select_view("overview")

    def _build_nav(self) -> None:
        self._nav.clear()
        self._nav_items.clear()
        for group in nav_model.NAV_GROUPS:
            parent = QtWidgets.QTreeWidgetItem(self._nav)
            parent.setData(0, QtCore.Qt.ItemDataRole.UserRole, None)
            # UI-F2：分组头不可选（避免误触当视图），但保留 Enabled/展开能力；
            # 小字在本层设置（Qt QSS 无法只对一级 item 生效，widget 属性会波及子项）；
            # 子项 2px 选中竖条由 QSS（#navTree ::item:selected）负责。
            parent.setFlags(parent.flags() & ~QtCore.Qt.ItemFlag.ItemIsSelectable)
            _gfont = parent.font(0)
            _gfont.setPointSize(max(8, _gfont.pointSize() - 1))
            parent.setFont(0, _gfont)
            for vid in group.view_ids:
                child = QtWidgets.QTreeWidgetItem(parent)
                child.setData(0, QtCore.Qt.ItemDataRole.UserRole, vid)
                child.setFlags(child.flags() & ~QtCore.Qt.ItemFlag.ItemIsDropEnabled)
                self._nav_items[vid] = child
        self._nav.expandAll()

    # ---------- 数据 ----------
    def _load_projects(self) -> None:
        self._project_combo.clear()
        projects = []
        if self._svc is not None:
            try:
                projects = self._svc.list() or []
            except Exception:  # noqa: BLE001  服务异常不阻断框架，状态栏提示
                self._st_tasks.setText("project list error")
        self._project_combo.addItem(self._lang.t("未选择项目"), None)
        for p in projects:
            name = (p.get("brand") or {}).get("name") or p.get("slug") or "?"
            self._project_combo.addItem(f"{name}", p.get("slug"))

    # ---------- 交互 ----------
    def _on_nav_changed(self, current, previous) -> None:
        if current is None:
            return
        vid = current.data(0, QtCore.Qt.ItemDataRole.UserRole)
        if vid in self._views:
            self._select_view(vid)

    def _select_view(self, view_id: str) -> None:
        page = self._views.get(view_id)
        if page is None:
            return
        self._stack.setCurrentWidget(page)

    def navigate(self, view_id: str) -> bool:
        """供测试/外部调用：按视图 ID 跳转（含 onboard 独立入口）。"""
        page = self._views.get(view_id)
        if page is None:
            return False
        self._stack.setCurrentWidget(page)
        if view_id in self._nav_items:
            self._nav.setCurrentItem(self._nav_items[view_id])
        return True

    def current_view_id(self) -> str | None:
        w = self._stack.currentWidget()
        return getattr(w, "view_id", None)

    def _on_project_changed(self, index: int) -> None:
        slug = self._project_combo.itemData(index)
        self._current_slug = slug
        name = self._project_combo.itemText(index) if slug else None
        for page in self._views.values():
            # 核心视图用 on_project_changed(slug) 承担项目上下文并重载真实数据；
            # 辅助占位页只更新上下文文案。二者不可混调（不同钩子）。
            if hasattr(page, "on_project_changed"):
                page.on_project_changed(slug)
            else:
                page.set_project(name)
        self._st_project.setText(f"{self._lang.t('当前项目')}：{name}" if name else self._lang.t("未选择项目"))

    def _toggle_theme(self) -> None:
        nxt = "light" if self._theme.current == "dark" else "dark"
        self._theme.set_theme(nxt)
        self._apply_theme()

    def _toggle_lang(self) -> None:
        order = list(("zh", "en", "ja"))
        nxt = order[(order.index(self._lang.current) + 1) % len(order)]
        self._lang.set_lang(nxt)
        self._retranslate()

    # ---------- 呈现 ----------
    def _apply_theme(self) -> None:
        self.setPalette(self._theme.palette())
        # UI-F2：全局 QSS 随主题切换；current 只会是 dark/light（ThemeManager 约束），
        # 与 stylesheet.build_qss 的严格边界一致。
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_qss(self._theme.current))

    def _show_help(self) -> None:
        """本地关于/帮助框：只显示版本与入口说明，不联网、不写数据、不新增翻译键。"""
        version = "1.2.2"  # 与 packaging/geolook_setup.iss 的 MyAppVersion 一致
        QtWidgets.QMessageBox.information(
            self,
            self._lang.t("帮助"),
            f"GeoLook Desktop {version}\n\n"
            f"{self._lang.t('项目')}：{self._lang.t('选择项目')}\n"
            f"{self._lang.t('任务')}：{self._lang.t('后台任务')}\n"
            f"{self._lang.t('主题')} / {self._lang.t('语言')}：顶部工具栏切换",
        )

    def _retranslate(self) -> None:
        self._btn_tasks.setText(self._lang.t("任务"))
        self._btn_settings.setText(self._lang.t("设置"))
        self._btn_help.setText(self._lang.t("帮助"))
        self._btn_onboard.setText(self._lang.t("接入新品牌"))
        self._btn_theme.setText(self._lang.t("主题") + f"({self._lang.t({'dark': 'dark', 'light': 'light'}[self._theme.current])})")
        self._btn_lang.setText(self._lang.t("语言") + f"({self._lang.current})")
        self._st_ready.setText(self._lang.t("就绪"))
        self._st_tasks.setText(self._lang.t("后台任务") + "：0")
        self._st_data.setText(f"{self._lang.t('数据目录')}：—")
        for i in range(self._nav.topLevelItemCount()):
            group = self._nav.topLevelItem(i)
            # 分组标题按中文源文案映射；nav_model 保存的是中文源字符串
            src = [g.title for g in nav_model.NAV_GROUPS][i]
            group.setText(0, self._lang.t(src))
            for j in range(group.childCount()):
                child = group.child(j)
                vid = child.data(0, QtCore.Qt.ItemDataRole.UserRole)
                child.setText(0, self._lang.t(_VIEW_LABELS.get(vid, "")))
        for page in self._views.values():
            page.retranslate()


def _wrap(layout: QtWidgets.QLayout) -> QtWidgets.QWidget:
    w = QtWidgets.QWidget()
    w.setLayout(layout)
    return w
