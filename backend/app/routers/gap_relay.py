"""断报接力台接口：看板、断报详情与两班接续动作。

路径前缀 /api/gap-relay（连字符），与通用资源路由 /api/{module} 不冲突；
本路由在 routers/__init__.py 中先于 resource 注册。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.gap_relay import GapRelayError, gap_relay_service

router = APIRouter(prefix="/api/gap-relay", tags=["断报接力台"])


class OperatorBody(BaseModel):
    operator: str | None = None
    note: str | None = None


class HandReviewBody(BaseModel):
    operator: str | None = None


class ConfirmReviewBody(BaseModel):
    reviewer: str | None = None
    period_confirmed: bool | None = None
    actual_shift: str | None = None
    authority_confirmed: bool | None = None
    note: str | None = None


class ReturnMeasurementBody(BaseModel):
    operator: str | None = None
    reason: str | None = None


class FieldReviewBody(BaseModel):
    operator: str | None = None
    collect_time: str | None = None
    经纬度: str
    海拔高度: str | None = None
    移动速度: str | None = None
    温度读数: str | None = None
    result_note: str | None = None


class VerifyFieldBody(BaseModel):
    reviewer: str | None = None
    note: str | None = None


class CreateGapBody(BaseModel):
    device_code: str
    gap_start: str
    gap_end: str
    segment: str = "中段"
    title: str | None = None
    reason: str | None = None
    missing_point: str | None = None
    from_shift: str = "甲班"
    from_operator: str | None = None
    to_shift: str = "乙班"
    to_operator: str | None = None
    handover_note: str | None = None


def _action(call) -> dict[str, Any]:
    """执行领域动作，统一成 {ok,message,report}；业务拒绝按仓库约定返回 200+ok:false。"""
    try:
        report, message = call()
    except GapRelayError as exc:
        return {"ok": False, "message": str(exc), "report": None}
    return {"ok": True, "message": message, "report": report}


@router.get("/board")
def board() -> dict[str, Any]:
    """接力台看板：全部断报单摘要与计数。"""
    return gap_relay_service.board()


@router.get("/gaps/{gap_id}")
def gap_detail(gap_id: int) -> dict[str, Any]:
    """断报详情页：聚合任务/复核单/回执/退回/实测/结清依据/时间线与上一班核查视图。"""
    try:
        return gap_relay_service.detail(gap_id)
    except GapRelayError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/gaps", status_code=200)
def create_gap(body: CreateGapBody) -> dict[str, Any]:
    return _action(lambda: gap_relay_service.create_gap(body.model_dump()))


@router.post("/gaps/{gap_id}/claim")
def claim_order(gap_id: int, body: OperatorBody) -> dict[str, Any]:
    return _action(lambda: gap_relay_service.claim_order(gap_id, body.operator))


@router.post("/gaps/{gap_id}/submit-field-review")
def submit_field_review(gap_id: int, body: FieldReviewBody) -> dict[str, Any]:
    return _action(lambda: gap_relay_service.submit_field_review(gap_id, body.model_dump()))


@router.post("/gaps/{gap_id}/verify-field-review")
def verify_field_review(gap_id: int, body: VerifyFieldBody) -> dict[str, Any]:
    return _action(lambda: gap_relay_service.verify_field_review(gap_id, body.model_dump()))


@router.post("/gaps/{gap_id}/settle")
def settle_gap(gap_id: int, body: OperatorBody) -> dict[str, Any]:
    return _action(lambda: gap_relay_service.settle(gap_id, body.operator, body.note))


@router.post("/gaps/{gap_id}/end-task")
def end_task(gap_id: int, body: OperatorBody) -> dict[str, Any]:
    return _action(lambda: gap_relay_service.end_task(gap_id, body.operator, body.note))


@router.post("/location/{loc_id}/hand-review")
def hand_location_review(loc_id: int, body: HandReviewBody) -> dict[str, Any]:
    """位置记录：回传人员把一条迟到定位交给复核员确认出处。"""
    return _action(lambda: gap_relay_service.hand_location_to_review(loc_id, body.operator))


@router.post("/location/{loc_id}/confirm")
def confirm_location_review(loc_id: int, body: ConfirmReviewBody) -> dict[str, Any]:
    """复核员核实采集时段/实际班次/送入权限，通过后生成定位处理回执。"""
    return _action(lambda: gap_relay_service.confirm_location_review(loc_id, body.model_dump()))


@router.post("/location/{loc_id}/return-measurement")
def return_measurement(loc_id: int, body: ReturnMeasurementBody) -> dict[str, Any]:
    """结清前从位置记录退回来源说不清的独立实测（原记录与退回记录均保留）。"""
    return _action(lambda: gap_relay_service.return_measurement(loc_id, body.model_dump()))


@router.get("/receipts/{receipt_no}")
def get_receipt(receipt_no: str) -> dict[str, Any]:
    try:
        return gap_relay_service.receipt(receipt_no)
    except GapRelayError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/devices/{device_code}/receipts")
def device_receipts(device_code: str) -> dict[str, Any]:
    """追踪设备引用：按设备编号列出已确认的定位处理回执。"""
    return gap_relay_service.device_receipts(device_code)
