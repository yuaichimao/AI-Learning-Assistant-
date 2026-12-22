<template>
  <div class="path-page">
    <section class="card hero-card">
      <div class="hero-head">
        <div>
          <h2>{{ isPathPage ? '推荐学习路径' : '学习画像' }}</h2>
          <p v-if="isPathPage" class="hint">查看路径推荐 Agent 生成的学习路线图、分阶段计划和学习建议；如需重新生成，请先到“学习画像”页面选择学习章节。</p>
          <p v-else class="hint">先选择课程，再在下方学习画像中选择学习章节，路径推荐 Agent 会按所选章节、知识点掌握状态和先修关系生成学习路径。</p>
        </div>
        <div v-if="!isPathPage" class="progress-box">
          <div class="progress-text">已熟练 <strong>{{ summary.mastered }}</strong> / {{ summary.total }} 个知识点</div>
          <div class="progress-bar"><div class="progress-fill" :style="{ width: progressPercent + '%' }"></div></div>
          <div class="state-counts">
            <span class="mini-state todo">未掌握 {{ summary.todo }}</span>
            <span class="mini-state review">不熟练 {{ summary.review }}</span>
            <span class="mini-state mastered">熟练 {{ summary.mastered }}</span>
          </div>
        </div>
      </div>

      <div class="toolbar">
        <div class="field">
          <span class="field-label">课程</span>
          <select v-model="courseId" @change="onCourseChange">
            <option v-for="c in courses" :key="c.id" :value="c.id">{{ c.name }}</option>
          </select>
        </div>
        <span class="hint toolbar-tip">{{ isPathPage ? '切换课程查看该课程最近生成的学习路径；未生成时会提示回到学习画像生成。' : '选择课程后，在“学习画像”中勾选需要学习的章节；生成按钮位于学习画像最下方。' }}</span>
      </div>
      <p class="msg">{{ error }}</p>
    </section>

    <section v-if="!isPathPage" class="card profile-card">
      <div class="section-head">
        <div>
          <h3>学习画像</h3>
          <p class="hint">按章节查看知识点掌握状态；状态由本章测试评阅后自动更新，未测试默认未掌握。可在章节右侧点击“开始本章测试”。</p>
        </div>
        <div class="head-tools">
          <button class="ghost small" @click="selectAllChapters">全选章节</button>
          <button class="ghost small" @click="clearChapters">清空</button>
          <span class="tag gray">{{ profile.chapters.length }} 章 · {{ knowledgePoints.length }} 个知识点</span>
        </div>
      </div>
      <div v-if="!profile.chapters.length" class="empty-mini">该课程暂无章节和知识点</div>
      <div v-else class="chapter-list">
        <section v-for="ch in profile.chapters" :key="ch.chapterId" class="chapter-block"
                 :class="{ selected: selectedChapterIds.includes(ch.chapterId), intro: ch.intro }">
          <div class="chapter-head">
            <label class="chapter-check">
              <input type="checkbox" :checked="selectedChapterIds.includes(ch.chapterId)"
                     :disabled="ch.intro" @change="toggleChapter(ch.chapterId)" />
              <strong>{{ ch.chapterTitle }}</strong>
              <span v-if="ch.intro" class="tag gray">说明章节不参与路径</span>
            </label>
            <div class="chapter-head-right">
              <span class="hint">{{ ch.knowledgePoints.length }} 个知识点</span>
              <button v-if="!ch.intro && ch.knowledgePoints.length" class="ghost small"
                      :disabled="testingChapterId === ch.chapterId" @click="startChapterTest(ch)">
                {{ testingChapterId === ch.chapterId ? '出题中…' : '开始本章测试' }}
              </button>
            </div>
          </div>
          <div v-if="!ch.knowledgePoints.length" class="empty-mini">本章暂无知识点</div>
          <div v-else class="kp-grid">
            <div v-for="(k, idx) in ch.knowledgePoints" :key="k.id" class="kp-card"
                 :class="stateClass(k)">
              <div class="kp-status">{{ stateIcon(k, idx) }}</div>
              <div class="kp-info">
                <div class="kp-name">{{ k.name }}</div>
                <div class="kp-meta">难度 {{ k.difficulty }} · {{ masteryText(masteryValue(k)) }}</div>
              </div>
            </div>
          </div>
        </section>
      </div>

      <div class="generate-bar">
        <div>
          <strong>已选择 {{ selectedChapterIds.length }} 个学习章节</strong>
          <div class="hint">路径推荐 Agent 会跳过熟练知识点、安排不熟练知识点复习，并补齐必要先修知识点。</div>
        </div>
        <button class="primary generate-btn" :disabled="generating || !selectedChapterIds.length" @click="generate">
          {{ generating ? 'Agent 生成中…' : '让路径推荐 Agent 生成学习路径' }}
        </button>
      </div>
    </section>

    <section v-if="isPathPage" class="card result-card">
      <div class="section-head">
        <div>
          <h3>推荐学习路径</h3>
          <p class="hint" v-if="path">学习章节：{{ pathChapterText }}</p>
        </div>
        <div class="head-tags" v-if="path">
          <span class="tag green">路径推荐 Agent</span>
          <span v-if="path.agentMode === 'rule'" class="tag gray">规则模式</span>
          <span v-if="path.coldStart" class="tag gray">初始推荐</span>
        </div>
      </div>

      <div v-if="path && path.advice" class="agent-advice">
        <div class="agent-advice-title">路径推荐 Agent 建议</div>
        <p>{{ path.advice }}</p>
        <span v-if="path.agentMode === 'rule'" class="hint">当前未连接真实大模型，使用规则规划；在管理端配置 DeepSeek 后会由大模型生成排序和理由。</span>
        <span class="hint">需要详细学习某一章时，可点击阶段标题旁的“生成本章教学HTML”；也可以点击“开始本章测试”做题并让学习与路径推荐 Agent 评阅。</span>
      </div>

      <div v-if="path && path.items && path.items.length" class="path-summary">
        <div class="summary-item"><strong>{{ path.summary ? path.summary.totalSteps : path.items.length }}</strong><span>学习步骤</span></div>
        <div class="summary-item"><strong>{{ path.summary ? path.summary.estimatedMinutes : 0 }} 分钟</strong><span>预计总时长</span></div>
        <div class="summary-item"><strong>{{ path.summary ? path.summary.reviewSteps : 0 }} / {{ path.summary ? path.summary.newSteps : 0 }}</strong><span>不熟练 / 未掌握</span></div>
        <div class="summary-item"><strong>{{ path.summary ? path.summary.estimatedDays : 0 }} 天</strong><span>建议学习周期（每天约 60 分钟）</span></div>
      </div>

      <div v-if="!path" class="empty-path">
        <div class="empty-badge">Agent</div>
        <strong>还没有生成学习路径</strong>
        <span>请先到“学习画像”页面选择学习章节，再点击“让路径推荐 Agent 生成学习路径”，生成后会自动跳转到本页。</span>
        <button class="primary small" @click="router.push('/recommend')">去学习画像生成</button>
      </div>

      <template v-else>
        <div v-if="!path.items || !path.items.length" class="empty-path">
          <div class="empty-badge">完成</div>
          <strong>所选章节知识点都已达到熟练状态</strong>
          <span>调整部分知识点状态或选择其他章节后，可以重新生成学习路径。</span>
        </div>

        <div v-else>
          <div class="plan-title">章节学习路线图</div>
          <div class="roadmap-wrap">
            <template v-for="(stage, si) in (path.stages || [])" :key="stage.stageNo">
              <div class="roadmap-card" :class="{ pre: stage.type === '先修补齐' }" @click="scrollToStage(stage.stageNo)">
                <div class="roadmap-top">
                  <span class="roadmap-no">{{ stage.stageNo }}</span>
                  <span class="tag" :class="stage.type === '章节学习' ? 'green' : 'gray'">{{ stage.type }}</span>
                </div>
                <div class="roadmap-title">{{ stage.chapterTitle }}</div>
                <div class="roadmap-meta">{{ stage.totalSteps }} 个知识点 · {{ stage.totalMinutes }} 分钟 · 约 {{ stage.estimatedDays }} 天</div>
                <div class="roadmap-progress"><div :style="{ width: stageProgress(stage) + '%' }"></div></div>
                <div class="roadmap-progress-text">已熟练 {{ stageMastered(stage) }} / {{ stage.totalSteps }}</div>
              </div>
              <div v-if="si < (path.stages || []).length - 1" class="roadmap-arrow">→</div>
            </template>
          </div>

          <div class="plan-title" style="margin-top:18px">分阶段学习计划</div>
          <div v-for="stage in (path.stages || [])" :key="stage.stageNo" :id="'stage-' + stage.stageNo" class="stage-panel">
            <div class="stage-head">
              <div class="stage-title-row">
                <span class="stage-index">阶段 {{ stage.stageNo }}</span>
                <strong>{{ stage.chapterTitle }}</strong>
                <span class="tag" :class="stage.type === '章节学习' ? 'green' : 'gray'">{{ stage.type }}</span>
              </div>
              <div class="stage-head-right">
                <span class="hint">{{ stage.totalSteps }} 个知识点 · 约 {{ stage.totalMinutes }} 分钟 · 建议 {{ stage.estimatedDays }} 天（每天约 60 分钟）</span>
                <div class="stage-res-actions">
                  <button class="ghost small" :disabled="teachingLoadingId === stage.chapterId" @click="generateTeaching(stage)">
                    {{ teachingLoadingId === stage.chapterId ? '生成中…' : '生成本章教学HTML' }}
                  </button>
                  <button class="ghost small" :disabled="testingChapterId === stage.chapterId" @click="startChapterTest(stage)">
                    {{ testingChapterId === stage.chapterId ? '出题中…' : '开始本章测试' }}
                  </button>
                  <button v-for="res in (stage.resources || [])" :key="res.id" class="ghost small" @click="downloadChapterResource(res)">
                    下载章节课件{{ stage.resources.length > 1 ? '：' + res.title : '' }}
                  </button>
                </div>
              </div>
            </div>
            <div class="stage-kp-grid">
              <div v-for="item in stageItems(stage.stageNo)" :key="item.knowledgePointId" class="plan-card" :class="planStateClass(item)">
                <div class="plan-card-head">
                  <span class="plan-order">{{ item.order }}</span>
                  <strong>{{ item.knowledgePointName }}</strong>
                  <span v-if="item.priority" class="tag" :class="item.priority === '章节学习' ? 'green' : ''">{{ item.priority }}</span>
                  <span v-if="item.masteryStatus === 'review'" class="tag">不熟练复习</span>
                </div>
                <div class="plan-tags">
                  <span class="tag gray">难度 {{ item.difficulty || 1 }}</span>
                  <span class="tag gray">约 {{ item.estimatedMinutes || 30 }} 分钟</span>
                </div>
                <div class="step-reason">{{ item.reason }}</div>
                <div v-if="item.resources && item.resources.length" class="step-res">资料：{{ item.resources.join('、') }}</div>
                <div class="plan-foot">
                  <span class="status-pill">状态：{{ masteryText(masteryMap[item.knowledgePointId] ?? item.mastery ?? 0) }}</span>
                </div>
              </div>
            </div>
          </div>
        </div>

      </template>
    </section>

    <div v-if="teachingHtml" class="teaching-mask" @click.self="closeTeaching">
      <div class="teaching-dialog card">
        <div class="teaching-head">
          <div>
            <strong>{{ teachingTitle }}</strong>
            <span class="hint">教学 HTML 预览{{ teachingMeta ? ' · ' + teachingMeta : '' }}</span>
          </div>
          <div class="teaching-actions">
            <button class="ghost small" @click="openTeachingWindow">新窗口打开</button>
            <button class="primary small" @click="downloadTeaching">下载 HTML</button>
            <button class="ghost small" @click="closeTeaching">关闭</button>
          </div>
        </div>
        <iframe class="teaching-frame" :srcdoc="teachingHtml" sandbox="" title="教学 HTML 预览"></iframe>
      </div>
    </div>

    <div v-if="activeTest" class="teaching-mask" @click.self="closeTest">
      <div class="teaching-dialog card test-dialog">
        <div class="teaching-head">
          <div>
            <strong>{{ activeTest.title }}</strong>
            <span class="hint">共 {{ activeTest.questions.length }} 题 · 提交后由学习与路径推荐 Agent 评阅</span>
          </div>
          <div class="teaching-actions">
            <button class="ghost small" :disabled="testSubmitting" @click="closeTest">关闭</button>
          </div>
        </div>
        <div class="test-body">
          <p v-if="testError" class="msg">{{ testError }}</p>
          <div v-for="(q, idx) in activeTest.questions" :key="q.id" class="test-q">
            <div class="test-q-head">
              <span class="test-q-no">{{ idx + 1 }}</span>
              <span class="tag">{{ q.typeText }}</span>
              <span class="hint">{{ q.maxScore }} 分</span>
            </div>
            <div class="test-q-text">{{ q.question }}</div>
            <div v-if="q.type === 'choice'" class="test-options">
              <label v-for="opt in (q.options || [])" :key="opt.value" class="test-option">
                <input type="radio" :name="'test-' + q.id" :value="opt.value" v-model="testAnswers[q.id]" />
                <span>{{ opt.value }}. {{ opt.text }}</span>
              </label>
            </div>
            <div v-else-if="q.type === 'fill'" class="test-input-row">
              <input v-model="testAnswers[q.id]" placeholder="请输入答案" />
            </div>
            <textarea v-else v-model="testAnswers[q.id]" rows="4" placeholder="请输入你的解答"></textarea>
          </div>
        </div>
        <div class="test-foot">
          <span class="hint">提交后不能修改，评阅完成后可下载批改 HTML 查看批改与订正。</span>
          <button class="primary" :disabled="testSubmitting" @click="submitChapterTest">
            {{ testSubmitting ? '学习与路径推荐 Agent 正在评阅…' : '提交测试' }}
          </button>
        </div>
      </div>
    </div>

    <div v-if="testReportHtml" class="teaching-mask" @click.self="closeReport">
      <div class="teaching-dialog card">
        <div class="teaching-head">
          <div>
            <strong>{{ testReportTitle }}</strong>
            <span class="hint">测试批改报告 · 得分 {{ testReportScore }}</span>
          </div>
          <div class="teaching-actions">
            <button class="ghost small" @click="openReportWindow">新窗口打开</button>
            <button class="primary small" @click="downloadReport">下载批改 HTML</button>
            <button class="ghost small" @click="closeReport">关闭</button>
          </div>
        </div>
        <iframe class="teaching-frame" :srcdoc="testReportHtml" sandbox="" title="测试批改报告预览"></iframe>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import http from '../api/http'

const route = useRoute()
const router = useRouter()
const isPathPage = computed(() => route.path.endsWith('/path'))

const courses = ref([])
const courseId = ref('')
const profile = ref({ chapters: [], summary: { total: 0, todo: 0, review: 0, mastered: 0 } })
const masteryMap = ref({})
const selectedChapterIds = ref([])
const path = ref(null)
const error = ref('')
const generating = ref(false)
const teachingHtml = ref('')
const teachingTitle = ref('')
const teachingFilename = ref('教学页面.html')
const teachingLoadingId = ref('')
const teachingMeta = ref('')
const testingChapterId = ref('')
const activeTest = ref(null)
const testAnswers = ref({})
const testSubmitting = ref(false)
const testError = ref('')
const testReportHtml = ref('')
const testReportTitle = ref('')
const testReportFilename = ref('批改报告.html')
const testReportScore = ref(0)

const knowledgePoints = computed(() =>
  (profile.value.chapters || []).flatMap(ch => ch.knowledgePoints || [])
)

const summary = computed(() => {
  const result = { total: 0, todo: 0, review: 0, mastered: 0 }
  for (const k of knowledgePoints.value) {
    const m = masteryMap.value[k.id] ?? k.mastery ?? 0
    result.total += 1
    if (m >= 80) result.mastered += 1
    else if (m >= 30) result.review += 1
    else result.todo += 1
  }
  return result
})

const progressPercent = computed(() =>
  summary.value.total ? Math.round(summary.value.mastered / summary.value.total * 100) : 0
)

const pathChapterText = computed(() => {
  if (!path.value) return ''
  const names = (path.value.selectedChapters || []).map(x => x.chapterTitle)
  return names.length ? names.join('、') : '全部章节'
})

function masteryValue(k) {
  return masteryMap.value[k.id] ?? k.mastery ?? 0
}

function masteryText(value) {
  if (value >= 80) return '熟练'
  if (value >= 30) return '不熟练'
  return '未掌握'
}

function stateClass(k) {
  const m = masteryValue(k)
  if (m >= 80) return 'mastered'
  if (m >= 30) return 'review'
  return ''
}

function planStateClass(item) {
  const m = masteryMap.value[item.knowledgePointId] ?? item.mastery ?? 0
  if (m >= 80) return 'mastered'
  if (m >= 30) return 'review'
  return ''
}

function stateIcon(k, idx) {
  const m = masteryValue(k)
  if (m >= 80) return '✓'
  if (m >= 30) return '…'
  return idx + 1
}

function defaultChapters() {
  const chapters = profile.value.chapters || []
  return chapters
    .filter(ch => !ch.intro && ch.knowledgePoints && ch.knowledgePoints.length)
    .map(ch => ch.chapterId)
}

async function loadProfile() {
  if (!courseId.value) return
  try {
    const data = await http.get('/recommend/profile', { params: { courseId: courseId.value } })
    profile.value = data || { chapters: [], summary: { total: 0, todo: 0, review: 0, mastered: 0 } }
    const map = {}
    for (const ch of profile.value.chapters || []) {
      for (const k of ch.knowledgePoints || []) map[k.id] = k.mastery || 0
    }
    masteryMap.value = map
  } catch (e) { error.value = e.message }
}

async function onCourseChange() {
  path.value = null
  error.value = ''
  if (courseId.value) localStorage.setItem('pathCourseId', courseId.value)
  await loadProfile()
  selectedChapterIds.value = defaultChapters()
  try {
    const latest = await http.get('/recommend/path/latest', { params: { courseId: courseId.value } })
    path.value = latest || null
    if (latest && latest.selectedChapterIds && latest.selectedChapterIds.length) {
      selectedChapterIds.value = latest.selectedChapterIds.slice()
    }
  } catch (e) { /* 无历史路径时忽略 */ }
}

function toggleChapter(chapterId) {
  const ch = (profile.value.chapters || []).find(x => x.chapterId === chapterId)
  if (ch && ch.intro) return
  if (selectedChapterIds.value.includes(chapterId)) {
    selectedChapterIds.value = selectedChapterIds.value.filter(id => id !== chapterId)
  } else {
    selectedChapterIds.value = [...selectedChapterIds.value, chapterId]
  }
}

function selectAllChapters() {
  selectedChapterIds.value = defaultChapters()
}

function clearChapters() {
  selectedChapterIds.value = []
}

function stageItems(stageNo) {
  return (path.value?.items || []).filter(item => item.stageNo === stageNo)
}

function stageMastered(stage) {
  const ids = stage.knowledgePointIds || []
  return ids.filter(id => (masteryMap.value[id] ?? 0) >= 80).length
}

function stageProgress(stage) {
  const total = (stage.knowledgePointIds || []).length
  return total ? Math.round(stageMastered(stage) / total * 100) : 0
}

function scrollToStage(stageNo) {
  const el = document.getElementById('stage-' + stageNo)
  if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

async function downloadChapterResource(res) {
  error.value = ''
  try {
    const token = localStorage.getItem('token') || ''
    const resp = await fetch(`/api/v1/resources/${res.id}/download`, {
      headers: { Authorization: 'Bearer ' + token },
    })
    if (!resp.ok) {
      let msg = '下载失败'
      try { msg = (await resp.json()).message || msg } catch (e) { /* ignore */ }
      throw new Error(msg)
    }
    const blob = await resp.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${res.title}.${res.fileType || 'txt'}`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  } catch (e) { error.value = e.message }
}

async function generateTeaching(stage) {
  error.value = ''
  if (!stage.chapterId) {
    error.value = '当前阶段未关联章节'
    return
  }
  teachingLoadingId.value = stage.chapterId
  try {
    const data = await http.post(`/recommend/chapters/${stage.chapterId}/teaching-html`)
    teachingHtml.value = data.html || ''
    teachingTitle.value = data.title || stage.chapterTitle
    teachingFilename.value = data.filename || `${stage.chapterTitle}-章节教学页面.html`
    teachingMeta.value = data.mode === 'llm' ? '基于课程资料生成' : '课程模板生成'
  } catch (e) {
    error.value = e.message
  } finally {
    teachingLoadingId.value = ''
  }
}


async function startChapterTest(stage) {
  error.value = ''
  if (!stage.chapterId) {
    error.value = '当前阶段未关联章节'
    return
  }
  testingChapterId.value = stage.chapterId
  try {
    const data = await http.post(`/recommend/chapters/${stage.chapterId}/tests`)
    activeTest.value = data
    testReportHtml.value = ''
    testError.value = ''
    const map = {}
    for (const q of (data.questions || [])) map[q.id] = ''
    testAnswers.value = map
  } catch (e) {
    error.value = e.message
  } finally {
    testingChapterId.value = ''
  }
}

async function submitChapterTest() {
  if (!activeTest.value || testSubmitting.value) return
  testSubmitting.value = true
  testError.value = ''
  try {
    const data = await http.post(`/recommend/tests/${activeTest.value.testId}/submit`, {
      answers: testAnswers.value,
    })
    testReportHtml.value = data.html || ''
    testReportTitle.value = data.title || activeTest.value.title || '测试批改报告'
    testReportFilename.value = data.filename || '测试批改报告.html'
    testReportScore.value = data.score ?? 0
    activeTest.value = null
    testAnswers.value = {}
    await loadProfile()
  } catch (e) {
    testError.value = e.message
  } finally {
    testSubmitting.value = false
  }
}

function closeTest() {
  if (testSubmitting.value) return
  activeTest.value = null
  testAnswers.value = {}
  testError.value = ''
}

function closeReport() {
  testReportHtml.value = ''
}

function reportBlobUrl() {
  return URL.createObjectURL(new Blob([testReportHtml.value], { type: 'text/html;charset=utf-8' }))
}

function openReportWindow() {
  const url = reportBlobUrl()
  window.open(url, '_blank', 'noopener')
  setTimeout(() => URL.revokeObjectURL(url), 30000)
}

function downloadReport() {
  const url = reportBlobUrl()
  const a = document.createElement('a')
  a.href = url
  a.download = testReportFilename.value || '测试批改报告.html'
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

function closeTeaching() {
  teachingHtml.value = ''
}

function teachingBlobUrl() {
  return URL.createObjectURL(new Blob([teachingHtml.value], { type: 'text/html;charset=utf-8' }))
}

function openTeachingWindow() {
  const url = teachingBlobUrl()
  window.open(url, '_blank', 'noopener')
  setTimeout(() => URL.revokeObjectURL(url), 30000)
}

function downloadTeaching() {
  const url = teachingBlobUrl()
  const a = document.createElement('a')
  a.href = url
  a.download = teachingFilename.value || '教学页面.html'
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

async function generate() {
  error.value = ''
  if (!selectedChapterIds.value.length) {
    error.value = '请至少选择一个学习章节'
    return
  }
  generating.value = true
  try {
    path.value = await http.post('/recommend/path', {
      courseId: courseId.value,
      chapterIds: selectedChapterIds.value,
    })
    localStorage.setItem('pathCourseId', courseId.value)
    await router.push({ path: '/recommend/path', query: { courseId: courseId.value } })
  } catch (e) {
    error.value = e.message
  } finally {
    generating.value = false
  }
}

watch(isPathPage, async (val) => {
  if (!val || !courseId.value) return
  try {
    path.value = (await http.get('/recommend/path/latest', { params: { courseId: courseId.value } })) || null
  } catch (e) { /* 无历史路径时忽略 */ }
})

onMounted(async () => {
  try {
    courses.value = await http.get('/courses')
    const wanted = route.query.courseId || localStorage.getItem('pathCourseId') || ''
    const matched = courses.value.find(c => c.id === wanted)
    if (matched) courseId.value = matched.id
    else if (courses.value.length) courseId.value = courses.value[0].id
    await onCourseChange()
  } catch (e) { error.value = e.message }
})
</script>

<style scoped>
.path-page { display: flex; flex-direction: column; gap: 12px; }
.hero-card { padding: 20px 24px 16px; }
.hero-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 20px; flex-wrap: wrap; }
.hero-head h2 { margin: 0 0 6px; }
.progress-box { width: 260px; background: #f7fafc; border: 1px solid #e5edf5; border-radius: 10px; padding: 10px 12px; }
.progress-text { font-size: 13px; color: #475569; margin-bottom: 7px; }
.progress-text strong { font-size: 18px; color: #1f4e79; }
.progress-bar { height: 7px; background: #e2eaf2; border-radius: 99px; overflow: hidden; }
.progress-fill { height: 100%; background: linear-gradient(90deg, #2f6ea3, #49a078); border-radius: 99px; transition: width .25s; }
.state-counts { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 8px; }
.mini-state { font-size: 11px; padding: 2px 7px; border-radius: 10px; background: #eef2f6; color: #64748b; }
.mini-state.review { background: #fff5df; color: #a06b00; }
.mini-state.mastered { background: #e8f7ee; color: #1e8449; }
.toolbar { display: flex; gap: 12px; align-items: flex-end; flex-wrap: wrap; margin-top: 16px; padding-top: 14px; border-top: 1px solid #eef2f6; }
.toolbar-tip { padding-bottom: 10px; }
.field { display: flex; flex-direction: column; gap: 5px; }
.field-label { font-size: 12px; color: #64748b; }
.field select { height: 40px; min-width: 200px; }
.profile-card, .result-card { padding: 14px 18px 16px; }
.section-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 14px; }
.section-head h3 { margin: 0 0 5px; font-size: 17px; }
.head-tools { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; justify-content: flex-end; }
.head-tags { display: flex; gap: 6px; flex-wrap: wrap; justify-content: flex-end; }
.chapter-list { display: flex; flex-direction: column; gap: 8px; }
.chapter-block { border: 1px solid #e6eef6; border-radius: 8px; padding: 8px 10px; background: #fcfdff; }
.chapter-block.selected { border-color: #b9d4ea; background: #f8fcff; }
.chapter-block.intro { background: #fafbfc; }
.chapter-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 6px; }
.chapter-head-right { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; justify-content: flex-end; }
.chapter-check { display: flex; align-items: center; gap: 8px; cursor: pointer; }
.chapter-check input { padding: 0; margin: 0; }
.chapter-check strong { font-size: 13px; color: #1f4e79; }
.kp-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(195px, 1fr)); gap: 6px; }
.kp-card { display: flex; align-items: center; gap: 7px; border: 1px solid #e2ecf5; background: #fff; border-radius: 8px; padding: 6px 8px; transition: all .15s; }
.kp-card.mastered { border-color: #b7e1c4; background: #f2fbf5; }
.kp-status { width: 22px; height: 22px; min-width: 22px; border-radius: 50%; background: #e8f1fb; color: #1f4e79; font-size: 11px; font-weight: bold; display: flex; align-items: center; justify-content: center; }
.kp-card.mastered .kp-status { background: #1e8449; color: #fff; }
.kp-name { font-size: 12.5px; font-weight: 600; color: #1f2937; line-height: 1.4; }
.kp-meta { font-size: 11px; color: #8a98a8; margin-top: 1px; }
.kp-card.mastered .kp-meta { color: #3b8b5b; }
.kp-card.review { border-color: #f0d7a0; background: #fffaf0; }
.kp-card.review .kp-status { background: #d9a441; color: #fff; }
.kp-card.review .kp-meta { color: #a06b00; }
.generate-bar { display: flex; justify-content: space-between; align-items: center; gap: 14px; margin-top: 10px; padding-top: 10px; border-top: 1px solid #eef2f6; flex-wrap: wrap; }
.generate-bar strong { font-size: 14px; color: #1f4e79; }
.generate-bar .hint { margin-top: 3px; }
.generate-btn { height: 40px; padding: 0 22px; }
.agent-advice { background: #eef6fd; border: 1px solid #cfe1f2; border-radius: 10px; padding: 12px 14px; margin-bottom: 14px; }
.agent-advice-title { font-size: 13px; font-weight: bold; color: #1f4e79; margin-bottom: 5px; }
.agent-advice p { margin: 0; font-size: 13px; line-height: 1.7; color: #334155; }
.agent-advice .hint { display: block; margin-top: 5px; font-size: 11px; }
.path-summary { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 16px; }
.summary-item { background: #f7fafc; border: 1px solid #e5edf5; border-radius: 10px; padding: 10px 12px; display: flex; flex-direction: column; gap: 4px; }
.summary-item strong { font-size: 15px; color: #1f4e79; }
.summary-item span { font-size: 11px; color: #7b8a9b; }
.empty-path { text-align: center; color: #8a98a8; padding: 34px 12px; display: flex; flex-direction: column; align-items: center; gap: 7px; }
.empty-badge { width: 46px; height: 46px; border-radius: 14px; background: #eef5fc; color: #1f4e79; font-weight: bold; display: flex; align-items: center; justify-content: center; font-size: 13px; }
.empty-path strong { color: #334155; font-size: 15px; }
.empty-path span { font-size: 13px; max-width: 540px; line-height: 1.7; }
.empty-mini { font-size: 13px; color: #94a3b8; padding: 6px 2px; }
.plan-title { font-size: 14px; font-weight: bold; color: #1f4e79; margin: 6px 0 10px; }
.roadmap-wrap { display: flex; align-items: stretch; gap: 8px; overflow-x: auto; padding: 4px 2px 10px; }
.roadmap-card { min-width: 220px; max-width: 250px; flex: 1; border: 1px solid #d6e5f2; border-radius: 12px; padding: 12px 14px; background: #f8fcff; cursor: pointer; transition: all .15s; }
.roadmap-card:hover { border-color: #8fb5d5; box-shadow: 0 3px 10px rgba(31,78,121,.1); }
.roadmap-card.pre { background: #fffaf0; border-color: #f0d7a0; }
.roadmap-top { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
.roadmap-no { width: 26px; height: 26px; border-radius: 50%; background: #1f4e79; color: #fff; font-size: 12px; font-weight: bold; display: flex; align-items: center; justify-content: center; }
.roadmap-title { font-size: 14px; font-weight: bold; color: #1f2937; line-height: 1.5; min-height: 42px; }
.roadmap-meta { font-size: 11px; color: #7b8a9b; margin: 6px 0; }
.roadmap-progress { height: 6px; background: #e6eef6; border-radius: 99px; overflow: hidden; }
.roadmap-progress > div { height: 100%; background: linear-gradient(90deg, #2f6ea3, #49a078); transition: width .2s; }
.roadmap-progress-text { font-size: 11px; color: #8a98a8; margin-top: 4px; }
.roadmap-arrow { align-self: center; color: #9db2c6; font-size: 22px; font-weight: bold; flex-shrink: 0; }
.stage-panel { border: 1px solid #e5edf5; border-radius: 12px; padding: 14px; margin-bottom: 12px; background: #fcfdff; scroll-margin-top: 80px; }
.stage-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 12px; }
.stage-title-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.stage-title-row strong { font-size: 15px; color: #1f4e79; }
.stage-index { font-size: 12px; font-weight: bold; color: #fff; background: #1f4e79; border-radius: 10px; padding: 2px 9px; }
.stage-kp-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 10px; }
.plan-card { border: 1px solid #e4edf5; border-radius: 10px; padding: 11px 12px; background: #fff; display: flex; flex-direction: column; gap: 6px; transition: border-color .15s, background .15s; }
.plan-card.review { border-color: #f0d7a0; background: #fffaf0; }
.plan-card.review .plan-order { background: #d9a441; color: #fff; }
.plan-card.review .plan-tags .tag { background: #fff3dc; color: #8a5a00; border-color: #f0d7a0; }
.plan-card.mastered { border-color: #b7e1c4; background: #f2fbf5; }
.plan-card.mastered .plan-order { background: #1e8449; color: #fff; }
.plan-card.mastered .plan-tags .tag { background: #eaf7ee; color: #3b8b5b; border-color: #c9e5d3; }
.plan-card-head { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.plan-card-head strong { font-size: 14px; }
.plan-order { width: 22px; height: 22px; border-radius: 50%; background: #e8f1fb; color: #1f4e79; font-size: 11px; font-weight: bold; display: inline-flex; align-items: center; justify-content: center; }
.plan-tags { display: flex; gap: 6px; flex-wrap: wrap; }
.plan-foot { margin-top: auto; padding-top: 4px; }
.status-pill { display: inline-flex; align-items: center; padding: 4px 10px; border: 1px solid #d7e3ee; border-radius: 8px; font-size: 12px; color: #475569; background: #f8fbfe; }
.timeline { display: flex; flex-direction: column; gap: 12px; }
.step { display: flex; gap: 12px; }
.step-rail { display: flex; flex-direction: column; align-items: center; width: 30px; flex-shrink: 0; }
.step-dot { width: 28px; height: 28px; border-radius: 50%; background: #1f4e79; color: #fff; font-size: 12px; font-weight: bold; display: flex; align-items: center; justify-content: center; }
.step-connector { width: 2px; flex: 1; background: #dbe7f2; margin-top: 5px; }
.step-card { flex: 1; min-width: 0; border: 1px solid #e5edf5; border-radius: 10px; padding: 11px 14px; display: flex; justify-content: space-between; align-items: center; gap: 12px; background: #fff; }
.step-main { min-width: 0; }
.step-title-row { display: flex; gap: 7px; align-items: center; flex-wrap: wrap; margin-bottom: 6px; }
.step-title { font-size: 15px; font-weight: bold; }
.step-reason { font-size: 13px; color: #475569; line-height: 1.6; }
.step-res { font-size: 12px; color: #8a98a8; margin-top: 5px; line-height: 1.5; }
.path-actions { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-top: 18px; padding-top: 14px; border-top: 1px solid #eef2f6; }
.stage-head-right { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; justify-content: flex-end; }
.stage-res-actions { display: flex; gap: 6px; flex-wrap: wrap; }
.plan-foot { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; margin-top: auto; padding-top: 4px; }
.teaching-mask { position: fixed; inset: 0; background: rgba(15, 30, 50, .52); display: flex; align-items: center; justify-content: center; z-index: 40; padding: 20px; }
.teaching-dialog { width: min(1080px, 96vw); height: min(780px, 90vh); padding: 14px 16px; display: flex; flex-direction: column; gap: 10px; }
.teaching-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; }
.teaching-head strong { font-size: 16px; color: #1f4e79; margin-right: 8px; }
.teaching-actions { display: flex; gap: 6px; align-items: center; }
.teaching-frame { flex: 1; width: 100%; border: 1px solid #dce8f3; border-radius: 10px; background: #fff; }
.test-dialog { height: min(820px, 92vh); }
.test-body { flex: 1; overflow-y: auto; padding-right: 4px; }
.test-q { border: 1px solid #e3ebf3; border-radius: 10px; padding: 12px 14px; margin-bottom: 12px; background: #fbfdff; }
.test-q-head { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
.test-q-no { width: 24px; height: 24px; border-radius: 50%; background: #1f4e79; color: #fff; font-size: 12px; font-weight: 700; display: inline-flex; align-items: center; justify-content: center; }
.test-q-text { font-weight: 600; margin-bottom: 8px; white-space: pre-wrap; line-height: 1.7; }
.test-options { display: flex; flex-direction: column; gap: 7px; }
.test-option { display: flex; align-items: flex-start; gap: 7px; font-size: 14px; color: #334155; cursor: pointer; }
.test-option input { margin-top: 4px; }
.test-q input:not([type=radio]), .test-q textarea { width: 100%; border: 1px solid #d7e3ee; border-radius: 8px; padding: 8px 10px; font-family: inherit; font-size: 14px; }
.test-foot { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; }
@media (max-width: 760px) {
  .progress-box { width: 100%; }
  .path-summary { grid-template-columns: repeat(2, 1fr); }
  .step-card { flex-direction: column; align-items: flex-start; }
}
</style>
