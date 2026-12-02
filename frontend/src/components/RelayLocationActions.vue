<template>
  <span v-if="hasRelay" class="relay-actions">
    <!-- 迟到定位：送交复核 -->
    <button
      v-if="isLate && state !== '已回执' && returnState !== '已退回' && reviewState !== '待复核'"
      class="link"
      :data-testid="`action-${row.id}-送交复核`"
      type="button"
      :disabled="busy"
      @click="onHand"
    >{{ busy ? '送交中…' : '送交复核' }}</button>

    <!-- 已送交待复核：在位置记录页也可直接确认出处 -->
    <button
      v-if="isLate && reviewState === '待复核'"
      class="link"
      :data-testid="`action-${row.id}-确认出处`"
      type="button"
      @click="openConfirm"
    >确认出处</button>

    <!-- 来源说不清的独立实测：退回 -->
    <button
      v-if="isUnexplained && returnState !== '已退回'"
      class="link action-warn"
      :data-testid="`action-${row.id}-退回实测`"
      type="button"
      :disabled="busy"
      @click="openReturn"
    >退回实测</button>

    <!-- 状态标记 -->
    <span v-if="isLate && state === '已回执'" class="relay-tag ok" :data-testid="`relay-receipt-${row.id}`">
      回执 {{ row.processing_receipt_no }}
    </span>
    <span v-if="returnState === '已退回'" class="relay-tag warn" :data-testid="`relay-returned-${row.id}`">
      已退回 {{ row.relay_return_no }}
    </span>
    <span v-if="isFieldReview" class="relay-tag ok">乙班实地复核</span>
    <RouterLink v-if="row.relay_gap_id" class="link relay-detail-link" :to="`/gap-relay/${row.relay_gap_id}`">
      接力详情
    </RouterLink>

    <span v-if="feedback" class="relay-feedback" :class="feedbackOk ? 'ok' : 'err'">{{ feedback }}</span>

    <!-- 退回原因弹窗 -->
    <div v-if="modal === 'return'" class="modal-backdrop" data-testid="relay-return-modal">
      <form class="modal relay-modal" @submit.prevent="submitReturn">
        <h3>退回来源说不清的实测 #{{ row.id }}</h3>
        <p class="modal-tip">原位置记录会完整保留，退回记录独立归档；未确认的实测不会写入结清依据。</p>
        <label class="create-field">
          <span>退回原因</span>
          <textarea v-model="reason" rows="3" data-testid="relay-return-reason"></textarea>
        </label>
        <p v-if="error" class="error-text" data-testid="relay-return-error">{{ error }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="modal = ''">取消</button>
          <button class="btn action-warn-btn" data-testid="relay-return-confirm" type="submit" :disabled="busy">
            {{ busy ? '提交中…' : '确认退回' }}
          </button>
        </div>
      </form>
    </div>

    <!-- 复核确认弹窗 -->
    <div v-if="modal === 'confirm'" class="modal-backdrop" data-testid="relay-confirm-modal">
      <form class="modal relay-modal" @submit.prevent="submitConfirm">
        <h3>复核员确认出处 · 迟到定位 #{{ row.id }}</h3>
        <p class="modal-tip">
          记录时间 {{ String(row['记录时间'] ?? '—') }}；请核实采集时段、实际班次与本次送入断报的权限，
          确认后才生成可供追踪设备引用的定位处理回执。
        </p>
        <label class="create-field">
          <span>复核员</span>
          <input v-model="reviewer" data-testid="relay-confirm-reviewer" />
        </label>
        <label class="create-field">
          <span>实际班次</span>
          <select v-model="shift" data-testid="relay-confirm-shift">
            <option value="甲班">甲班（上一班）</option>
            <option value="乙班">乙班（接班班）</option>
          </select>
        </label>
        <label class="check-line">
          <input type="checkbox" v-model="periodOkCheck" data-testid="relay-confirm-period" />
          采集时段与断报区间核对一致
        </label>
        <label class="check-line">
          <input type="checkbox" v-model="authorityCheck" data-testid="relay-confirm-authority" />
          确认该定位有权送入本次断报
        </label>
        <p v-if="error" class="error-text" data-testid="relay-confirm-error">{{ error }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="modal = ''">取消</button>
          <button class="btn primary" data-testid="relay-confirm-submit" type="submit" :disabled="busy">
            {{ busy ? '确认中…' : '确认出处并生成回执' }}
          </button>
        </div>
      </form>
    </div>
  </span>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import type { EntryRow } from '@/data/types'
import {
  handLocationToReview,
  confirmLocationReview,
  returnMeasurement,
} from '@/api/gap-relay'

const props = defineProps<{ row: EntryRow; operator?: string }>()
const emit = defineEmits<{ changed: [] }>()

const busy = ref(false)
const modal = ref<'' | 'return' | 'confirm'>('')
const error = ref('')
const feedback = ref('')
const feedbackOk = ref(true)
const reason = ref('来源说不清：无采集人签字、无法核实实际班次，退回待查')
const reviewer = ref('王国栋')
const shift = ref(String(props.row['采集班次'] || '甲班'))
const periodOkCheck = ref(true)
const authorityCheck = ref(true)

const hasRelay = computed(() => Boolean(props.row.relay_kind || props.row.relay_gap_code))
const isLate = computed(() => props.row.relay_kind === 'late_location')
const isUnexplained = computed(() => props.row.relay_kind === 'field_measurement')
const isFieldReview = computed(() => props.row.relay_kind === 'field_review')
const state = computed(() => String(props.row.relay_review_state ?? ''))
const returnState = computed(() => String(props.row.relay_return_state ?? ''))
const reviewState = computed(() => String(props.row.relay_review_state ?? ''))

function actor(): string {
  return props.operator || String(props.row['回传人'] ?? '') || '回传人员'
}

function showFeedback(ok: boolean, text: string) {
  feedbackOk.value = ok
  feedback.value = text
  window.setTimeout(() => {
    if (feedback.value === text) feedback.value = ''
  }, 6000)
}

async function onHand() {
  busy.value = true
  error.value = ''
  try {
    const result = await handLocationToReview(Number(props.row.id), actor())
    if (!result.ok) {
      showFeedback(false, result.message)
      return
    }
    showFeedback(true, result.message)
    emit('changed')
  } catch (e) {
    showFeedback(false, e instanceof Error ? e.message : '送交失败')
  } finally {
    busy.value = false
  }
}

function openReturn() {
  error.value = ''
  modal.value = 'return'
}

function openConfirm() {
  error.value = ''
  shift.value = String(props.row['采集班次'] || '甲班')
  modal.value = 'confirm'
}

async function submitReturn() {
  busy.value = true
  error.value = ''
  try {
    const result = await returnMeasurement(Number(props.row.id), {
      operator: actor(),
      reason: reason.value.trim() || '来源说不清，退回待查',
    })
    if (!result.ok) {
      error.value = result.message
      return
    }
    modal.value = ''
    showFeedback(true, result.message)
    emit('changed')
  } catch (e) {
    error.value = e instanceof Error ? e.message : '退回失败'
  } finally {
    busy.value = false
  }
}

async function submitConfirm() {
  busy.value = true
  error.value = ''
  try {
    const result = await confirmLocationReview(Number(props.row.id), {
      reviewer: reviewer.value || '位置复核员',
      period_confirmed: periodOkCheck.value,
      actual_shift: shift.value,
      authority_confirmed: authorityCheck.value,
    })
    if (!result.ok) {
      error.value = result.message
      return
    }
    modal.value = ''
    showFeedback(true, result.message)
    emit('changed')
  } catch (e) {
    error.value = e instanceof Error ? e.message : '确认失败'
  } finally {
    busy.value = false
  }
}
</script>

<style scoped>
.relay-actions { display: inline-flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.relay-tag {
  display: inline-block; padding: 1px 8px; border-radius: 10px; font-size: 11px; font-weight: 600;
  background: #f1f5f9; color: #475569; border: 1px solid var(--border);
}
.relay-tag.ok { background: #dcfce7; color: #166534; border-color: #bbf7d0; }
.relay-tag.warn { background: #fee2e2; color: #991b1b; border-color: #fecaca; }
.relay-detail-link { font-size: 12px; }
.relay-feedback { flex-basis: 100%; font-size: 12px; line-height: 1.6; }
.relay-feedback.ok { color: #166534; }
.relay-feedback.err { color: #b42318; }
.action-warn { color: #b42318 !important; }
.action-warn-btn { background: #b42318; border-color: #b42318; color: #fff; }
.relay-modal { width: min(520px, 100%); }
.modal-tip { font-size: 12px; color: var(--muted); line-height: 1.7; margin: 0 0 12px; }
.check-line { display: flex; align-items: center; gap: 8px; font-size: 13px; margin: 8px 0; color: #344e40; }
.check-line input { width: auto; }
</style>
