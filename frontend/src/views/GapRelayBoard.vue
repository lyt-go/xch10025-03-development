<template>
  <section class="page gap-board" data-testid="gap-relay-board">
    <header class="page-head">
      <div>
        <h2>断报接力台</h2>
        <p class="page-desc">
          两班接续处理追踪设备断报：接班员核对位置记录里的待补时段、领取现场复核单；
          迟到定位经复核确认出处后生成回执，实地实测与补传合并结清同一个缺口。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="board-create" type="button" @click="openCreate">
          登记断报接力单
        </button>
        <button class="btn" type="button" @click="reload">刷新看板</button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text" role="alert">{{ errorMessage }}</p>
    <p v-else-if="loading" class="loading-text">正在读取接力台…</p>

    <template v-else>
      <div class="stat-row">
        <article class="stat-card"><span class="stat-label">断报单</span><strong class="stat-value">{{ stats.gap_total ?? 0 }}</strong></article>
        <article class="stat-card"><span class="stat-label">待领取复核单</span><strong class="stat-value">{{ stats.await_claim ?? 0 }}</strong></article>
        <article class="stat-card"><span class="stat-label">接力进行中</span><strong class="stat-value">{{ stats.in_relay ?? 0 }}</strong></article>
        <article class="stat-card"><span class="stat-label">已结清缺口</span><strong class="stat-value">{{ stats.settled ?? 0 }}</strong></article>
        <article class="stat-card"><span class="stat-label">已结束接班任务</span><strong class="stat-value">{{ stats.task_ended ?? 0 }}</strong></article>
        <article class="stat-card"><span class="stat-label">处理回执 / 退回 / 实测</span>
          <strong class="stat-value">{{ stats.receipts ?? 0 }} / {{ stats.returns ?? 0 }} / {{ stats.field_reviews ?? 0 }}</strong>
        </article>
      </div>

      <div class="table-scroll">
        <table class="data-table relay-table">
          <thead>
            <tr>
              <th>断报单号</th>
              <th>设备 / 对象</th>
              <th>段别</th>
              <th>待补时段</th>
              <th>班次交接</th>
              <th>接班任务</th>
              <th>现场复核单</th>
              <th>处理依据</th>
              <th>状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in items" :key="item.id" :data-testid="`gap-card-${item.id}`"
                :class="{ 'row-settled': !!item.settlement, 'row-ended': item.task.status === '已结束' }">
              <td>
                <strong>{{ item.code }}</strong>
                <div class="cell-sub">{{ item.title }}</div>
              </td>
              <td>
                <RouterLink :to="`/tracking_device`" class="plain-link">{{ item.device_code }}</RouterLink>
                <div class="cell-sub">{{ item.animal || '—' }}</div>
              </td>
              <td><span class="segment-tag">{{ item.segment }}</span></td>
              <td>
                <span class="interval-text">{{ item.gap_interval_text }}</span>
                <div class="cell-sub">{{ item.missing_point }}</div>
              </td>
              <td>
                <div>{{ item.from_shift }} {{ item.from_operator }} → {{ item.to_shift }} {{ item.to_operator }}</div>
                <div class="cell-sub">{{ item.handed_at }}</div>
              </td>
              <td>
                <span class="badge" :class="taskBadge(item.task.status)">{{ item.task.status }}</span>
                <div class="cell-sub">{{ item.task.onsite_state }}</div>
              </td>
              <td>
                <span class="badge" :class="orderBadge(item.field_order.status)">{{ item.field_order.code }} · {{ item.field_order.status }}</span>
                <div class="cell-sub">
                  <span v-if="item.field_order.independent_submit_allowed" class="ok-text">可发起独立实地复核</span>
                  <span v-else class="muted-text">实地复核已提交</span>
                </div>
              </td>
              <td class="evidence-cell">
                <span class="evi-chip" :class="{ on: item.receipts.length }">回执 {{ item.receipts.length }}</span>
                <span class="evi-chip" :class="{ on: item.field_reviews.length }">实测 {{ item.field_reviews.length }}</span>
                <span class="evi-chip warn" :class="{ on: item.returns.length }">退回 {{ item.returns.length }}</span>
              </td>
              <td>
                <span class="badge" :class="reportBadge(item.status)">{{ item.status }}</span>
                <div v-if="item.settlement" class="cell-sub ok-text">
                  已结清 {{ item.settlement.closed_gap_count }} 个缺口
                </div>
              </td>
              <td class="row-actions">
                <RouterLink class="btn small primary-link" :data-testid="`gap-open-${item.id}`"
                           :to="`/gap-relay/${item.id}`">进入断报详情</RouterLink>
              </td>
            </tr>
            <tr v-if="!items.length">
              <td colspan="10" class="empty-state">暂无断报接力单，可点右上角「登记断报接力单」发起两班接续</td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>

    <!-- 登记断报单 -->
    <div v-if="showCreate" class="modal-backdrop" data-testid="board-create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记断报接力单</h3>
        <p class="modal-tip">上一班登记设备断报区间并移交接班班；接班员随后在详情页核对位置记录待补时段、领取现场复核单。</p>
        <label class="create-field">
          <span>断报设备 *</span>
          <select v-model="form.device_code" data-testid="create-gap-device">
            <option value="">请选择追踪设备</option>
            <option v-for="dev in devices" :key="String(dev.id)" :value="String(dev['设备编号'])">
              {{ dev['设备编号'] }}（{{ dev['佩戴对象'] }}）
            </option>
          </select>
        </label>
        <div class="form-grid">
          <label class="create-field">
            <span>区间开始 *</span>
            <input v-model="form.gap_start" type="datetime-local" data-testid="create-gap-start" />
          </label>
          <label class="create-field">
            <span>区间结束 *</span>
            <input v-model="form.gap_end" type="datetime-local" data-testid="create-gap-end" />
          </label>
          <label class="create-field">
            <span>段别</span>
            <select v-model="form.segment" data-testid="create-gap-segment">
              <option>前段</option><option>中段</option><option>后段</option>
            </select>
          </label>
          <label class="create-field">
            <span>断报标题</span>
            <input v-model="form.title" placeholder="留空自动生成" />
          </label>
          <label class="create-field">
            <span>上一班 / 发起人</span>
            <input v-model="form.from_operator" placeholder="如：张凤龙" />
          </label>
          <label class="create-field">
            <span>接班班 / 接班员</span>
            <input v-model="form.to_operator" placeholder="如：索南" />
          </label>
        </div>
        <label class="create-field">
          <span>断报原因</span>
          <textarea v-model="form.reason" rows="2" placeholder="信号中断、缺测情况等"></textarea>
        </label>
        <p v-if="createError" class="error-text" data-testid="create-gap-error">{{ createError }}</p>
        <div class="page-actions modal-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="create-gap-submit" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '登记并发起交接' }}
          </button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { fetchBoard, createGap, type BoardResult, type GapReport } from '@/api/gap-relay'
import { listEntries } from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const items = ref<GapReport[]>([])
const stats = ref<Record<string, number>>({})
const loading = ref(true)
const errorMessage = ref('')

const showCreate = ref(false)
const creating = ref(false)
const createError = ref('')
const devices = ref<EntryRow[]>([])
const form = ref<Record<string, string>>({
  device_code: '', gap_start: '', gap_end: '', segment: '中段',
  title: '', reason: '', from_operator: '', to_operator: '',
  from_shift: '甲班', to_shift: '乙班',
})

function taskBadge(status: string): string {
  if (status === '已结束') return 'badge-gray'
  if (status === '进行中') return 'badge-blue'
  return 'badge-amber'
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

async function reload() {
  loading.value = true
  errorMessage.value = ''
  try {
    const data: BoardResult = await fetchBoard()
    items.value = data.items
    stats.value = data.stats
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '接力台数据读取失败'
  } finally {
    loading.value = false
  }
}

async function openCreate() {
  createError.value = ''
  showCreate.value = true
  if (!devices.value.length) {
    try {
      const page = await listEntries('tracking_device')
      devices.value = page.items
    } catch {
      devices.value = []
    }
  }
}

async function submitCreate() {
  createError.value = ''
  if (!form.value.device_code || !form.value.gap_start || !form.value.gap_end) {
    createError.value = '请选择设备并填写断报区间起止时间'
    return
  }
  creating.value = true
  try {
    const result = await createGap({ ...form.value })
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    createError.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

onMounted(reload)
</script>

<style scoped>
.loading-text { padding: 40px; text-align: center; color: var(--muted); }
.cell-sub { font-size: 12px; color: var(--muted); margin-top: 2px; line-height: 1.5; }
.plain-link { color: #175849; text-decoration: none; font-weight: 600; }
.plain-link:hover { text-decoration: underline; }
.segment-tag {
  display: inline-block; padding: 2px 10px; border-radius: 12px;
  background: #e6ede7; color: #163e32; font-size: 12px; font-weight: 600;
}
.interval-text { font-family: 'IBM Plex Mono', monospace; font-size: 12px; white-space: nowrap; }
.badge { display: inline-block; padding: 2px 9px; border-radius: 10px; font-size: 12px; font-weight: 600; white-space: nowrap; }
.badge-green { background: #dcfce7; color: #166534; }
.badge-blue { background: #dbeafe; color: #1e40af; }
.badge-amber { background: #fef3c7; color: #92400e; }
.badge-gray { background: #e5e7eb; color: #374151; }
.ok-text { color: #166534; font-weight: 600; }
.muted-text { color: var(--muted); }
.evidence-cell { display: flex; flex-direction: column; gap: 4px; align-items: flex-start; }
.evi-chip {
  font-size: 11px; padding: 1px 8px; border-radius: 10px;
  background: #f1f5f9; color: #94a3b8; border: 1px solid var(--border);
}
.evi-chip.on { background: #dcfce7; color: #166534; border-color: #bbf7d0; }
.evi-chip.warn.on { background: #fee2e2; color: #991b1b; border-color: #fecaca; }
.btn.small { min-height: 32px; padding: 4px 10px; font-size: 12px; }
.primary-link { display: inline-flex; align-items: center; text-decoration: none; background: var(--brand); color: #fff; border-color: var(--brand); }
.primary-link:hover { filter: brightness(1.08); }
.row-settled { background: #f4faf5; }
.form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 0 12px; }
.modal-tip { font-size: 12px; color: var(--muted); line-height: 1.7; margin: 0 0 12px; }
.modal-actions { justify-content: flex-end; margin-top: 8px; }
.create-field textarea, .create-field select {
  width: 100%; font: inherit; border: 1px solid #9eafa4; border-radius: 6px; padding: 8px;
}
@media (max-width: 900px) { .form-grid { grid-template-columns: 1fr; } }
</style>
