<template>
  <div class="path-page">
    <section class="card hero-card">
      <div class="hero-head">
        <div>
          <h2>学习路径推荐</h2>
          <p class="hint">先维护已掌握知识点，再填写学习目标；系统会按课程先修关系生成学习顺序和推荐理由。</p>
        </div>
        <div class="progress-box">
          <div class="progress-text"><strong>{{ masteredCount }}</strong> / {{ knowledgePoints.length }} 已掌握</div>
          <div class="progress-bar"><div class="progress-fill" :style="{ width: progressPercent + '%' }"></div></div>
        </div>
      </div>

      <div class="toolbar">
        <div class="field">
          <span class="field-label">课程</span>
          <select v-model="courseId" @change="onCourseChange">
            <option v-for="c in courses" :key="c.id" :value="c.id">{{ c.name }}</option>
          </select>
        </div>
        <div class="field grow">
          <span class="field-label">学习目标（可选）</span>
          <input v-model="goal" :placeholder="goalPlaceholder" @keyup.enter="generate" />
        </div>
        <button class="primary generate-btn" @click="generate" :disabled="generating || !courseId">
          {{ generating ? '生成中…' : '生成学习路径' }}
        </button>
      </div>
      <p class="msg">{{ error }}</p>
    </section>

    <section class="card profile-card">
      <div class="section-head">
        <div>
          <h3>学习画像</h3>
          <p class="hint">点击知识点卡片循环切换「未学习 → 学习中 → 已掌握」，生成路径时会跳过已掌握内容，学习中内容会提示复习。</p>
        </div>
        <span class="tag gray">共 {{ knowledgePoints.length }} 个知识点</span>
      </div>
      <div v-if="!knowledgePoints.length" class="empty-mini">该课程暂无知识点</div>
      <div v-else class="kp-grid">
        <div v-for="(k, idx) in knowledgePoints" :key="k.id" class="kp-card"
             :class="{ mastered: (masteryMap[k.id] || 0) >= 80, review: (masteryMap[k.id] || 0) >= 30 && (masteryMap[k.id] || 0) < 80 }"
             @click="cycleMastery(k)">
          <div class="kp-status">{{ (masteryMap[k.id] || 0) >= 80 ? '✓' : ((masteryMap[k.id] || 0) >= 30 ? '…' : idx + 1) }}</div>
          <div class="kp-info">
            <div class="kp-name">{{ k.name }}</div>
            <div class="kp-meta">难度 {{ k.difficulty }} · {{ masteryText(masteryMap[k.id] || 0) }}</div>
          </div>
        </div>
      </div>
    </section>

    <section class="card result-card">
      <div class="section-head">
        <div>
          <h3>推荐学习路径</h3>
          <p class="hint" v-if="path">学习目标：{{ path.goal || '未填写，按课程先修顺序推荐' }}</p>
        </div>
        <div class="head-tags" v-if="path">
          <span v-if="path.goalMatched" class="tag green">目标导向</span>
          <span v-if="path.coldStart" class="tag gray">冷启动</span>
          <span class="tag" :class="statusClass(path.status)">状态：{{ statusText[path.status] || path.status }}</span>
        </div>
      </div>

      <div v-if="path && path.items && path.items.length" class="path-summary">
        <div class="summary-item"><strong>{{ path.summary ? path.summary.totalSteps : path.items.length }}</strong><span>学习步骤</span></div>
        <div class="summary-item"><strong>{{ path.summary ? path.summary.estimatedMinutes : 0 }} 分钟</strong><span>预计总时长</span></div>
        <div class="summary-item"><strong>{{ path.summary ? path.summary.skippedMastered : 0 }}</strong><span>已跳过已掌握</span></div>
        <div class="summary-item"><strong>{{ path.goalMatched ? '按目标裁剪' : '全课程路径' }}</strong><span>推荐策略</span></div>
      </div>

      <div v-if="!path" class="empty-path">
        <div class="empty-badge">路径</div>
        <strong>还没有生成学习路径</strong>
        <span>确认上方学习画像后，点击“生成学习路径”，系统会给出按先修关系排序的学习步骤和理由。</span>
      </div>

      <template v-else>
        <div v-if="!path.items || !path.items.length" class="empty-path">
          <div class="empty-badge">完成</div>
          <strong>当前课程知识点都已标记为已掌握</strong>
          <span>取消部分知识点的已掌握状态后，可以重新生成学习路径。</span>
        </div>

        <div v-else class="timeline">
          <div v-for="(item, idx) in path.items" :key="item.knowledgePointId" class="step">
            <div class="step-rail">
              <div class="step-dot">{{ item.order }}</div>
              <div v-if="idx < path.items.length - 1" class="step-connector"></div>
            </div>
            <div class="step-card">
              <div class="step-main">
                <div class="step-title-row">
                  <span class="step-title">{{ item.knowledgePointName }}</span>
                  <span class="tag gray">难度 {{ item.difficulty || 1 }}</span>
                  <span class="tag gray">约 {{ item.estimatedMinutes || 30 }} 分钟</span>
                  <span v-if="item.masteryStatus === 'review'" class="tag">复习巩固</span>
                </div>
                <div class="step-reason">{{ item.reason }}</div>
                <div v-if="item.resources && item.resources.length" class="step-res">资料：{{ item.resources.join('、') }}</div>
              </div>
              <button class="ghost small" @click="cycleMasteryById(item.knowledgePointId)">
                {{ masteryText(masteryMap[item.knowledgePointId] || 0) }}
              </button>
            </div>
          </div>
        </div>

        <div class="path-actions" v-if="path.items && path.items.length">
          <button v-if="path.status === 'generated' || path.status === 'favorited'" class="ghost" @click="act('favorite')">
            {{ path.status === 'favorited' ? '已收藏' : '收藏路径' }}
          </button>
          <button v-if="path.status === 'generated' || path.status === 'favorited'" class="primary" @click="act('adopt')">采纳路径</button>
          <button v-if="path.status === 'generated' || path.status === 'favorited'" class="danger" @click="act('abandon')">放弃</button>
          <span class="hint">采纳后作为当前学习计划；收藏、采纳、放弃对应路径状态流转。</span>
        </div>
      </template>
    </section>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import http from '../api/http'

const courses = ref([])
const courseId = ref('')
const goal = ref('')
const knowledgePoints = ref([])
const masteryMap = ref({})
const path = ref(null)
const error = ref('')
const generating = ref(false)
const statusText = { draft: '草稿', generating: '生成中', generated: '已生成', favorited: '已收藏', adopted: '已采纳', abandoned: '已废弃' }

const masteredCount = computed(() => knowledgePoints.value.filter(k => (masteryMap.value[k.id] || 0) >= 80).length)
const progressPercent = computed(() => knowledgePoints.value.length ? Math.round(masteredCount.value / knowledgePoints.value.length * 100) : 0)
const goalPlaceholder = computed(() => {
  const first = knowledgePoints.value[0]
  return first ? `例如：掌握${first.name}，准备考试` : '例如：系统掌握课程重点'
})

function statusClass(status) {
  return { generated: '', favorited: 'gray', adopted: 'green', abandoned: 'red' }[status] || 'gray'
}

async function loadProfile() {
  if (!courseId.value) return
  try {
    const [kps, records] = await Promise.all([
      http.get(`/courses/${courseId.value}/knowledge-points`),
      http.get('/recommend/records', { params: { courseId: courseId.value } }),
    ])
    knowledgePoints.value = kps || []
    const map = {}
    for (const r of records || []) map[r.knowledgePointId] = r.mastery
    masteryMap.value = map
  } catch (e) { error.value = e.message }
}

async function onCourseChange() {
  path.value = null
  goal.value = ''
  error.value = ''
  await loadProfile()
  try {
    const latest = await http.get('/recommend/path/latest', { params: { courseId: courseId.value } })
    path.value = latest || null
  } catch (e) { /* 无历史路径时忽略 */ }
}

function masteryText(value) {
  if (value >= 80) return '已掌握'
  if (value >= 30) return '学习中'
  return '未学习'
}

async function cycleMastery(k) {
  const current = masteryMap.value[k.id] || 0
  const mastery = current >= 80 ? 0 : (current >= 30 ? 90 : 50)
  try {
    await http.post('/recommend/records', { knowledgePointId: k.id, mastery })
    masteryMap.value = { ...masteryMap.value, [k.id]: mastery }
  } catch (e) { error.value = e.message }
}

async function cycleMasteryById(id) {
  const k = knowledgePoints.value.find(x => x.id === id)
  if (k) await cycleMastery(k)
}

async function generate() {
  error.value = ''
  generating.value = true
  try {
    path.value = await http.post('/recommend/path', { courseId: courseId.value, goal: goal.value })
  } catch (e) {
    error.value = e.message
  } finally {
    generating.value = false
  }
}

async function act(action) {
  error.value = ''
  try {
    path.value = await http.post(`/recommend/path/${path.value.pathId}/${action}`)
    const latest = await http.get('/recommend/path/latest', { params: { courseId: courseId.value } })
    if (latest) path.value = latest
  } catch (e) { error.value = e.message }
}

onMounted(async () => {
  try {
    courses.value = await http.get('/courses')
    if (courses.value.length) courseId.value = courses.value[0].id
    await onCourseChange()
  } catch (e) { error.value = e.message }
})
</script>

<style scoped>
.path-page { display: flex; flex-direction: column; gap: 16px; }
.hero-card { padding: 20px 24px 16px; }
.hero-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 20px; flex-wrap: wrap; }
.hero-head h2 { margin: 0 0 6px; }
.progress-box { width: 220px; background: #f7fafc; border: 1px solid #e5edf5; border-radius: 10px; padding: 10px 12px; }
.progress-text { font-size: 13px; color: #475569; margin-bottom: 7px; }
.progress-text strong { font-size: 18px; color: #1f4e79; }
.progress-bar { height: 7px; background: #e2eaf2; border-radius: 99px; overflow: hidden; }
.progress-fill { height: 100%; background: linear-gradient(90deg, #2f6ea3, #49a078); border-radius: 99px; transition: width .25s; }
.toolbar { display: flex; gap: 12px; align-items: flex-end; flex-wrap: wrap; margin-top: 16px; padding-top: 14px; border-top: 1px solid #eef2f6; }
.field { display: flex; flex-direction: column; gap: 5px; }
.field.grow { flex: 1; min-width: 240px; }
.field-label { font-size: 12px; color: #64748b; }
.field select, .field input { height: 40px; }
.generate-btn { height: 40px; padding: 0 24px; }
.profile-card, .result-card { padding: 18px 24px 22px; }
.section-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 14px; }
.section-head h3 { margin: 0 0 5px; font-size: 17px; }
.head-tags { display: flex; gap: 6px; flex-wrap: wrap; }
.kp-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 10px; }
.kp-card { display: flex; align-items: center; gap: 10px; border: 1px solid #e2ecf5; background: #fbfdff; border-radius: 10px; padding: 11px 12px; cursor: pointer; transition: all .15s; }
.kp-card:hover { border-color: #9fc0dc; background: #f5faff; }
.kp-card.mastered { border-color: #b7e1c4; background: #f2fbf5; }
.kp-status { width: 26px; height: 26px; min-width: 26px; border-radius: 50%; background: #e8f1fb; color: #1f4e79; font-size: 12px; font-weight: bold; display: flex; align-items: center; justify-content: center; }
.kp-card.mastered .kp-status { background: #1e8449; color: #fff; }
.kp-name { font-size: 14px; font-weight: 600; color: #1f2937; }
.kp-meta { font-size: 12px; color: #8a98a8; margin-top: 3px; }
.kp-card.mastered .kp-meta { color: #3b8b5b; }
.kp-card.review { border-color: #f0d7a0; background: #fffaf0; }
.kp-card.review .kp-status { background: #d9a441; color: #fff; }
.kp-card.review .kp-meta { color: #a06b00; }
.path-summary { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 16px; }
.summary-item { background: #f7fafc; border: 1px solid #e5edf5; border-radius: 10px; padding: 10px 12px; display: flex; flex-direction: column; gap: 4px; }
.summary-item strong { font-size: 15px; color: #1f4e79; }
.summary-item span { font-size: 11px; color: #7b8a9b; }
.step-title-row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.step-res { font-size: 12px; color: #8a98a8; margin-top: 4px; }
.empty-mini { color: #8a98a8; font-size: 13px; padding: 8px 0; }
.empty-path { text-align: center; padding: 34px 12px 26px; color: #64748b; display: flex; flex-direction: column; align-items: center; gap: 8px; }
.empty-path strong { color: #334155; font-size: 15px; }
.empty-path span { font-size: 13px; max-width: 460px; line-height: 1.6; }
.empty-badge { width: 52px; height: 52px; line-height: 52px; border-radius: 16px; background: #edf4fa; color: #1f4e79; font-weight: bold; font-size: 13px; margin-bottom: 4px; }
.timeline { display: flex; flex-direction: column; }
.step { display: flex; gap: 12px; }
.step-rail { display: flex; flex-direction: column; align-items: center; width: 28px; flex-shrink: 0; }
.step-dot { width: 28px; height: 28px; line-height: 28px; text-align: center; border-radius: 50%; background: #1f4e79; color: #fff; font-size: 12px; font-weight: bold; }
.step-connector { flex: 1; width: 2px; background: #d9e6f2; margin: 4px 0; min-height: 16px; }
.step-card { flex: 1; display: flex; justify-content: space-between; align-items: center; gap: 12px; border: 1px solid #e2ecf5; background: #fbfdff; border-radius: 10px; padding: 11px 14px; margin-bottom: 10px; }
.step-title { font-size: 14px; font-weight: 600; color: #1f2937; }
.step-reason { font-size: 12px; color: #64748b; margin-top: 4px; }
.path-actions { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; padding-top: 8px; border-top: 1px solid #eef2f6; margin-top: 4px; }
@media (max-width: 700px) {
  .progress-box { width: 100%; }
  .step-card { align-items: flex-start; flex-direction: column; }
  .section-head { flex-direction: column; }
}
</style>
