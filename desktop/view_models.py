"""只读 ViewModel 层（方案 04 / 05 / 06.3）。

- DictTableModel：把 Service/Facade 返回的 list[dict] 映射为只读 QAbstractTableModel，
  供 QTableView 呈现。视图层不直接读写 JSON，也不实现业务算法。
- ScoreCardModel：评分双状态呈现模型。status 与 input_completeness_status 保持两个
  独立字段；SCORED + PROVISIONAL 是合法并存组合，按 V1.3/D2 中性披露，
  不标为错误、不合并成一个字段。

纯新增模块，不改动任何现有业务代码。
"""

from __future__ import annotations

from PySide6 import QtCore


# 双状态中性披露文案（D2）：计算态与证据完整度分别说明，不制造"字段冲突"假象。
DISCLOSURE_NEUTRAL = "部分维度未测，计算态不代表证据完整"
DISCLOSURE_SCORED = "已完成评分"
DISCLOSURE_NOT_MEASURED = "输入不足，未生成评分"


class DictTableModel(QtCore.QAbstractTableModel):
    """通用只读表格模型：行=dict，列=dict 的键（按给定 columns 或首行键顺序）。"""

    def __init__(self, rows: list[dict] | None = None, columns: list[str] | None = None,
                 parent=None):
        super().__init__(parent)
        self._columns: list[str] = list(columns) if columns else []
        self._rows: list[dict] = []
        self.set_rows(rows or [])

    # ---- QAbstractTableModel 必需实现 ----
    def rowCount(self, parent=QtCore.QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._rows)

    def columnCount(self, parent=QtCore.QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._columns)

    def data(self, index, role=QtCore.Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        col = self._columns[index.column()] if 0 <= index.column() < len(self._columns) else None
        if col is None:
            return None
        if role in (QtCore.Qt.ItemDataRole.DisplayRole, QtCore.Qt.ItemDataRole.EditRole):
            v = row.get(col)
            if isinstance(v, (list, dict)):
                import json
                return json.dumps(v, ensure_ascii=False)[:160]
            if v is None:
                return ""
            return str(v)
        if role == QtCore.Qt.ItemDataRole.ToolTipRole:
            return str(row.get(col, ""))
        return None

    def headerData(self, section, orientation, role=QtCore.Qt.ItemDataRole.DisplayRole):
        if role != QtCore.Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == QtCore.Qt.Orientation.Horizontal:
            if 0 <= section < len(self._columns):
                return self._columns[section]
            return None
        return str(section + 1)

    def flags(self, index):
        if not index.isValid():
            return QtCore.Qt.ItemFlag.NoItemFlags
        # 只读：可选择、可复制，不可编辑（方案 4.1 禁止 UI 直接改数据）
        return QtCore.Qt.ItemFlag.ItemIsSelectable | QtCore.Qt.ItemFlag.ItemIsEnabled

    # ---- 视图友好 API ----
    def set_rows(self, rows: list[dict], columns: list[str] | None = None) -> None:
        self.beginResetModel()
        self._rows = list(rows or [])
        if columns is not None:
            self._columns = list(columns)
        elif not self._columns and self._rows:
            seen: list[str] = []
            for r in self._rows:
                for k in r:
                    if k not in seen:
                        seen.append(k)
            self._columns = seen
        self.endResetModel()

    @property
    def rows(self) -> list[dict]:
        return list(self._rows)

    @property
    def columns(self) -> list[str]:
        return list(self._columns)


class ScoreCardModel:
    """评分卡双状态模型（只读 DTO，非 QObject，便于测试）。

    保留 status 与 input_completeness_status 两个独立属性，禁止合并。
    中性披露按 D2：SCORED + PROVISIONAL 是合法并存，不是系统错误。
    """

    def __init__(self, status: str, input_completeness_status: str | None,
                 overall: float | None = None, raw: dict | None = None):
        self.status = status or ""
        self.input_completeness_status = input_completeness_status or ""
        self.overall = overall
        self.raw = raw or {}

    @classmethod
    def from_score(cls, score: dict | None) -> "ScoreCardModel | None":
        if not score:
            return None
        overall = (score.get("overall") or {}).get("total") if isinstance(score.get("overall"), dict) else score.get("overall")
        return cls(score.get("status", ""), score.get("input_completeness_status"), overall, score)

    def disclosure(self) -> str:
        """按 D2 中性披露：只陈述输入完整性，不把合法双状态标成错误。"""
        ic = self.input_completeness_status
        if ic and ic.upper() != self.status.upper():
            return DISCLOSURE_NEUTRAL
        if self.status.upper() == "NOT_MEASURED":
            return DISCLOSURE_NOT_MEASURED
        return DISCLOSURE_SCORED

    def to_row(self) -> dict:
        """供 DictTableModel 呈现：两个状态字段始终并列、不合并。"""
        return {
            "status": self.status,
            "input_completeness_status": self.input_completeness_status,
            "overall": self.overall if self.overall is not None else "",
            "披露": self.disclosure(),
        }
