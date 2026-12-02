/** 断报接力台接口封装：看板、断报详情与两班接续动作。 */
import { request } from './client'

export interface GapEvent {
  at: string
  type: string
  actor: string
  text: string
}

export interface RelayReceipt {
  id: number
  receipt_no: string
  gap_id: number
  gap_code: string
  location_id: number
  device_code: string
  record_time: string
  period_start: string
  period_end: string
  declared_shift: string
  verified_shift: string
  authority_checked: boolean
  reviewer: string
  note?: string
  confirmed_at: string
  status: string
}

export interface RelayReturnRecord {
  id: number
  return_no: string
  gap_id: number
  gap_code: string
  location_id: number
  reason: string
  operator: string
  returned_at: string
  original_snapshot?: Record<string, unknown>
  original_record_preserved: boolean
  excluded_from_settlement?: boolean
}

export interface FieldReview {
  id: number
  location_id: number
  order_code: string
  operator: string
  submitted_at: string
  collect_time: string
  经纬度: string
  海拔高度: string
  result_note: string
  verified: boolean
  verified_by: string | null
  verified_at: string | null
}

export interface EndRecord {
  ended_at: string
  ended_by: string
  note?: string
  task_code: string
  gap_settled: boolean
  late_location_confirmed: boolean
  field_review_performed: boolean
  field_review_count: number
  field_review_completion: string
  field_review_marked_complete: boolean
  relay_task_completed: boolean
  conclusion: string
}

export interface RelayTask {
  id: number
  code: string
  status: string
  claimed_at: string | null
  claim_note?: string | null
  onsite_state?: string
  arrived_at: string | null
  ended_at: string | null
  ended_by: string | null
  end_record: EndRecord | null
}

export interface FieldOrder {
  id: number
  code: string
  status: string
  title: string
  scope: string
  issued_by: string
  issued_at: string
  claimant: string | null
  claimed_at: string | null
  independent_submit_allowed: boolean
  usage_note: string
  submission: FieldReview | null
  settled?: boolean
}

export interface AdoptionEvidence {
  evidence_type: string
  location_id: number
  receipt_no?: string
  review_id?: number
  operator?: string
  record_time?: string
  collect_time?: string
  label: string
}

export interface Settlement {
  settlement_no: string
  settled_at: string
  settled_by: string
  note?: string
  gap_code: string
  segment: string
  gap_interval: string
  closed_gap_count: number
  distinct_gap_keys: string[]
  primary_adoption: AdoptionEvidence
  accompanying: AdoptionEvidence | null
  basis_receipts: RelayReceipt[]
  basis_field_reviews: FieldReview[]
  excluded_returns: { return_no: string; location_id: number; reason: string; returned_at: string }[]
  excluded_unconfirmed: { location_id: number; record_time?: string; 数据来源?: string; relay_source_state?: string }[]
  rule: string
}

export interface HandoverReview {
  previous_shift: string
  previous_operator: string
  incoming_shift: string
  incoming_operator: string
  claimed_at?: string | null
  arrived_at?: string | null
  field_review_performed: boolean
  field_reviews: FieldReview[]
  gap_interval: string
  adopted_evidence: AdoptionEvidence | null
  later_field_measurement: AdoptionEvidence | null
  returned_records: RelayReturnRecord[]
  conclusion: string
}

export interface RelayLocation {
  id: number
  status: string
  [key: string]: unknown
  设备编号?: string
  经纬度?: string
  海拔高度?: string
  记录时间?: string
  数据来源?: string
  备注说明?: string
  采集班次?: string
  回传人?: string
  relay_kind?: string
  relay_gap_id?: number
  relay_gap_code?: string
  relay_review_state?: string
  relay_source_state?: string
  relay_return_state?: string
  processing_receipt_no?: string
  relay_return_no?: string
  _relay_role?: string
}

export interface GapReport {
  id: number
  code: string
  status: string
  pending?: boolean
  abnormal?: boolean
  title: string
  device_code: string
  device_id?: number
  animal?: string
  site?: string
  segment: string
  gap_start: string
  gap_end: string
  gap_interval_text: string
  missing_point?: string
  reason?: string
  from_shift: string
  from_operator: string
  handed_at?: string
  handover_note?: string
  to_shift: string
  to_operator: string
  task: RelayTask
  field_order: FieldOrder
  receipts: RelayReceipt[]
  returns: RelayReturnRecord[]
  field_reviews: FieldReview[]
  settlement: Settlement | null
  events: GapEvent[]
  linked_locations?: RelayLocation[]
  device?: Record<string, unknown> | null
  flags?: Record<string, boolean>
  handover_review?: HandoverReview
}

export interface BoardResult {
  items: GapReport[]
  total: number
  stats: Record<string, number>
}

export interface RelayActionResponse {
  ok: boolean
  message: string
  report?: GapReport | null
}

async function send<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init)
  const data = (await response.json().catch(() => null)) as (T & { message?: string; ok?: boolean }) | null
  if (!response.ok || data?.ok === false) {
    throw new Error(data?.message || `接力台接口请求失败（${response.status}）`)
  }
  return data as T
}

function postAction(path: string, body: Record<string, unknown> = {}): Promise<RelayActionResponse> {
  return send<RelayActionResponse>(path, { method: 'POST', body: JSON.stringify(body) })
}

export function fetchBoard(): Promise<BoardResult> {
  return send<BoardResult>('/api/gap-relay/board')
}

export function fetchGap(gapId: number | string): Promise<GapReport> {
  return send<GapReport>(`/api/gap-relay/gaps/${gapId}`)
}

export function claimGap(gapId: number, operator: string): Promise<RelayActionResponse> {
  return postAction(`/api/gap-relay/gaps/${gapId}/claim`, { operator })
}

export function handLocationToReview(locId: number, operator: string): Promise<RelayActionResponse> {
  return postAction(`/api/gap-relay/location/${locId}/hand-review`, { operator })
}

export function confirmLocationReview(
  locId: number,
  body: {
    reviewer: string
    period_confirmed: boolean
    actual_shift: string
    authority_confirmed: boolean
    note?: string
  },
): Promise<RelayActionResponse> {
  return postAction(`/api/gap-relay/location/${locId}/confirm`, body)
}

export function returnMeasurement(
  locId: number,
  body: { operator: string; reason: string },
): Promise<RelayActionResponse> {
  return postAction(`/api/gap-relay/location/${locId}/return-measurement`, body)
}

export function submitFieldReview(
  gapId: number,
  body: Record<string, string>,
): Promise<RelayActionResponse> {
  return postAction(`/api/gap-relay/gaps/${gapId}/submit-field-review`, body)
}

export function verifyFieldReview(gapId: number, reviewer: string): Promise<RelayActionResponse> {
  return postAction(`/api/gap-relay/gaps/${gapId}/verify-field-review`, { reviewer })
}

export function settleGap(gapId: number, operator: string, note?: string): Promise<RelayActionResponse> {
  return postAction(`/api/gap-relay/gaps/${gapId}/settle`, { operator, note })
}

export function endTask(gapId: number, operator: string, note?: string): Promise<RelayActionResponse> {
  return postAction(`/api/gap-relay/gaps/${gapId}/end-task`, { operator, note })
}

export function createGap(body: Record<string, string>): Promise<RelayActionResponse> {
  return postAction('/api/gap-relay/gaps', body)
}
