"""断报接力台领域服务：追踪设备两班接续处理中段断报。

业务不变量（与需求逐条对应）：
1. 断报单是聚合根，挂接班任务、现场复核单、定位处理回执、退回记录、实地复核与结清依据。
2. 位置记录里的迟到定位先由回传人员「送交复核」，复核员核实采集时段、实际班次和
   本次送入断报的权限后，才生成可供追踪设备引用的定位处理回执；
   未确认出处的补传点不能消掉缺口。
3. 接力台结清前，可从位置记录退回一条来源说不清的独立实测；退回记录与原位置记录都保留，
   即使另有迟到点已确认使用，也不影响独立实测的退回；未确认实测不得写进结清依据。
4. 乙班凭现场复核单可知是否仍可发起独立实地复核提交，以及该结果如何用于中段。
5. 补传与实测即使都被核实，也指向同一个断报区间，只结清一个缺口（closed_gap_count=1）。
6. 接班任务结束时如实记录中段实地复核是否做过；实测未做不得写成完成。
7. 上一班重新进入断报详情页，可查到接班人员是否实际做了中段实地复核，
   以及本次断报区间最终采纳的是迟到定位还是附有后来实测。

路由层只做 HTTP 分派，全部状态流转与校验都在这里。
"""
from __future__ import annotations

import json
from contextlib import contextmanager, closing
from datetime import datetime
from typing import Any, Iterator

from app.services.base import BaseModuleService
from app.store import store

GAP_MODULE = "gap_relay"
LOC_MODULE = "location_record"
DEVICE_MODULE = "tracking_device"

SHIFT_CHOICES = ("甲班", "乙班")
LATE_KIND = "late_location"
MEASUREMENT_KIND = "field_measurement"
FIELD_REVIEW_KIND = "field_review"

TIME_FMT = "%Y-%m-%d %H:%M:%S"


class GapRelayError(Exception):
    """业务规则拒绝；路由层统一转成 {ok:false,message}，与通用动作接口约定一致。"""


def now_text() -> str:
    return datetime.now().strftime(TIME_FMT)


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    text = str(value).strip().replace("T", " ")
    if len(text) == 16:  # datetime-local: YYYY-MM-DD HH:MM
        text = f"{text}:00"
    try:
        return datetime.strptime(text, TIME_FMT)
    except ValueError:
        return None


def normalize_time(value: str | None, fallback: str | None = None) -> str:
    parsed = parse_time(value) if value else None
    if parsed:
        return parsed.strftime(TIME_FMT)
    if fallback:
        return fallback
    return now_text()


class GapRelayService:
    # ── 持久化单元：一次动作同时落 gap_relay / location_record / tracking_device ──
    @contextmanager
    def _uow(self) -> Iterator[Any]:
        db = store.connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _read_module(db: Any, module: str) -> list[dict[str, Any]]:
        return store.read(db, module)

    @staticmethod
    def _write_module(db: Any, module: str, rows: list[dict[str, Any]]) -> None:
        db.execute(
            "UPDATE modules SET records=? WHERE name=?",
            (json.dumps(rows, ensure_ascii=False), module),
        )

    @staticmethod
    def _next_id(rows: list[dict[str, Any]]) -> int:
        return max((int(row.get("id", 0)) for row in rows), default=0) + 1

    @staticmethod
    def _date_key(report: dict[str, Any]) -> str:
        return str(report.get("gap_start", ""))[:10].replace("-", "") or now_text()[:10].replace("-", "")

    def _find_report(self, reports: list[dict[str, Any]], gap_id: int) -> dict[str, Any]:
        report = next((r for r in reports if int(r.get("id", 0)) == int(gap_id)), None)
        if report is None:
            raise GapRelayError(f"断报单 {gap_id} 不存在")
        return report

    def _find_location(
        self, locations: list[dict[str, Any]], loc_id: int
    ) -> dict[str, Any]:
        loc = next((r for r in locations if int(r.get("id", 0)) == int(loc_id)), None)
        if loc is None:
            raise GapRelayError(f"位置记录 {loc_id} 不存在")
        return loc

    @staticmethod
    def _link_report(report: dict[str, Any], loc: dict[str, Any]) -> bool:
        return (
            str(loc.get("relay_gap_id") or "") == str(report.get("id"))
            or str(loc.get("relay_gap_code") or "") == str(report.get("code"))
        )

    def _event(self, report: dict[str, Any], kind: str, actor: str, text: str) -> None:
        report.setdefault("events", []).append(
            {"at": now_text(), "type": kind, "actor": actor or "系统", "text": text}
        )

    # ── 查询 ──
    def board(self) -> dict[str, Any]:
        reports = store.rows(GAP_MODULE)
        locations = store.rows(LOC_MODULE)
        items = [self.serialize_report(r, locations) for r in reports]
        stats = {
            "gap_total": len(reports),
            "await_claim": sum(1 for r in reports if r.get("task", {}).get("status") == "待领取"),
            "in_relay": sum(1 for r in reports if r.get("task", {}).get("status") == "进行中"),
            "settled": sum(1 for r in reports if r.get("settlement")),
            "task_ended": sum(1 for r in reports if r.get("task", {}).get("status") == "已结束"),
            "receipts": sum(len(r.get("receipts", [])) for r in reports),
            "returns": sum(len(r.get("returns", [])) for r in reports),
            "field_reviews": sum(len(r.get("field_reviews", [])) for r in reports),
        }
        return {"items": items, "total": len(items), "stats": stats}

    def detail(self, gap_id: int) -> dict[str, Any]:
        reports = store.rows(GAP_MODULE)
        report = self._find_report(reports, gap_id)
        locations = store.rows(LOC_MODULE)
        return self.serialize_report(report, locations, store.rows(DEVICE_MODULE))

    def location_detail(self, loc_id: int) -> dict[str, Any]:
        locations = store.rows(LOC_MODULE)
        loc = self._find_location(locations, loc_id)
        report = None
        reports = store.rows(GAP_MODULE)
        for candidate in reports:
            if self._link_report(candidate, loc):
                report = candidate
                break
        return {"location": loc, "report": self.serialize_report(report, locations) if report else None}

    # ── 序列化与派生视图 ──
    def serialize_report(
        self,
        report: dict[str, Any],
        locations: list[dict[str, Any]] | None = None,
        devices: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        data = dict(report)
        locations = locations if locations is not None else store.rows(LOC_MODULE)
        linked = [
            loc for loc in locations
            if self._link_report(report, loc)
        ]
        linked.sort(key=lambda r: str(r.get("记录时间", "")))
        data["linked_locations"] = linked
        device = None
        if devices is not None:
            device = next(
                (d for d in devices if str(d.get("设备编号", "")) == str(report.get("device_code", ""))),
                None,
            )
        else:
            device = next(
                (d for d in store.rows(DEVICE_MODULE)
                 if str(d.get("设备编号", "")) == str(report.get("device_code", ""))),
                None,
            )
        data["device"] = device

        task = report.get("task") or {}
        order = report.get("field_order") or {}
        receipts = report.get("receipts", [])
        returns = report.get("returns", [])
        reviews = report.get("field_reviews", [])
        settlement = report.get("settlement")

        late_loc_ids = {r.get("location_id") for r in receipts}
        review_loc_ids = {r.get("location_id") for r in reviews}
        returned_loc_ids = {r.get("location_id") for r in returns}
        for loc in linked:
            loc["_relay_role"] = (
                "confirmed_late" if loc.get("id") in late_loc_ids
                else "submitted_field_review" if loc.get("id") in review_loc_ids
                else "returned_measurement" if loc.get("id") in returned_loc_ids
                else str(loc.get("relay_kind", ""))
            )

        data["flags"] = {
            "can_claim": task.get("status") == "待领取",
            "can_hand_review": any(
                str(loc.get("relay_kind", "")) == LATE_KIND
                and loc.get("relay_review_state") != "已回执"
                and loc.get("relay_return_state") != "已退回"
                for loc in linked
            ),
            "can_confirm_review": any(
                loc.get("relay_review_state") == "待复核" for loc in linked
            ),
            "can_return_measurement": (
                settlement is None
                and any(
                    str(loc.get("relay_kind", "")) == MEASUREMENT_KIND
                    and loc.get("relay_return_state") != "已退回"
                    for loc in linked
                )
            ),
            "can_submit_field_review": (
                task.get("status") == "进行中"
                and bool(order.get("independent_submit_allowed"))
            ),
            "can_verify_field_review": any(not r.get("verified") for r in reviews),
            "can_settle": settlement is None,
            "can_end_task": task.get("status") == "进行中",
            "settled": settlement is not None,
            "task_ended": task.get("status") == "已结束",
        }
        data["handover_review"] = self._build_handover_review(report, linked, settlement, receipts, reviews, returns)
        return data

    def _evidence_view(
        self,
        report: dict[str, Any],
        linked: list[dict[str, Any]],
        settlement: dict[str, Any] | None,
        receipts: list[dict[str, Any]],
        reviews: list[dict[str, Any]],
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """返回 (最终采纳的迟到/主依据, 后来附有的实测)。"""
        loc_by_id = {int(loc.get("id", 0)): loc for loc in linked}

        adopted = None
        if settlement and settlement.get("primary_adoption"):
            adopted = dict(settlement["primary_adoption"])
        elif receipts:
            r = receipts[-1]
            loc = loc_by_id.get(int(r.get("location_id", -1)))
            adopted = {
                "evidence_type": "late_location",
                "location_id": r.get("location_id"),
                "receipt_no": r.get("receipt_no"),
                "record_time": r.get("record_time") or (loc or {}).get("记录时间"),
                "label": "已确认出处的迟到定位",
            }

        later = None
        if settlement and settlement.get("accompanying"):
            later = dict(settlement["accompanying"])
        elif reviews:
            rv = reviews[-1]
            loc = loc_by_id.get(int(rv.get("location_id", -1)))
            later = {
                "evidence_type": "field_measurement",
                "location_id": rv.get("location_id"),
                "review_id": rv.get("id"),
                "operator": rv.get("operator"),
                "collect_time": rv.get("collect_time") or (loc or {}).get("记录时间"),
                "verified": bool(rv.get("verified")),
                "label": "乙班后来的中段现场实测",
            }
        return adopted, later

    def _build_handover_review(
        self,
        report: dict[str, Any],
        linked: list[dict[str, Any]],
        settlement: dict[str, Any] | None,
        receipts: list[dict[str, Any]],
        reviews: list[dict[str, Any]],
        returns: list[dict[str, Any]],
    ) -> dict[str, Any]:
        task = report.get("task") or {}
        adopted, later = self._evidence_view(report, linked, settlement, receipts, reviews)
        performed = len(reviews) > 0
        parts: list[str] = []
        if adopted and adopted.get("evidence_type") == "late_location":
            parts.append(
                f"本次断报区间 {report.get('gap_interval_text', '')} 最终采纳上一班迟到定位"
                f"（回执 {adopted.get('receipt_no')}，位置记录#{adopted.get('location_id')}，"
                f"记录时间 {adopted.get('record_time')}，出处已经复核确认）"
            )
        elif adopted:
            parts.append(
                f"本次断报区间由现场实测位置记录#{adopted.get('location_id')} 作为采纳依据"
            )
        else:
            parts.append("本次断报区间尚未形成经确认的采纳依据")
        if later:
            parts.append(
                f"并附有接班班（{report.get('to_shift')} {report.get('to_operator')}）后来的"
                f"中段实地实测（位置记录#{later.get('location_id')}，采集人 {later.get('operator')}），"
                "与迟到补传同属一个中段缺口，不另计缺口"
            )
        if not performed and not later:
            parts.append("接班人员未实际提交中段实地复核（实测未做，未记为完成）")
        if returns:
            parts.append(
                f"另有 {len(returns)} 条来源说不清的独立实测已在结清前退回"
                f"（退回单号 {'、'.join(r.get('return_no', '') for r in returns)}），未进入结清依据"
            )
        return {
            "previous_shift": report.get("from_shift"),
            "previous_operator": report.get("from_operator"),
            "incoming_shift": report.get("to_shift"),
            "incoming_operator": report.get("to_operator"),
            "claimed_at": task.get("claimed_at"),
            "arrived_at": task.get("arrived_at"),
            "field_review_performed": performed,
            "field_reviews": reviews,
            "gap_interval": report.get("gap_interval_text"),
            "adopted_evidence": adopted,
            "later_field_measurement": later,
            "returned_records": returns,
            "conclusion": "；".join(parts) + "。",
        }

    # ── 动作：领取现场复核单 ──
    def claim_order(self, gap_id: int, operator: str | None) -> tuple[dict[str, Any], str]:
        actor = (operator or "").strip()
        with self._uow() as db:
            reports = self._read_module(db, GAP_MODULE)
            report = self._find_report(reports, gap_id)
            task = report.setdefault("task", {})
            order = report.setdefault("field_order", {})
            if task.get("status") == "进行中" and order.get("status") == "已领取":
                data = self.serialize_report(report)
                return data, f"现场复核单 {order.get('code')} 已由 {order.get('claimant') or report.get('to_operator')} 领取，无需重复领取"
            if task.get("status") == "已结束":
                raise GapRelayError("接班任务已结束，不能再领取现场复核单")
            claimant = actor or report.get("to_operator") or "接班员"
            ts = now_text()
            task["status"] = "进行中"
            task["claimed_at"] = task.get("claimed_at") or ts
            task.setdefault("claim_note", "接班员核对位置记录待补时段后领取现场复核单")
            order["status"] = "已领取"
            order["claimant"] = claimant
            order["claimed_at"] = order.get("claimed_at") or ts
            order["independent_submit_allowed"] = True
            report["status"] = "接力中"
            self._event(report, "claim", f"{claimant}（{report.get('to_shift')}）",
                        f"核对待补时段 {report.get('gap_interval_text')}，领取现场复核单 {order.get('code')}")
            self._write_module(db, GAP_MODULE, reports)
            data = self.serialize_report(report)
        return data, f"{claimant}已核对{report.get('segment')}待补时段并领取现场复核单 {order.get('code')}"

    # ── 动作：位置记录中的迟到定位送交复核员 ──
    def hand_location_to_review(self, loc_id: int, operator: str | None) -> tuple[dict[str, Any], str]:
        actor = (operator or "").strip()
        with self._uow() as db:
            reports = self._read_module(db, GAP_MODULE)
            locations = self._read_module(db, LOC_MODULE)
            loc = self._find_location(locations, loc_id)
            report = next((r for r in reports if self._link_report(r, loc)), None)
            if report is None:
                raise GapRelayError(f"位置记录 #{loc_id} 未关联任何断报接力单，不能送交断报复核")
            if loc.get("relay_return_state") == "已退回":
                raise GapRelayError(f"位置记录 #{loc_id} 已因来源不清退回，不能再送交复核")
            if loc.get("relay_review_state") == "已回执" and loc.get("processing_receipt_no"):
                data = self.serialize_report(report, locations)
                return data, f"该迟到定位已确认出处，回执 {loc['processing_receipt_no']} 已生成"
            if loc.get("relay_review_state") == "待复核":
                data = self.serialize_report(report, locations)
                return data, f"位置记录 #{loc_id} 已在复核员处待确认，请勿重复送交"
            if str(loc.get("relay_kind", LATE_KIND)) != LATE_KIND:
                raise GapRelayError("只有迟到/补传定位需要送交出处复核；实地实测走现场复核单流程")
            sender = actor or str(loc.get("回传人") or "回传人员")
            ts = now_text()
            loc["relay_review_state"] = "待复核"
            loc["relay_source_state"] = "待出处确认"
            loc["relay_handed_at"] = ts
            loc["relay_handed_by"] = sender
            self._event(report, "hand_review", f"{sender}（回传人员）",
                        f"将迟到定位 #{loc_id}（记录时间 {loc.get('记录时间')}）送交复核员实际确认出处")
            self._write_module(db, LOC_MODULE, locations)
            self._write_module(db, GAP_MODULE, reports)
            data = self.serialize_report(report, locations)
        return data, f"迟到定位 #{loc_id} 已送交复核员；复核员核实采集时段、实际班次与送入权限后才会生成回执"

    # ── 动作：复核员确认出处，生成定位处理回执 ──
    def confirm_location_review(
        self, loc_id: int, payload: dict[str, Any]
    ) -> tuple[dict[str, Any], str]:
        reviewer = str(payload.get("reviewer") or "位置复核员").strip()
        with self._uow() as db:
            reports = self._read_module(db, GAP_MODULE)
            locations = self._read_module(db, LOC_MODULE)
            devices = self._read_module(db, DEVICE_MODULE)
            loc = self._find_location(locations, loc_id)
            report = next((r for r in reports if self._link_report(r, loc)), None)
            if report is None:
                raise GapRelayError(f"位置记录 #{loc_id} 未关联断报接力单")

            existing_no = loc.get("processing_receipt_no")
            if loc.get("relay_review_state") == "已回执" and existing_no:
                data = self.serialize_report(report, locations, devices)
                return data, f"位置记录 #{loc_id} 的出处已确认，定位处理回执 {existing_no} 已存在"

            if loc.get("relay_review_state") != "待复核":
                raise GapRelayError(
                    f"位置记录 #{loc_id} 尚未由回传人员送交复核（当前状态：{loc.get('relay_review_state') or '未送交'}）"
                )

            # ① 采集时段：服务端按断报区间独立核算，复核确认位为显式复核意见
            rec_time = parse_time(loc.get("记录时间"))
            gap_start = parse_time(report.get("gap_start"))
            gap_end = parse_time(report.get("gap_end"))
            period_match = bool(rec_time and gap_start and gap_end and gap_start <= rec_time <= gap_end)
            if payload.get("period_confirmed") is False:
                raise GapRelayError("复核员未确认采集时段：不能生成回执")
            if not period_match:
                raise GapRelayError(
                    f"采集时段核对不通过：位置记录时间 {loc.get('记录时间')} 不在断报区间 "
                    f"{report.get('gap_interval_text')} 内，不能确认出处"
                )

            # ② 实际班次：与记录登记的采集班次核对
            declared_shift = str(loc.get("采集班次") or "").strip()
            actual_shift = str(payload.get("actual_shift") or declared_shift or "").strip()
            if actual_shift not in SHIFT_CHOICES:
                raise GapRelayError(f"实际班次「{actual_shift}」无效，应为甲班或乙班")
            if declared_shift and actual_shift != declared_shift:
                raise GapRelayError(
                    f"实际班次核对不一致：记录登记为「{declared_shift}」，复核填报为「{actual_shift}」，"
                    "出处存疑，不能生成回执"
                )

            # ③ 本次送入断报的权限：设备一致 + 区间关联 + 复核显式授权
            device_code = str(loc.get("设备编号", ""))
            if device_code != str(report.get("device_code", "")):
                raise GapRelayError("送入权限核对不通过：定位设备与断报单设备不一致")
            if payload.get("authority_confirmed") is False:
                raise GapRelayError("复核员未确认该定位有权送入本次断报，不能生成回执")

            ts = now_text()
            seq = len(report.get("receipts", [])) + 1
            receipt_no = f"HZ-{self._date_key(report)}-{seq:02d}"
            receipt = {
                "id": self._next_id(report.get("receipts", [])),
                "receipt_no": receipt_no,
                "gap_id": report.get("id"),
                "gap_code": report.get("code"),
                "location_id": loc["id"],
                "device_code": device_code,
                "record_time": loc.get("记录时间"),
                "period_start": report.get("gap_start"),
                "period_end": report.get("gap_end"),
                "period_checked": True,
                "period_match": True,
                "declared_shift": declared_shift,
                "verified_shift": actual_shift,
                "authority_checked": True,
                "reviewer": reviewer,
                "note": str(payload.get("note") or "").strip(),
                "confirmed_at": ts,
                "status": "已确认",
            }
            report.setdefault("receipts", []).append(receipt)

            loc["relay_source_state"] = "已确认出处"
            loc["relay_review_state"] = "已回执"
            loc["processing_receipt_no"] = receipt_no
            loc["relay_reviewer"] = reviewer
            loc["relay_confirmed_at"] = ts

            # 回执回写追踪设备档案，成为追踪设备可引用的定位处理回执
            device = next((d for d in devices if str(d.get("设备编号", "")) == device_code), None)
            if device is not None:
                refs = device.get("定位处理回执")
                if not isinstance(refs, list):
                    refs = []
                if receipt_no not in refs:
                    refs.append(receipt_no)
                device["定位处理回执"] = refs

            self._event(
                report, "receipt_issued", f"{reviewer}（复核员）",
                f"核实采集时段 {loc.get('记录时间')}（在 {report.get('gap_interval_text')} 内）、"
                f"实际班次 {actual_shift}、送入权限通过；生成定位处理回执 {receipt_no}，"
                f"可供追踪设备 {device_code} 引用"
            )
            self._write_module(db, LOC_MODULE, locations)
            self._write_module(db, DEVICE_MODULE, devices)
            self._write_module(db, GAP_MODULE, reports)
            data = self.serialize_report(report, locations, devices)
        return data, f"出处确认通过，已生成定位处理回执 {receipt_no}；该回执已回写追踪设备 {device_code}"

    # ── 动作：结清前退回来源说不清的独立实测 ──
    def return_measurement(
        self, loc_id: int, payload: dict[str, Any]
    ) -> tuple[dict[str, Any], str]:
        operator = str(payload.get("operator") or "回传人员").strip()
        reason = str(payload.get("reason") or "").strip() or "来源说不清：无法核实采集人与实际班次，退回待查"
        with self._uow() as db:
            reports = self._read_module(db, GAP_MODULE)
            locations = self._read_module(db, LOC_MODULE)
            loc = self._find_location(locations, loc_id)
            report = next((r for r in reports if self._link_report(r, loc)), None)
            if report is None:
                raise GapRelayError(f"位置记录 #{loc_id} 未关联断报接力单")
            if report.get("settlement"):
                raise GapRelayError("接力台已结清，不能再退回实测；退回须在结清前办理")
            if loc.get("relay_return_state") == "已退回":
                existing = next(
                    (r for r in report.get("returns", []) if int(r.get("location_id", -1)) == int(loc_id)),
                    None,
                )
                data = self.serialize_report(report, locations)
                no = existing.get("return_no") if existing else loc.get("relay_return_no")
                return data, f"实测位置 #{loc_id} 已退回（退回单号 {no}），原记录与退回记录均保留"
            if str(loc.get("relay_kind", "")) == LATE_KIND:
                raise GapRelayError("迟到定位走复核确认流程，不能按来源不清实测退回")
            if str(loc.get("relay_kind", "")) == FIELD_REVIEW_KIND:
                raise GapRelayError("乙班现场复核单提交的实地复核不能在此退回；如需作废请联系复核员核实")

            ts = now_text()
            seq = len(report.get("returns", [])) + 1
            return_no = f"TH-{self._date_key(report)}-{seq:02d}"
            original_snapshot = {
                k: loc.get(k) for k in (
                    "id", "设备编号", "经纬度", "海拔高度", "移动速度", "温度读数",
                    "记录时间", "数据来源", "备注说明", "relay_kind", "采集班次", "回传人",
                )
            }
            record = {
                "id": self._next_id(report.get("returns", [])),
                "return_no": return_no,
                "gap_id": report.get("id"),
                "gap_code": report.get("code"),
                "location_id": loc["id"],
                "reason": reason,
                "operator": operator,
                "returned_at": ts,
                "original_snapshot": original_snapshot,
                "original_record_preserved": True,
                "excluded_from_settlement": True,
            }
            report.setdefault("returns", []).append(record)

            # 原位置记录保留全部原始字段，只追加退回标记，不删除、不改坐标
            loc["relay_return_state"] = "已退回"
            loc["relay_return_no"] = return_no
            loc["relay_returned_at"] = ts
            loc["relay_return_reason"] = reason
            loc["relay_return_operator"] = operator
            loc["relay_source_state"] = "已退回（来源不清）"

            self._event(
                report, "measurement_returned", f"{operator}",
                f"从位置记录退回来源说不清的独立实测 #{loc_id}（{loc.get('记录时间')}，"
                f"退回单号 {return_no}）；原记录保留、退回记录归档；该实测不写入结清依据，"
                f"已确认的迟到定位回执不受影响"
            )
            self._write_module(db, LOC_MODULE, locations)
            self._write_module(db, GAP_MODULE, reports)
            data = self.serialize_report(report, locations)
        return data, (
            f"独立实测 #{loc_id} 已退回（退回单号 {return_no}）：原位置记录保留，"
            "退回记录已归档；未确认实测不会进入结清依据，已有迟到点回执继续有效"
        )

    # ── 动作：乙班凭现场复核单提交独立实地复核 ──
    def submit_field_review(
        self, gap_id: int, payload: dict[str, Any]
    ) -> tuple[dict[str, Any], str]:
        actor = str(payload.get("operator") or "").strip()
        with self._uow() as db:
            reports = self._read_module(db, GAP_MODULE)
            locations = self._read_module(db, LOC_MODULE)
            report = self._find_report(reports, gap_id)
            task = report.setdefault("task", {})
            order = report.setdefault("field_order", {})
            if task.get("status") == "待领取":
                raise GapRelayError("请接班员先核对并领取现场复核单，再提交实地复核")
            if task.get("status") == "已结束":
                raise GapRelayError("接班任务已结束，不能再提交独立实地复核")
            if not order.get("independent_submit_allowed", True) or order.get("submission"):
                existing = order.get("submission") or {}
                data = self.serialize_report(report, locations)
                return data, (
                    f"现场复核单 {order.get('code')} 已提交过独立实地复核"
                    f"（位置记录#{existing.get('location_id')}），不可重复发起"
                )
            lnglat = str(payload.get("经纬度") or "").strip()
            if not lnglat:
                raise GapRelayError("提交实地复核必须填写现场经纬度（实际取点）")
            actor = actor or str(order.get("claimant") or report.get("to_operator") or "乙班复核员")
            collect_time = normalize_time(payload.get("collect_time"), fallback=now_text())

            loc_id = self._next_id(locations)
            note = str(payload.get("result_note") or "").strip()
            loc = {
                "id": loc_id,
                "status": "已接收",
                "pending": True,
                "abnormal": False,
                "设备编号": report.get("device_code"),
                "经纬度": lnglat,
                "海拔高度": str(payload.get("海拔高度") or "—").strip() or "—",
                "移动速度": str(payload.get("移动速度") or "0.0km/h").strip() or "0.0km/h",
                "温度读数": str(payload.get("温度读数") or "—").strip() or "—",
                "记录时间": collect_time,
                "数据来源": "现场实地复核",
                "备注说明": note or (
                    f"乙班持现场复核单 {order.get('code')} 在{report.get('segment')}断报区间"
                    f"（{report.get('gap_interval_text')}）独立实地取点"
                ),
                "relay_kind": FIELD_REVIEW_KIND,
                "relay_gap_id": report.get("id"),
                "relay_gap_code": report.get("code"),
                "采集班次": report.get("to_shift", "乙班"),
                "回传人": actor,
                "上报时间": now_text(),
                "接收时间": now_text(),
                "relay_source_state": "已实地采集",
                "relay_review_state": "已提交实地复核",
                "field_order_code": order.get("code"),
            }
            locations.append(loc)

            review = {
                "id": self._next_id(report.get("field_reviews", [])),
                "location_id": loc_id,
                "order_code": order.get("code"),
                "operator": actor,
                "submitted_at": now_text(),
                "collect_time": collect_time,
                "经纬度": lnglat,
                "海拔高度": loc["海拔高度"],
                "result_note": note,
                "verified": False,
                "verified_by": None,
                "verified_at": None,
            }
            report.setdefault("field_reviews", []).append(review)
            order["status"] = "已提交"
            order["submission"] = review
            order["independent_submit_allowed"] = False
            task["onsite_state"] = f"乙班已在现场取点并提交实地复核（位置记录#{loc_id}）"

            self._event(
                report, "field_review_submitted", f"{actor}（{report.get('to_shift')}）",
                f"凭现场复核单 {order.get('code')} 发起独立实地复核提交，新增位置记录 #{loc_id}"
                f"（{lnglat}，{collect_time}）；该结果用于同一{report.get('segment')}缺口，不另计缺口"
            )
            self._write_module(db, LOC_MODULE, locations)
            self._write_module(db, GAP_MODULE, reports)
            data = self.serialize_report(report, locations)
        return data, (
            f"独立实地复核已提交（位置记录 #{loc_id}）：将作为同一{report.get('segment')}断报区间的"
            "实测依据/旁证，与迟到补传合并为一个缺口，不会算成第二个缺口"
        )

    # ── 动作：复核员核实乙班实地实测出处 ──
    def verify_field_review(
        self, gap_id: int, payload: dict[str, Any]
    ) -> tuple[dict[str, Any], str]:
        reviewer = str(payload.get("reviewer") or "位置复核员").strip()
        with self._uow() as db:
            reports = self._read_module(db, GAP_MODULE)
            locations = self._read_module(db, LOC_MODULE)
            report = self._find_report(reports, gap_id)
            reviews = report.get("field_reviews", [])
            pending = [r for r in reviews if not r.get("verified")]
            if not reviews:
                raise GapRelayError("本单尚无乙班提交的实地复核记录可核实")
            if not pending:
                data = self.serialize_report(report, locations)
                return data, "实地复核已经核实，无需重复操作"
            review = pending[-1]
            ts = now_text()
            review["verified"] = True
            review["verified_by"] = reviewer
            review["verified_at"] = ts
            loc = next((l for l in locations if int(l.get("id", -1)) == int(review.get("location_id", -1))), None)
            if loc is not None:
                loc["relay_source_state"] = "已核实出处"
                loc["relay_reviewer"] = reviewer
                loc["relay_confirmed_at"] = ts
            self._event(
                report, "field_review_verified", f"{reviewer}（复核员）",
                f"核实乙班实地实测 位置记录#{review.get('location_id')} 的采集时段、班次与复核单权限，"
                "出处确认"
            )
            self._write_module(db, LOC_MODULE, locations)
            self._write_module(db, GAP_MODULE, reports)
            data = self.serialize_report(report, locations)
        return data, f"实地实测 位置记录#{review.get('location_id')} 已核实出处；它与迟到定位仍只对应同一个中段缺口"

    # ── 动作：结清接力台（一个断报区间只结一个缺口） ──
    def settle(self, gap_id: int, operator: str | None, note: str | None = None) -> tuple[dict[str, Any], str]:
        actor = (operator or "").strip() or "接力台值班员"
        with self._uow() as db:
            reports = self._read_module(db, GAP_MODULE)
            locations = self._read_module(db, LOC_MODULE)
            report = self._find_report(reports, gap_id)
            if report.get("settlement"):
                data = self.serialize_report(report, locations)
                return data, f"断报单 {report.get('code')} 已于 {report['settlement'].get('settled_at')} 结清"

            receipts = report.get("receipts", [])
            reviews = [r for r in report.get("field_reviews", []) if r.get("verified")]
            returns = report.get("returns", [])
            returned_ids = {int(r.get("location_id", -1)) for r in returns}

            linked = [l for l in locations if self._link_report(report, l)]
            unconfirmed = [
                l for l in linked
                if int(l.get("id", 0)) not in {int(r.get("location_id", -1)) for r in receipts}
                and int(l.get("id", 0)) not in {int(r.get("location_id", -1)) for r in reviews}
                and int(l.get("id", 0)) not in returned_ids
                and str(l.get("relay_source_state", "")) in ("待出处确认", "出处存疑", "已实地采集")
            ]

            if not receipts and not reviews:
                pending_late = next(
                    (l for l in linked if str(l.get("relay_kind", "")) == LATE_KIND
                     and l.get("relay_review_state") != "已回执"),
                    None,
                )
                if pending_late is not None:
                    hint = "迟到定位尚未送交/完成出处确认，未产生定位处理回执"
                elif any(str(l.get("relay_kind", "")) == FIELD_REVIEW_KIND for l in linked):
                    hint = "乙班实地复核尚未经复核员核实"
                else:
                    hint = "没有任何已确认出处的补传或实测"
                raise GapRelayError(
                    "不能结清：" + hint + "；还没有确认出处的补传点/实测不能消掉缺口"
                )

            loc_by_id = {int(l.get("id", 0)): l for l in linked}
            basis_receipts = [dict(r) for r in receipts]
            basis_reviews = [dict(r) for r in reviews]

            primary = None
            accompanying = None
            if receipts:
                r = receipts[-1]
                loc = loc_by_id.get(int(r.get("location_id", -1)))
                primary = {
                    "evidence_type": "late_location",
                    "location_id": r.get("location_id"),
                    "receipt_no": r.get("receipt_no"),
                    "record_time": r.get("record_time") or (loc or {}).get("记录时间"),
                    "reviewer": r.get("reviewer"),
                    "label": "已确认出处的迟到定位（定位处理回执）",
                }
                if reviews:
                    rv = reviews[-1]
                    loc = loc_by_id.get(int(rv.get("location_id", -1)))
                    accompanying = {
                        "evidence_type": "field_measurement",
                        "location_id": rv.get("location_id"),
                        "review_id": rv.get("id"),
                        "operator": rv.get("operator"),
                        "collect_time": rv.get("collect_time") or (loc or {}).get("记录时间"),
                        "verified_by": rv.get("verified_by"),
                        "label": "乙班后来的中段独立实地实测（已核实）",
                    }
            else:
                rv = reviews[-1]
                loc = loc_by_id.get(int(rv.get("location_id", -1)))
                primary = {
                    "evidence_type": "field_measurement",
                    "location_id": rv.get("location_id"),
                    "review_id": rv.get("id"),
                    "operator": rv.get("operator"),
                    "collect_time": rv.get("collect_time") or (loc or {}).get("记录时间"),
                    "verified_by": rv.get("verified_by"),
                    "label": "已核实的乙班中段实地实测",
                }

            excluded_returns = [
                {
                    "return_no": r.get("return_no"),
                    "location_id": r.get("location_id"),
                    "reason": r.get("reason"),
                    "returned_at": r.get("returned_at"),
                }
                for r in returns
            ]
            excluded_unconfirmed = [
                {"location_id": l.get("id"), "记录时间": l.get("记录时间"),
                 "数据来源": l.get("数据来源"), "relay_source_state": l.get("relay_source_state")}
                for l in unconfirmed
            ]

            settlement = {
                "settlement_no": f"QJ-{self._date_key(report)}-{report.get('id', 1):02d}",
                "settled_at": now_text(),
                "settled_by": actor,
                "note": str(note or "").strip(),
                "gap_code": report.get("code"),
                "segment": report.get("segment"),
                "gap_interval": report.get("gap_interval_text"),
                # 关键：断报按区间计数，补传与实测无论核实几份，都只对应这一个缺口
                "closed_gap_count": 1,
                "distinct_gap_keys": [report.get("code")],
                "primary_adoption": primary,
                "accompanying": accompanying,
                "basis_receipts": basis_receipts,
                "basis_field_reviews": basis_reviews,
                "excluded_returns": excluded_returns,
                "excluded_unconfirmed": excluded_unconfirmed,
                "rule": (
                    "补传（迟到定位回执）与实地实测若都已核实，仍指向同一中段断报区间，"
                    "合并结清为 1 个缺口，不得算成两个不同缺口；退回或未确认的实测不作为结清依据。"
                ),
            }
            report["settlement"] = settlement
            report["status"] = "已结清"
            order = report.setdefault("field_order", {})
            order["settled"] = True
            self._event(
                report, "settled", actor,
                f"接力台结清：{report.get('segment')}区间 {report.get('gap_interval_text')} 计结清 1 个缺口；"
                f"主采纳={primary['label']}"
                + (f"；附有后来实测位置#{accompanying['location_id']}" if accompanying else "")
                + f"；排除退回实测 {len(excluded_returns)} 条、未确认点 {len(excluded_unconfirmed)} 条"
            )
            self._write_module(db, GAP_MODULE, reports)
            data = self.serialize_report(report, locations)
        return data, (
            f"断报 {report.get('code')} 已结清：本次中段区间只计 1 个缺口；"
            + ("迟到定位回执" if primary["evidence_type"] == "late_location" else "实地实测")
            + ("与已核实实测共同佐证（不重复计缺口）" if accompanying else "")
            + "；退回/未确认实测未计入结清依据"
        )

    # ── 动作：接班任务转为结束（如实记录实测是否做过） ──
    def end_task(self, gap_id: int, operator: str | None, note: str | None = None) -> tuple[dict[str, Any], str]:
        actor = (operator or "").strip() or "接力台值班员"
        with self._uow() as db:
            reports = self._read_module(db, GAP_MODULE)
            locations = self._read_module(db, LOC_MODULE)
            report = self._find_report(reports, gap_id)
            task = report.setdefault("task", {})
            if task.get("status") == "已结束" and task.get("end_record"):
                data = self.serialize_report(report, locations)
                rec = task["end_record"]
                return data, f"接班任务 {task.get('code')} 已于 {rec.get('ended_at')} 结束：{rec.get('conclusion')}"
            if task.get("status") != "进行中":
                raise GapRelayError("接班任务尚未领取，不能结束")

            performed = len(report.get("field_reviews", [])) > 0
            settled = report.get("settlement") is not None
            ts = now_text()
            end_record = {
                "ended_at": ts,
                "ended_by": actor,
                "note": str(note or "").strip(),
                "task_code": task.get("code"),
                "gap_settled": settled,
                "late_location_confirmed": len(report.get("receipts", [])) > 0,
                "field_review_performed": performed,
                "field_review_count": len(report.get("field_reviews", [])),
                # 关键不变量：实测未做时，完成标记必须为 false，不能把「实测未做」写成完成
                "field_review_completion": "已做中段实地复核" if performed else "未做中段实地复核",
                "field_review_marked_complete": performed,
                "relay_task_completed": settled,
                "conclusion": (
                    ("接班任务结束：乙班已实际完成中段实地复核并提交结果；" if performed
                     else "接班任务结束：乙班未实际执行中段实地复核，如实记录为「实测未做」，未写成完成；")
                    + ("断报区间已结清。" if settled else "断报区间尚未结清。")
                ),
            }
            task["status"] = "已结束"
            task["ended_at"] = ts
            task["ended_by"] = actor
            task["end_record"] = end_record
            self._event(report, "task_ended", actor, end_record["conclusion"])
            self._write_module(db, GAP_MODULE, reports)
            data = self.serialize_report(report, locations)

        if not performed:
            message = (
                f"接班任务 {task.get('code')} 已结束：接班人员 {report.get('to_operator')} "
                "未实际做中段实地复核，系统已记录「实测未做」且完成标记为否，没有把实测未做写成完成"
                + ("；断报已凭已确认的迟到定位结清" if settled else "；注意断报尚未结清")
                + "。"
            )
        else:
            message = (
                f"接班任务 {task.get('code')} 已结束：接班人员已实际完成中段实地复核"
                f"（{len(report.get('field_reviews', []))} 条记录），如实记为完成"
            )
        return data, message

    # ── 动作：登记新断报单（上一班发起，等待接班员领取） ──
    def create_gap(self, values: dict[str, Any]) -> tuple[dict[str, Any], str]:
        device_code = str(values.get("device_code") or "").strip()
        gap_start = str(values.get("gap_start") or "").strip()
        gap_end = str(values.get("gap_end") or "").strip()
        if not device_code:
            raise GapRelayError("请填写断报设备编号")
        if not gap_start or not gap_end:
            raise GapRelayError("请填写断报区间起止时间")
        if parse_time(gap_start) is None or parse_time(gap_end) is None:
            raise GapRelayError("断报区间时间格式应为 YYYY-MM-DD HH:MM:SS 或 YYYY-MM-DDTHH:MM")
        if parse_time(gap_start) and parse_time(gap_end) and parse_time(gap_start) >= parse_time(gap_end):
            raise GapRelayError("断报区间开始时间必须早于结束时间")
        with self._uow() as db:
            reports = self._read_module(db, GAP_MODULE)
            devices = self._read_module(db, DEVICE_MODULE)
            device = next((d for d in devices if str(d.get("设备编号", "")) == device_code), None)
            if device is None:
                raise GapRelayError(f"追踪设备 {device_code} 不存在，请先在追踪设备模块登记")
            seq = len(reports) + 1
            date_key = gap_start[:10].replace("-", "")
            gap_id = self._next_id(reports)
            code = f"DB-JL-{date_key}-{seq:02d}"
            task_code = f"JB-JL-{date_key}-{seq:02d}"
            order_code = f"FC-JL-{date_key}-{seq:02d}"
            from_operator = str(values.get("from_operator") or device.get("负责人") or "上一班值班员").strip()
            to_operator = str(values.get("to_operator") or "接班员").strip()
            from_shift = str(values.get("from_shift") or "甲班").strip() or "甲班"
            to_shift = str(values.get("to_shift") or "乙班").strip() or "乙班"
            segment = str(values.get("segment") or "中段").strip() or "中段"
            ts = now_text()
            report = {
                "id": gap_id,
                "code": code,
                "status": "待领取",
                "pending": True,
                "abnormal": False,
                "title": str(values.get("title") or f"{device_code} {segment}断报两班接续").strip(),
                "device_code": device_code,
                "device_id": device.get("id"),
                "animal": device.get("佩戴对象", ""),
                "site": device.get("备注说明", ""),
                "segment": segment,
                "gap_start": normalize_time(gap_start),
                "gap_end": normalize_time(gap_end),
                "gap_interval_text": f"{normalize_time(gap_start)}–{normalize_time(gap_end)}",
                "missing_point": str(values.get("missing_point") or "断报区间内缺定位点").strip(),
                "reason": str(values.get("reason") or "").strip(),
                "from_shift": from_shift,
                "from_operator": from_operator,
                "handed_at": ts,
                "handover_note": str(values.get("handover_note") or "上一班登记断报并发起两班接续").strip(),
                "to_shift": to_shift,
                "to_operator": to_operator,
                "task": {
                    "id": gap_id,
                    "code": task_code,
                    "status": "待领取",
                    "claimed_at": None,
                    "claim_note": None,
                    "onsite_state": "尚未到达现场",
                    "arrived_at": None,
                    "ended_at": None,
                    "ended_by": None,
                    "end_record": None,
                },
                "field_order": {
                    "id": gap_id,
                    "code": order_code,
                    "status": "待领取",
                    "title": f"{device_code} {segment}现场复核单",
                    "scope": f"断报区间 {normalize_time(gap_start)}–{normalize_time(gap_end)}",
                    "issued_by": from_operator,
                    "issued_at": ts,
                    "claimant": None,
                    "claimed_at": None,
                    "independent_submit_allowed": True,
                    "usage_note": (
                        "接班员领取本单后，可在现场发起一次独立实地复核提交；结果与迟到补传同属一个断报区间，"
                        "合并为一个缺口，不另计缺口。"
                    ),
                    "submission": None,
                },
                "receipts": [],
                "returns": [],
                "field_reviews": [],
                "settlement": None,
                "events": [
                    {"at": ts, "type": "created", "actor": f"{from_operator}（{from_shift}）",
                     "text": f"登记{segment}断报 {code}，待{to_shift} {to_operator} 核对位置记录待补时段并领取复核单"}
                ],
                "created_at": ts,
            }
            reports.append(report)
            self._write_module(db, GAP_MODULE, reports)
            data = self.serialize_report(report)
        return data, f"断报接力单 {code} 已登记，等待 {to_shift} 接班员核对位置记录并领取现场复核单"

    # ── 回执引用查询（供追踪设备侧引用） ──
    def receipt(self, receipt_no: str) -> dict[str, Any]:
        for report in store.rows(GAP_MODULE):
            for r in report.get("receipts", []):
                if r.get("receipt_no") == receipt_no:
                    return {"receipt": r, "gap_code": report.get("code"),
                            "report_id": report.get("id"), "device_code": report.get("device_code")}
        raise GapRelayError(f"定位处理回执 {receipt_no} 不存在或尚未确认生成")

    def device_receipts(self, device_code: str) -> dict[str, Any]:
        receipts = []
        for report in store.rows(GAP_MODULE):
            if str(report.get("device_code", "")) != device_code:
                continue
            for r in report.get("receipts", []):
                receipts.append({"receipt": r, "gap_code": report.get("code")})
        device = next(
            (d for d in store.rows(DEVICE_MODULE) if str(d.get("设备编号", "")) == device_code),
            None,
        )
        return {"device_code": device_code, "device": device, "receipts": receipts, "total": len(receipts)}


class GapRelayModuleService(BaseModuleService):
    """把断报接力台聚合根挂到通用资源路由（/api/gap_relay），兼容仓库标准动作约定。

    富界面走 /api/gap-relay/* 专用路由；这里让仅知道通用动作接口的调用方也能
    用中文动作名驱动同一套领域规则，且不经过 BaseModuleService 的单模块事务包装
    （领域动作本身要跨 gap_relay/location_record/tracking_device 三模块原子落库）。
    """

    MODULE = GAP_MODULE
    ENTITY = "断报接力单"
    LIST_FIELDS = ["code", "title", "device_code", "segment", "from_shift", "to_shift", "status"]
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER = ["待领取", "接力中", "已结清"]

    def create_entry(self, values: dict[str, Any]):
        try:
            report, _message = gap_relay_service.create_gap(values)
        except GapRelayError as exc:
            return None, [str(exc)]
        return report, []

    def run_action(self, entry_id: int, action: str, payload: Any | None = None):
        values = dict(getattr(payload, "values", None) or {})
        operator = getattr(payload, "operator", None) or values.get("operator")
        remark = getattr(payload, "remark", None) or values.get("note")
        try:
            if action in ("领取现场复核单", "领取复核单"):
                report, message = gap_relay_service.claim_order(entry_id, operator)
            elif action in ("提交实地复核", "提交独立实地复核"):
                body = {**values, "operator": operator or values.get("operator")}
                report, message = gap_relay_service.submit_field_review(entry_id, body)
            elif action in ("核实实地复核", "核实实测"):
                report, message = gap_relay_service.verify_field_review(
                    entry_id, {"reviewer": operator or values.get("reviewer")}
                )
            elif action in ("结清断报", "结清接力台", "结清"):
                report, message = gap_relay_service.settle(entry_id, operator, remark)
            elif action in ("结束接班任务", "结束任务"):
                report, message = gap_relay_service.end_task(entry_id, operator, remark)
            elif action in ("送交复核", "送交复核员"):
                loc_id = int(values.get("location_id") or 0)
                report, message = gap_relay_service.hand_location_to_review(loc_id, operator)
            elif action in ("确认出处", "确认出处并生成回执"):
                body = dict(values)
                if operator and not body.get("reviewer"):
                    body["reviewer"] = operator
                loc_id = int(body.get("location_id") or 0)
                report, message = gap_relay_service.confirm_location_review(loc_id, body)
            elif action in ("退回实测", "退回来源不清实测"):
                loc_id = int(values.get("location_id") or 0)
                body = {"operator": operator, "reason": remark or values.get("reason")}
                report, message = gap_relay_service.return_measurement(loc_id, body)
            else:
                return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        except GapRelayError as exc:
            return None, str(exc)
        return report, message


gap_relay_service = GapRelayService()
gap_relay_module_service = GapRelayModuleService()
