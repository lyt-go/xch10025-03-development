"""位置记录领域服务：设备→位置数据，是L1链中间节点，清洗后供迁徙路线绘制和数据分析使用。
跨模块约束：设备编号→tracking_device(设备编号，已部署/信号正常)。

断报接力台扩展：位置记录上的迟到定位可「送交复核」、复核员可「确认出处」生成回执，
来源说不清的独立实测可在结清前「退回实测」；这些动作委派给 gap_relay 领域服务，
并在同一事务内联动断报单，不走通用状态流转。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class LocationRecordService(BaseModuleService):
    MODULE = "location_record"
    ENTITY = "位置数据"
    LIST_FIELDS = ["设备编号", "经纬度", "海拔高度", "移动速度", "温度读数", "记录时间", "数据来源", "备注说明"]
    REQUIRED_FIELDS = ["设备编号", "经纬度", "海拔高度"]
    STATUS_ORDER = ["已接收", "已清洗", "已标注", "异常数据"]
    ACTION_RULES = {"清洗数据": "已清洗", "标注异常": "已标注", "重采样数据": "异常数据"}
    NEGATIVE_ACTIONS = ["重采样数据"]

    CROSS_VALIDATE = {
        "设备编号": ("tracking_device", "设备编号", ["已部署", "信号正常"]),
    }

    # 断报接力动作（action 名与前端按钮文案、通用动作约定保持一致）
    RELAY_ACTIONS = {
        "送交复核": "hand",
        "送交复核员": "hand",
        "确认出处": "confirm",
        "确认出处并生成回执": "confirm",
        "退回实测": "return",
        "退回来源不清实测": "return",
    }

    def run_action(self, entry_id: int, action: str, payload: Any | None = None):
        relay_kind = self.RELAY_ACTIONS.get(action)
        if relay_kind is None:
            return super().run_action(entry_id, action, payload)
        return self._run_relay_action(entry_id, relay_kind, payload)

    @staticmethod
    def _payload_values(payload: Any) -> dict[str, Any]:
        values = dict(getattr(payload, "values", None) or {})
        operator = getattr(payload, "operator", None)
        if operator:
            values.setdefault("operator", operator)
        remark = getattr(payload, "remark", None)
        if remark:
            values.setdefault("reason", remark)
        return values

    def _run_relay_action(
        self, entry_id: int, kind: str, payload: Any | None
    ) -> tuple[dict[str, Any] | None, str]:
        # 延迟导入避免服务注册表循环依赖
        from app.services.gap_relay import GapRelayError, gap_relay_service

        values = self._payload_values(payload)
        operator = values.get("operator") or getattr(payload, "operator", None)
        try:
            if kind == "hand":
                report, message = gap_relay_service.hand_location_to_review(entry_id, operator)
            elif kind == "confirm":
                body = dict(values)
                if operator and not body.get("reviewer"):
                    body["reviewer"] = operator
                report, message = gap_relay_service.confirm_location_review(entry_id, body)
            else:
                report, message = gap_relay_service.return_measurement(entry_id, values)
        except GapRelayError as exc:
            return None, str(exc)
        entry = next(
            (loc for loc in report.get("linked_locations", []) if int(loc.get("id", 0)) == int(entry_id)),
            None,
        )
        return entry, message

    def _run_action(self, entry_id: int, action: str):
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        dev_code = str(entry.get("设备编号", ""))
        speed_raw = str(entry.get("移动速度", "0")).replace("km/h", "").strip()

        if action == "清洗数据":
            # 速度合理性检查
            try:
                speed_val = float(speed_raw)
            except ValueError:
                entry["status"] = "异常数据"
                entry["pending"] = False
                entry["abnormal"] = True
                return entry, "移动速度格式异常，已自动标记为异常数据"
            if speed_val > 80:
                return None, f"移动速度{speed_val}km/h异常（超过80km/h），请标注异常或人工核验后重新清洗"
            if speed_val < 0:
                return None, f"移动速度{speed_val}km/h为负值异常，请检查数据源"

        if action == "标注异常":
            if not str(entry.get("备注说明", "")).strip():
                return None, "标注异常时必须填写异常说明到备注字段"

        if action == "重采样数据":
            # 重采样归为异常数据
            entry["abnormal"] = True
            entry["pending"] = False

        entry["status"] = target
        entry["pending"] = target not in ("已标注", "异常数据")
        return entry, f"{self.ENTITY}已{action}"

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [f for f in self.REQUIRED_FIELDS if not str(values.get(f, "")).strip()]
        if missing:
            return None, missing
        validation_errors = self._run_cross_validation(values)
        if validation_errors:
            return None, validation_errors
        rows = store.rows(self.MODULE)
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False
        rows.append(entry)
        return entry, []