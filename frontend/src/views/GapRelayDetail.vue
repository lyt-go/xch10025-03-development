<template>
  <section class="page gap-detail" data-testid="gap-detail">
    <RouterLink to="/gap-relay" class="back-link" data-testid="detail-back">← 返回断报接力台看板</RouterLink>

    <p v-if="loadError" class="error-text" role="alert">{{ loadError }}</p>
    <p v-else-if="loading || !report" class="loading-text">正在载入断报详情…</p>

    <template v-else>
      <!-- 页头 -->
      <header class="detail-head">
        <div>
          <div class="title-line">
            <h2 :data-testid="`gap-title-${report.id}`">{{ report.title }}</h2>
            <span class="badge" :class="reportBadge(report.status)" data-testid="gap-status">{{ report.status }}</span>
            <span class="badge" :class="taskBadge(report.task.status)" data-testid="task-status">{{ report.task.status }}</span>
          </div>
          <p class="page-desc">
            单号 <strong>{{ report.code }}</strong> · 设备
            <RouterLink to="/tracking_device" class="plain-link">{{ report.device_code }}</RouterLink>
            （{{ report.animal || '未绑定对象' }}）· {{ report.site || '' }} · {{ report.segment }}断报
          </p>
        </div>
        <div class="page-actions operator-box">
          <label class="operator-pick">
            <span>当前操作人</span>
            <select v-model="operator" data-testid="relay-operator">
              <option value="索南">索南（乙班接班员）</option>
              <option value="张凤龙">张凤龙（甲班/上一班）</option>
              <option value="王国栋">王国栋（复核员）</option>
              <option value="李雪茹">李雪茹</option>
              <option value="陈小东">陈小东</option>
            </select>
          </label>
        </div>
      </header>

      <p v-if="notice" class="notice" :class="notice.type === 'ok' ? 'notice-ok' : 'notice-error'"
         data-testid="relay-notice" role="status">{{ notice.text }}</p>

      <div class="detail-grid">
        <div class="main-col">
          <!-- 断报区间 -->
          <article class="panel" data-testid="gap-interval-panel">
            <h3>断报区间与待补时段</h3>
            <dl class="info-grid">
              <div><dt>段别</dt><dd><span class="segment-tag">{{ report.segment }}</span></dd></div>
              <div><dt>断报区间</dt><dd class="mono">{{ report.gap_interval_text }}</dd></div>
              <div><dt>缺测点</dt><dd>{{ report.missing_point || '—' }}</dd></div>
              <div><dt>断报原因</dt><dd>{{ report.reason || '—' }}</dd></div>
              <div><dt>交班说明</dt><dd>{{ report.handover_note || '—' }}</dd></div>
            </dl>
          </article>

          <!-- 位置记录核对 -->
          <article class="panel" data-testid="location-check-panel">
            <h3>位置记录核对 <span class="panel-hint">（待补时段内的迟到定位与实测）</span></h3>
            <div class="table-scroll">
              <table class="data-table loc-table">
                <thead>
                  <tr>
                    <th>位置记录</th><th>记录时间</th><th>经纬度</th><th>数据来源</th><th>接力状态</th><th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  <template v-for="loc in report.linked_locations || []" :key="String(loc.id)">
                    <tr :data-testid="`loc-row-${loc.id}`" :class="{ 'row-returned': loc.relay_return_state === '已退回' }">
                      <td><strong>#{{ loc.id }}</strong></td>
                      <td class="mono">{{ loc['记录时间'] }}</td>
                      <td>{{ loc['经纬度'] }}</td>
                      <td>{{ loc['数据来源'] }}<div class="cell-sub">班次：{{ loc['采集班次'] || '未知' }} / 回传：{{ loc['回传人'] || '—' }}</div></td>
                      <td>
                        <span class="badge" :class="locStateBadge(loc)">{{ locStateText(loc) }}</span>
                        <div v-if="loc.processing_receipt_no" class="cell-sub ok-text">回执 {{ loc.processing_receipt_no }}</div>
                        <div v-if="loc.relay_return_no" class="cell-sub return-text">退回单 {{ loc.relay_return_no }}</div>
                      </td>
                      <td class="row-actions">
                        <!-- 迟到定位：送交复核 -->
                        <button v-if="isLate(loc) && loc.relay_review_state !== '已回执' && loc.relay_return_state !== '已退回' && loc.relay_review_state !== '待复核'"
                                class="link" :data-testid="`hand-review-${loc.id}`" type="button"
                                :disabled="busyAction === `hand-${loc.id}`"
                                @click="onHand(loc)">
                          {{ busyAction === `hand-${loc.id}` ? '送交中…' : '送交复核' }}
                        </button>
                        <RouterLink v-if="loc.relay_gap_id" class="link relay-link"
                                    :to="`/gap-relay/${loc.relay_gap_id}`">接力详情</RouterLink>
                        <!-- 来源不清实测：退回 -->
                        <button v-if="isUnexplainedMeasurement(loc) && loc.relay_return_state !== '已退回'"
                                class="link action-warn" :data-testid="`return-measure-${loc.id}`" type="button"
                                @click="toggleReturnForm(loc.id, true)">退回实测</button>
                        <span v-else-if="isUnexplainedMeasurement(loc) && loc.relay_return_state === '已退回'"
                              class="muted-text">已退回，原记录保留</span>
                        <!-- 乙班实地复核 -->
                        <template v-if="isFieldReview(loc)">
                          <span v-if="isReviewVerified(loc)" class="ok-text">实测已核实</span>
                          <button v-else class="link" :data-testid="`verify-field-${loc.id}`" type="button"
                                  :disabled="busyAction === 'verify'" @click="onVerifyField">核实实测出处</button>
                        </template>
                        <span v-if="isLate(loc) && loc.relay_review_state === '待复核'" class="muted-text">复核员确认中↓</span>
                        <span v-if="isLate(loc) && loc.relay_review_state === '已回执'" class="ok-text">已生成回执</span>
                      </td>
                    </tr>

                    <!-- 复核员确认出处表单（迟到定位待复核） -->
                    <tr v-if="isLate(loc) && loc.relay_review_state === '待复核'" class="form-row">
                      <td colspan="6">
                        <div class="review-form" :data-testid="`confirm-form-${loc.id}`">
                          <h4>复核员确认出处 · 位置记录 #{{ loc.id }}</h4>
                          <p class="form-line">
                            ① 采集时段核对：记录时间 <strong class="mono">{{ loc['记录时间'] }}</strong>
                            是否落在断报区间 <strong class="mono">{{ report.gap_interval_text }}</strong> 内 ——
                            <span :class="periodOk(loc) ? 'ok-text' : 'return-text'">
                              {{ periodOk(loc) ? '区间一致' : '不在区间内' }}
                            </span>
                          </p>
                          <div class="form-grid-3">
                            <label class="create-field">
                              <span>复核员</span>
                              <input v-model="confirmForm[loc.id].reviewer" :data-testid="`confirm-reviewer-${loc.id}`" />
                            </label>
                            <label class="create-field">
                              <span>② 实际班次</span>
                              <select v-model="confirmForm[loc.id].shift" :data-testid="`confirm-shift-${loc.id}`">
                                <option value="甲班">甲班（上一班）</option>
                                <option value="乙班">乙班（接班班）</option>
                              </select>
                            </label>
                            <label class="create-field check-field">
                              <span>核实意见</span>
                              <label class="check-line">
                                <input type="checkbox" v-model="confirmForm[loc.id].period"
                                       :data-testid="`confirm-period-${loc.id}`" />
                                采集时段核实通过
                              </label>
                              <label class="check-line">
                                <input type="checkbox" v-model="confirmForm[loc.id].authority"
                                       :data-testid="`confirm-authority-${loc.id}`" />
                                确认有权送入本次断报
                              </label>
                            </label>
                          </div>
                          <div class="page-actions">
                            <button class="btn primary" :data-testid="`confirm-submit-${loc.id}`" type="button"
                                    :disabled="busyAction === `confirm-${loc.id}`"
                                    @click="onConfirm(loc)">
                              {{ busyAction === `confirm-${loc.id}` ? '确认中…' : '③ 确认出处并生成定位处理回执' }}
                            </button>
                          </div>
                        </div>
                      </td>
                    </tr>

                    <!-- 退回实测表单 -->
                    <tr v-if="isUnexplainedMeasurement(loc) && returnDraft[loc.id]?.open && loc.relay_return_state !== '已退回'"
                        class="form-row">
                      <td colspan="6">
                        <div class="review-form return-form" :data-testid="`return-form-${loc.id}`">
                          <h4>退回来源说不清的独立实测 · 位置记录 #{{ loc.id }}</h4>
                          <label class="create-field">
                            <span>退回原因（将写入退回记录，原位置记录保留）</span>
                            <textarea v-model="returnDraft[loc.id].reason" rows="2"
                                      :data-testid="`return-reason-${loc.id}`"></textarea>
                          </label>
                          <div class="page-actions">
                            <button class="btn action-warn-btn" :data-testid="`return-confirm-${loc.id}`" type="button"
                                    :disabled="busyAction === `return-${loc.id}`"
                                    @click="onReturn(loc)">
                              {{ busyAction === `return-${loc.id}` ? '退回中…' : '确认退回该实测' }}
                            </button>
                            <button class="btn" type="button" @click="toggleReturnForm(loc.id, false)">取消</button>
                          </div>
                        </div>
                      </td>
                    </tr>
                  </template>
                  <tr v-if="!(report.linked_locations || []).length">
                    <td colspan="6" class="empty-state">位置记录中暂无关联本断报单的数据</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </article>

          <!-- 现场复核单 -->
          <article class="panel" data-testid="field-order-panel">
            <h3>现场复核单 {{ report.field_order.code }}
              <span class="badge" :class="orderBadge(report.field_order.status)">{{ report.field_order.status }}</span>
            </h3>
            <dl class="info-grid">
              <div><dt>签发</dt><dd>{{ report.field_order.issued_by }} · {{ report.field_order.issued_at }}</dd></div>
              <div><dt>领取</dt><dd>{{ report.field_order.claimant || '—' }} · {{ report.field_order.claimed_at || '未领取' }}</dd></div>
              <div><dt>复核范围</dt><dd>{{ report.field_order.scope }}</dd></div>
            </dl>
            <div class="usage-box" data-testid="order-usage">
              <strong>这笔结果怎样用于中段：</strong>
              {{ report.field_order.usage_note }}
            </div>

            <div class="submit-state">
              <span v-if="report.field_order.independent_submit_allowed && report.task.status === '进行中'"
                    class="badge badge-green" data-testid="order-submit-allowed">
                仍可发出独立实地复核的提交请求
              </span>
              <span v-else-if="report.field_order.submission" class="badge badge-green" data-testid="order-submitted">
                独立实地复核已提交，不可重复发起
              </span>
              <span v-else class="badge badge-gray" data-testid="order-submit-closed">
                当前不可提交实地复核（任务{{ report.task.status }}）
              </span>
              <button v-if="report.task.status === '待领取'" class="btn primary" data-testid="claim-order"
                      type="button" :disabled="busyAction === 'claim'" @click="onClaim">
                {{ busyAction === 'claim' ? '领取中…' : '接班员核对待补时段并领取复核单' }}
              </button>
            </div>

            <!-- 提交实地复核 -->
            <form v-if="report.field_order.independent_submit_allowed && report.task.status === '进行中'"
                  class="field-form" data-testid="field-review-form" @submit.prevent="onSubmitFieldReview">
              <h4>乙班独立实地复核提交（现场取点）</h4>
              <div class="form-grid-3">
                <label class="create-field">
                  <span>取点时间</span>
                  <input v-model="fieldForm.collect_time" type="datetime-local" data-testid="field-review-time" />
                </label>
                <label class="create-field">
                  <span>现场经纬度 *</span>
                  <input v-model="fieldForm['经纬度']" placeholder="如 34.602°N,92.487°E" data-testid="field-review-lnglat" />
                </label>
                <label class="create-field">
                  <span>海拔高度</span>
                  <input v-model="fieldForm['海拔高度']" placeholder="如 4932m" data-testid="field-review-alt" />
                </label>
                <label class="create-field">
                  <span>移动速度</span>
                  <input v-model="fieldForm['移动速度']" data-testid="field-review-speed" />
                </label>
                <label class="create-field">
                  <span>温度读数</span>
                  <input v-model="fieldForm['温度读数']" placeholder="如 -4°C" data-testid="field-review-temp" />
                </label>
                <label class="create-field span-2">
                  <span>复核结果说明</span>
                  <input v-model="fieldForm.result_note" placeholder="到达缺测点取点情况、与迟到定位是否吻合"
                         data-testid="field-review-note" />
                </label>
              </div>
              <button class="btn primary" data-testid="field-review-submit" type="submit"
                      :disabled="busyAction === 'field-submit'">
                {{ busyAction === 'field-submit' ? '提交中…' : '提交独立实地复核请求' }}
              </button>
            </form>

            <!-- 已提交的实测 -->
            <div v-for="rv in report.field_reviews" :key="rv.id" class="review-record" data-testid="field-review-record">
              <div class="review-record-head">
                <strong>实地实测 #{{ rv.location_id }}</strong>
                <span class="badge" :class="rv.verified ? 'badge-green' : 'badge-amber'">
                  {{ rv.verified ? `已核实（${rv.verified_by}）` : '待复核员核实' }}
                </span>
              </div>
              <p class="cell-sub">采集 {{ rv.collect_time }} · {{ rv['经纬度'] }} / {{ rv['海拔高度'] }} · 提交人 {{ rv.operator }} · {{ rv.submitted_at }}</p>
              <p>{{ rv.result_note || '（无结果说明）' }}</p>
              <button v-if="!rv.verified" class="btn" data-testid="verify-field-review" type="button"
                      :disabled="busyAction === 'verify'" @click="onVerifyField">
                复核员核实这笔实测出处
              </button>
            </div>
          </article>

          <!-- 结清依据 -->
          <article class="panel" data-testid="settlement-panel">
            <h3>结清依据</h3>
            <template v-if="!report.settlement">
              <p class="panel-desc">
                只有经复核确认出处的迟到定位（定位处理回执）或已核实的实地实测才能消缺；
                未确认出处的补传点、来源不清且未处理的实测不能写进结清依据。
                补传与实测即使都核实，也只结清同一个中段缺口。
              </p>
              <button class="btn primary big-btn" data-testid="settle-gap" type="button"
                      :disabled="busyAction === 'settle'" @click="onSettle">
                {{ busyAction === 'settle' ? '结清中…' : '核对依据并结清本次断报' }}
              </button>
            </template>
            <template v-else>
              <div class="settle-head">
                <span class="badge badge-green">已结清 {{ report.settlement.settlement_no }}</span>
                <span class="gap-count" data-testid="settled-gap-count">本次结清缺口数：<strong>{{ report.settlement.closed_gap_count }}</strong>（同一断报区间）</span>
                <span class="cell-sub">{{ report.settlement.settled_by }} · {{ report.settlement.settled_at }}</span>
              </div>
              <div class="adoption-grid">
                <div class="adopt-card primary-adopt">
                  <span class="adopt-label">最终采纳</span>
                  <strong>{{ report.settlement.primary_adoption.label }}</strong>
                  <p v-if="report.settlement.primary_adoption.receipt_no">
                    回执 {{ report.settlement.primary_adoption.receipt_no }} · 位置记录 #{{ report.settlement.primary_adoption.location_id }}
                    · {{ report.settlement.primary_adoption.record_time }}
                  </p>
                  <p v-else>位置记录 #{{ report.settlement.primary_adoption.location_id }} · {{ report.settlement.primary_adoption.collect_time }}</p>
                </div>
                <div class="adopt-card" :class="{ 'adopt-empty': !report.settlement.accompanying }">
                  <span class="adopt-label">附有后来实测</span>
                  <template v-if="report.settlement.accompanying">
                    <strong>{{ report.settlement.accompanying.label }}</strong>
                    <p>位置记录 #{{ report.settlement.accompanying.location_id }} · {{ report.settlement.accompanying.collect_time }} · {{ report.settlement.accompanying.operator }}</p>
                  </template>
                  <p v-else>本单未附接班班后来的实地实测</p>
                </div>
              </div>
              <div class="basis-list">
                <p><strong>计入依据的回执：</strong>
                  <span v-if="!report.settlement.basis_receipts.length" class="muted-text">无</span>
                  <span v-for="rc in report.settlement.basis_receipts" :key="rc.id" class="evi-chip on">
                    {{ rc.receipt_no }}（#{{ rc.location_id }}，{{ rc.verified_shift }}，{{ rc.reviewer }}）
                  </span>
                </p>
                <p><strong>计入依据的实测：</strong>
                  <span v-if="!report.settlement.basis_field_reviews.length" class="muted-text">无</span>
                  <span v-for="rv in report.settlement.basis_field_reviews" :key="rv.id" class="evi-chip on">
                    位置#{{ rv.location_id }}（{{ rv.operator }}，已核实）
                  </span>
                </p>
                <p v-if="report.settlement.excluded_returns.length">
                  <strong>结清前退回、排除在依据外：</strong>
                  <span v-for="rt in report.settlement.excluded_returns" :key="rt.return_no" class="evi-chip warn">
                    {{ rt.return_no }}（#{{ rt.location_id }}）
                  </span>
                </p>
              </div>
              <p class="rule-note">{{ report.settlement.rule }}</p>
            </template>
          </article>
        </div>

        <aside class="side-col">
          <!-- 上一班交接核查 -->
          <article class="panel handover-panel" data-testid="handover-review">
            <h3>上一班交接核查</h3>
            <p class="panel-desc">上一班重新进入本详情页时，据此核查接班人员是否实际做了中段实地复核，以及区间最终采纳了什么。</p>
            <div class="shift-flow">
              <div class="shift-node">
                <span class="shift-role">上一班 · {{ report.from_shift }}</span>
                <strong>{{ report.from_operator }}</strong>
                <span class="cell-sub">交接 {{ report.handed_at }}</span>
              </div>
              <span class="shift-arrow">→</span>
              <div class="shift-node incoming">
                <span class="shift-role">接班班 · {{ report.to_shift }}</span>
                <strong>{{ report.to_operator }}</strong>
                <span class="cell-sub">领取 {{ report.task.claimed_at || '—' }}</span>
                <span class="cell-sub">到场 {{ report.task.arrived_at || '—' }}</span>
              </div>
            </div>
            <div class="review-verdict" :class="report.handover_review?.field_review_performed ? 'verdict-yes' : 'verdict-no'"
                 data-testid="field-review-performed">
              中段实地复核：{{ report.handover_review?.field_review_performed ? '已实际做' : '未做' }}
            </div>
            <ul v-if="report.handover_review?.field_reviews?.length" class="verdict-evidence">
              <li v-for="rv in report.handover_review.field_reviews" :key="rv.id">
                位置记录 #{{ rv.location_id }} · {{ rv.collect_time }} · {{ rv['经纬度'] }}
                <span :class="rv.verified ? 'ok-text' : 'return-text'">{{ rv.verified ? '（已核实）' : '（待核实）' }}</span>
              </li>
            </ul>
            <p class="conclusion-box" data-testid="handover-conclusion">{{ report.handover_review?.conclusion }}</p>
          </article>

          <!-- 接班任务 -->
          <article class="panel" data-testid="task-panel">
            <h3>接班任务 {{ report.task.code }}
              <span class="badge" :class="taskBadge(report.task.status)">{{ report.task.status }}</span>
            </h3>
            <dl class="info-grid">
              <div><dt>领取时间</dt><dd>{{ report.task.claimed_at || '—' }}</dd></div>
              <div><dt>现场状态</dt><dd>{{ report.task.onsite_state || '—' }}</dd></div>
            </dl>
            <template v-if="report.task.status !== '已结束'">
              <label class="create-field">
                <span>结束备注（可选）</span>
                <input v-model="endNote" data-testid="end-task-note" placeholder="如：实测未取点，仅靠迟到补传结清" />
              </label>
              <button class="btn primary big-btn" data-testid="end-task" type="button"
                      :disabled="busyAction === 'end'" @click="onEndTask">
                {{ busyAction === 'end' ? '结束中…' : '将接班任务转为结束' }}
              </button>
              <p class="panel-hint">结束时系统如实记录中段实地复核是否做过；实测未做不会写成完成。</p>
            </template>
            <div v-else-if="report.task.end_record" class="end-record" data-testid="task-end-record">
              <p><strong>结束时间：</strong>{{ report.task.end_record.ended_at }}（{{ report.task.end_record.ended_by }}）</p>
              <div class="end-verdict" :class="report.task.end_record.field_review_marked_complete ? 'verdict-yes' : 'verdict-no'">
                中段实地复核：{{ report.task.end_record.field_review_completion }}
                <span data-testid="end-field-complete">完成标记：{{ report.task.end_record.field_review_marked_complete ? '是' : '否' }}</span>
              </div>
              <p><strong>断报结清：</strong>{{ report.task.end_record.gap_settled ? '已结清' : '未结清' }}</p>
              <p class="conclusion-box">{{ report.task.end_record.conclusion }}</p>
              <p v-if="report.task.end_record.note" class="cell-sub">备注：{{ report.task.end_record.note }}</p>
            </div>
          </article>

          <!-- 退回记录 -->
          <article class="panel" data-testid="returns-panel">
            <h3>退回记录（{{ report.returns.length }}）</h3>
            <p v-if="!report.returns.length" class="empty-state">暂无退回；结清前可退回来源说不清的独立实测。</p>
            <div v-for="rt in report.returns" :key="rt.id" class="return-record">
              <div class="review-record-head">
                <strong>{{ rt.return_no }} · 位置#{{ rt.location_id }}</strong>
                <span class="badge badge-red">已退回</span>
              </div>
              <p>{{ rt.reason }}</p>
              <p class="cell-sub">{{ rt.operator }} · {{ rt.returned_at }} · 原记录保留：{{ rt.original_record_preserved ? '是' : '否' }}</p>
            </div>
          </article>

          <!-- 时间线 -->
          <article class="panel" data-testid="relay-timeline">
            <h3>接力时间线</h3>
            <ol class="timeline">
              <li v-for="ev in [...report.events].reverse()" :key="ev.at + ev.type + ev.text" class="timeline-item">
                <span class="timeline-dot"></span>
                <div>
                  <p class="timeline-text">{{ ev.text }}</p>
                  <p class="cell-sub mono">{{ ev.at }} · {{ ev.actor }}</p>
                </div>
              </li>
            </ol>
          </article>
        </aside>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import {
  fetchGap, claimGap, handLocationToReview, confirmLocationReview,
  returnMeasurement, submitFieldReview, verifyFieldReview, settleGap, endTask,
  type GapReport, type RelayLocation, type RelayActionResponse,
} from '@/api/gap-relay'

const route = useRoute()
const gapId = computed(() => String(route.params.gapId ?? ''))

const report = ref<GapReport | null>(null)
const loading = ref(true)
const loadError = ref('')
const notice = ref<{ type: 'ok' | 'error'; text: string } | null>(null)
const busyAction = ref('')
const operator = ref('索南')
const reviewer = ref('王国栋')
const endNote = ref('')

interface ConfirmForm { reviewer: string; shift: string; period: boolean; authority: boolean }
const confirmForm = ref<Record<number, ConfirmForm>>({})
const returnDraft = ref<Record<number, { open: boolean; reason: string }>>({})
const fieldForm = ref<Record<string, string>>({
  collect_time: '', '经纬度': '', '海拔高度': '', '移动速度': '0.0km/h',
  '温度读数': '', result_note: '',
})

function isLate(loc: RelayLocation): boolean {
  return loc.relay_kind === 'late_location'
}
function isUnexplainedMeasurement(loc: RelayLocation): boolean {
  return loc.relay_kind === 'field_measurement'
}
function isFieldReview(loc: RelayLocation): boolean {
  return loc.relay_kind === 'field_review'
}
function isReviewVerified(loc: RelayLocation): boolean {
  return report.value?.field_reviews.some((rv) => rv.location_id === loc.id && rv.verified) ?? false
}
function periodOk(loc: RelayLocation): boolean {
  const start = report.value?.gap_start.replace(' ', 'T') ?? ''
  const end = report.value?.gap_end.replace(' ', 'T') ?? ''
  const t = String(loc['记录时间'] ?? '').replace(' ', 'T')
  return !!start && !!end && t >= start && t <= end
}
function locStateText(loc: RelayLocation): string {
  if (loc.relay_return_state === '已退回') return `已退回 ${loc.relay_return_no ?? ''}`
  if (loc.relay_review_state === '已回执') return `已确认出处 ${loc.processing_receipt_no ?? ''}`
  if (loc.relay_review_state === '待复核') return '待复核员确认出处'
  if (loc.relay_kind === 'field_review') return isReviewVerified(loc) ? '实地复核已核实' : '实地复核待核实'
  if (loc.relay_source_state === '出处存疑') return '来源说不清'
  if (loc.relay_kind === 'late_location') return '迟到定位·待送交复核'
  return String(loc.relay_source_state || '已接收')
}
function locStateBadge(loc: RelayLocation): string {
  if (loc.relay_return_state === '已退回') return 'badge-red'
  if (loc.relay_review_state === '已回执' || isReviewVerified(loc)) return 'badge-green'
  if (loc.relay_review_state === '待复核') return 'badge-blue'
  if (loc.relay_source_state === '出处存疑') return 'badge-red'
  return 'badge-amber'
}
function taskBadge(status: string): string {
  return status === '已结束' ? 'badge-gray' : status === '进行中' ? 'badge-blue' : 'badge-amber'
}
function orderBadge(status: string): string {
  if (status === '已提交') return 'badge-green'
  if (status === '已领取') return 'badge-blue'
  return 'badge-amber'
}
function reportBadge(status: string): string {
  if (status === '已结清') return 'badge-green'
  if (status === '接力中') return 'badge-blue'
  return 'badge-amber'
}

function initDrafts(data: GapReport) {
  confirmForm.value = {}
  returnDraft.value = {}
  for (const loc of data.linked_locations || []) {
    if (loc.relay_review_state === '待复核') {
      confirmForm.value[loc.id] = {
        reviewer: reviewer.value,
        shift: String(loc['采集班次'] || '甲班'),
        period: true,
        authority: true,
      }
    }
    if (isUnexplainedMeasurement(loc) && loc.relay_return_state !== '已退回') {
      returnDraft.value[loc.id] = {
        open: false,
        reason: '来源说不清：无采集人签字、无法核实实际班次，退回待查',
      }
    }
  }
}

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const data = await fetchGap(gapId.value)
    report.value = data
    initDrafts(data)
  } catch (error) {
    loadError.value = error instanceof Error ? error.message : '断报详情读取失败'
  } finally {
    loading.value = false
  }
}

async function run(key: string, fn: () => Promise<RelayActionResponse>) {
  busyAction.value = key
  notice.value = null
  try {
    const result = await fn()
    if (!result.ok) {
      notice.value = { type: 'error', text: result.message }
      return
    }
    if (result.report) {
      report.value = result.report
      initDrafts(result.report)
    } else {
      await load()
    }
    notice.value = { type: 'ok', text: result.message }
  } catch (error) {
    notice.value = { type: 'error', text: error instanceof Error ? error.message : '操作失败' }
  } finally {
    busyAction.value = ''
  }
}

function onClaim() {
  if (!report.value) return
  void run('claim', () => claimGap(report.value!.id, operator.value))
}
function onHand(loc: RelayLocation) {
  void run(`hand-${loc.id}`, () => handLocationToReview(loc.id, operator.value))
}
function onConfirm(loc: RelayLocation) {
  const form = confirmForm.value[loc.id]
  if (!form) return
  void run(`confirm-${loc.id}`, () => confirmLocationReview(loc.id, {
    reviewer: form.reviewer || reviewer.value,
    period_confirmed: form.period,
    actual_shift: form.shift,
    authority_confirmed: form.authority,
  }))
}
function toggleReturnForm(locId: number, open: boolean) {
  if (!returnDraft.value[locId]) {
    returnDraft.value[locId] = { open, reason: '来源说不清：无法核实采集人与实际班次，退回待查' }
  } else {
    returnDraft.value[locId].open = open
  }
}
function onReturn(loc: RelayLocation) {
  const draft = returnDraft.value[loc.id]
  void run(`return-${loc.id}`, () => returnMeasurement(loc.id, {
    operator: operator.value,
    reason: draft?.reason || '来源说不清，退回待查',
  }))
}
function onSubmitFieldReview() {
  if (!report.value) return
  if (!fieldForm.value['经纬度'].trim()) {
    notice.value = { type: 'error', text: '请填写现场经纬度（实际取点）后再提交实地复核' }
    return
  }
  void run('field-submit', () => submitFieldReview(report.value!.id, {
    ...fieldForm.value,
    operator: operator.value,
  }))
}
function onVerifyField() {
  if (!report.value) return
  void run('verify', () => verifyFieldReview(report.value!.id, reviewer.value))
}
function onSettle() {
  if (!report.value) return
  void run('settle', () => settleGap(report.value!.id, operator.value))
}
function onEndTask() {
  if (!report.value) return
  void run('end', () => endTask(report.value!.id, operator.value, endNote.value))
}

onMounted(load)
watch(gapId, load)
</script>

<style scoped>
.back-link { display: inline-block; margin-bottom: 10px; color: #175849; font-size: 13px; text-decoration: none; }
.back-link:hover { text-decoration: underline; }
.loading-text { padding: 40px; text-align: center; color: var(--muted); }
.detail-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; }
.title-line { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.title-line h2 { margin: 0; font-size: clamp(20px, 2.6vw, 30px); }
.operator-box { align-items: flex-end; }
.operator-pick { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.operator-pick select { padding: 8px 10px; border: 1px solid #9eafa4; border-radius: 6px; font: inherit; min-width: 200px; }
.notice { padding: 10px 14px; border-radius: 8px; font-size: 13px; margin: 12px 0; line-height: 1.6; }
.notice-ok { background: #dcfce7; color: #166534; border: 1px solid #bbf7d0; }
.notice-error { background: #fee2e2; color: #991b1b; border: 1px solid #fecaca; }
.detail-grid { display: grid; grid-template-columns: minmax(0, 1.7fr) minmax(300px, 1fr); gap: 16px; align-items: start; }
.main-col, .side-col { display: flex; flex-direction: column; gap: 16px; min-width: 0; }
.panel { background: #fff; border: 1px solid var(--border); border-radius: 12px; padding: 18px; }
.panel h3 { margin: 0 0 12px; font-size: 16px; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.panel-hint { font-size: 12px; color: var(--muted); font-weight: normal; }
.panel-desc { font-size: 13px; color: #50665e; line-height: 1.8; margin: 0 0 12px; }
.info-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px 18px; margin: 0; }
.info-grid dt { font-size: 12px; color: var(--muted); margin-bottom: 2px; }
.info-grid dd { margin: 0; font-size: 13px; line-height: 1.6; }
.mono { font-family: 'IBM Plex Mono', monospace; font-size: 12px; }
.cell-sub { font-size: 12px; color: var(--muted); margin-top: 2px; }
.plain-link { color: #175849; text-decoration: none; font-weight: 600; }
.plain-link:hover { text-decoration: underline; }
.segment-tag { display: inline-block; padding: 2px 10px; border-radius: 12px; background: #e6ede7; color: #163e32; font-size: 12px; font-weight: 600; }
.badge { display: inline-block; padding: 2px 9px; border-radius: 10px; font-size: 12px; font-weight: 600; white-space: nowrap; }
.badge-green { background: #dcfce7; color: #166534; }
.badge-blue { background: #dbeafe; color: #1e40af; }
.badge-amber { background: #fef3c7; color: #92400e; }
.badge-gray { background: #e5e7eb; color: #374151; }
.badge-red { background: #fee2e2; color: #991b1b; }
.ok-text { color: #166534; font-weight: 600; }
.return-text { color: #991b1b; font-weight: 600; }
.muted-text { color: var(--muted); }
.relay-link { margin-left: 8px; }
.row-returned { background: #fff7f7; }
.form-row td { background: #f8faf8; padding: 0; }
.review-form { padding: 14px 16px; border-top: 1px dashed var(--border); }
.review-form h4 { margin: 0 0 10px; font-size: 14px; color: #163e32; }
.form-line { font-size: 13px; line-height: 1.8; margin: 0 0 10px; }
.form-grid-3 { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px 12px; }
.form-grid-3 .span-2 { grid-column: span 2; }
.check-field { display: flex; flex-direction: column; gap: 6px; }
.check-line { display: flex; align-items: center; gap: 6px; font-size: 12px; color: #344e40; }
.create-field { display: block; margin-bottom: 10px; }
.create-field span { display: block; color: var(--muted); font-size: 12px; margin-bottom: 4px; }
.create-field input, .create-field select, .create-field textarea {
  width: 100%; font: inherit; border: 1px solid #9eafa4; border-radius: 6px; padding: 8px;
}
.usage-box {
  background: #eef5ea; border: 1px solid #cfe0c6; border-radius: 8px;
  padding: 10px 12px; font-size: 13px; line-height: 1.8; color: #27452f; margin: 12px 0;
}
.submit-state { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 12px; }
.field-form { border-top: 1px dashed var(--border); padding-top: 12px; }
.field-form h4, .review-record h4 { margin: 0 0 10px; font-size: 14px; }
.review-record, .return-record {
  border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; margin-top: 10px; background: #fafcfb;
}
.review-record p, .return-record p { margin: 6px 0; font-size: 13px; line-height: 1.7; }
.review-record-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.big-btn { min-height: 44px; font-size: 15px; padding: 10px 22px; }
.action-warn-btn { background: #b42318; border-color: #b42318; color: #fff; }
.settle-head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 12px; }
.gap-count { font-size: 14px; }
.gap-count strong { font-size: 20px; color: #166534; font-family: 'IBM Plex Mono', monospace; }
.adoption-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 12px; }
.adopt-card { border: 1px solid var(--border); border-radius: 10px; padding: 12px; background: #f8faf8; }
.adopt-card.primary-adopt { border-color: #86b79a; background: #f0f8f2; }
.adopt-card.adopt-empty { opacity: 0.75; }
.adopt-label { display: block; font-size: 12px; color: var(--muted); margin-bottom: 6px; }
.adopt-card strong { font-size: 14px; color: #163e32; }
.adopt-card p { font-size: 12px; margin: 6px 0 0; line-height: 1.7; color: #50665e; }
.basis-list p { font-size: 13px; line-height: 2; margin: 4px 0; }
.evi-chip {
  display: inline-block; font-size: 11px; padding: 1px 8px; border-radius: 10px;
  background: #dcfce7; color: #166534; border: 1px solid #bbf7d0; margin: 0 4px 2px 0;
}
.evi-chip.warn { background: #fee2e2; color: #991b1b; border-color: #fecaca; }
.rule-note { font-size: 12px; color: #50665e; background: #f6f8fb; border-radius: 8px; padding: 10px; line-height: 1.8; margin: 10px 0 0; }
.handover-panel { border-top: 3px solid #708c70; }
.shift-flow { display: flex; align-items: stretch; gap: 8px; margin: 12px 0; }
.shift-node { flex: 1; border: 1px solid var(--border); border-radius: 8px; padding: 10px; display: flex; flex-direction: column; gap: 2px; background: #fafcfb; }
.shift-node.incoming { border-color: #86b79a; background: #f0f8f2; }
.shift-role { font-size: 11px; color: var(--muted); }
.shift-arrow { align-self: center; color: #708c70; font-size: 18px; }
.review-verdict, .end-verdict {
  border-radius: 8px; padding: 10px 12px; font-size: 14px; font-weight: 700; margin: 10px 0;
  display: flex; justify-content: space-between; gap: 8px; flex-wrap: wrap;
}
.verdict-yes { background: #dcfce7; color: #166534; }
.verdict-no { background: #fef3c7; color: #92400e; }
.end-verdict span { font-weight: 600; font-size: 12px; }
.verdict-evidence { margin: 0 0 10px; padding-left: 18px; font-size: 12px; line-height: 1.9; }
.conclusion-box {
  font-size: 13px; line-height: 1.9; background: #f6f8fb; border-left: 3px solid #708c70;
  padding: 10px 12px; border-radius: 0 8px 8px 0; margin: 10px 0 0; color: #192e27;
}
.end-record p { font-size: 13px; line-height: 1.8; margin: 6px 0; }
.timeline { list-style: none; margin: 0; padding: 0; }
.timeline-item { display: flex; gap: 10px; position: relative; padding-bottom: 14px; }
.timeline-item:last-child { padding-bottom: 0; }
.timeline-dot { width: 9px; height: 9px; border-radius: 50%; background: #708c70; margin-top: 5px; flex: none; }
.timeline-item::before { content: ''; position: absolute; left: 4px; top: 16px; bottom: 0; width: 2px; background: var(--border); }
.timeline-item:last-child::before { display: none; }
.timeline-text { margin: 0; font-size: 13px; line-height: 1.7; }
@media (max-width: 1100px) {
  .detail-grid { grid-template-columns: 1fr; }
  .form-grid-3 { grid-template-columns: 1fr 1fr; }
}
@media (max-width: 720px) {
  .form-grid-3, .adoption-grid { grid-template-columns: 1fr; }
  .title-line h2 { font-size: 22px; }
}
</style>
