<template>
  <div class="admin-page">
    <div class="card">
      <h2>管理端</h2>
      <div class="stats" v-if="stats">
        <span class="tag">课程 {{ courses.length }} 门</span>
        <span class="tag">资料 {{ stats.resourceTotal }} 份</span>
        <span class="tag green">已通过 {{ approvedCount }}</span>
        <span class="tag warn">审批与处理中 {{ pendingCount }}</span>
        <span class="tag red">未通过 {{ rejectedCount }}</span>
        <span class="tag">问答会话 {{ stats.conversationTotal }}</span>
        <span class="tag">AI 调用 {{ stats.aiCallTotal }} 次</span>
      </div>

      <div class="res-head">
        <h3 style="margin:0">课程资源管理</h3>
      </div>
      <div class="crumb">
        <button class="link" @click="backToCourses">课程列表</button>
        <template v-if="selectedCourse">
          <span>/</span>
          <span class="crumb-current">{{ selectedCourse.name }}</span>
        </template>
      </div>
      <p class="msg">{{ error }}</p>
      <p v-if="message" class="ok-msg">{{ message }}</p>

      <!-- 第一级：课程分类 -->
      <div v-if="!selectedCourse" class="course-grid">
        <div v-for="c in courseCards" :key="c.id" class="course-card" @click="openCourse(c)">
          <div class="course-title">{{ c.name }}</div>
          <div class="hint">{{ c.description }}</div>
          <div class="course-meta">
            <span class="tag gray">{{ c.chapterCount }} 个章节</span>
            <span class="tag">{{ c.resourceCount }} 份资料</span>
            <span v-if="c.counts.approved" class="tag green">已通过 {{ c.counts.approved }}</span>
            <span v-if="c.counts.pending" class="tag warn">审批与处理中 {{ c.counts.pending }}</span>
            <span v-if="c.counts.rejected" class="tag red">未通过 {{ c.counts.rejected }}</span>
          </div>
          <div v-if="c.resourceCount" class="course-meta">
            <span class="hint">{{ categoryLine(resources.filter(r => r.courseId === c.id)) }}</span>
          </div>
        </div>
        <div v-if="!courseCards.length" class="hint">暂无课程</div>
      </div>

      <!-- 大章节与细分资料合并展示，可直接审核/删除 -->
      <template v-else>
        <div class="row" style="margin-top:2px; margin-bottom:6px">
          <button class="ghost small" @click="backToCourses">← 返回课程</button>
          <strong>{{ selectedCourse.name }} 的章节与资料</strong>
          <button class="ghost small" @click="loadResources">刷新</button>
          <span class="hint">按章节/资料范围分组，细分资料直接列在对应章节下方</span>
        </div>
        <div class="filter-row">
          <span class="hint">资料分类：</span>
          <button v-for="opt in categoryOptions" :key="opt.value" class="filter-chip"
                  :class="{ active: categoryFilter === opt.value }" @click="categoryFilter = opt.value">
            {{ opt.label }}
          </button>
        </div>
        <div v-if="!resourceSections.length" class="hint">当前分类下暂无资料</div>
        <div v-for="sec in resourceSections" :key="sec.id" class="section-block">
          <div class="section-head-row">
            <div class="section-title-wrap">
              <button class="section-toggle" @click="toggleSection(sec.id)" :title="collapsedSections[sec.id] ? '展开' : '收起'">
                {{ collapsedSections[sec.id] ? '▸' : '▾' }}
              </button>
              <strong>{{ sec.title }}</strong>
              <span class="hint" style="margin-left:8px">共 {{ sec.resources.length }} 份资料</span>
              <span v-if="sec.categoryLine" class="hint" style="margin-left:8px">{{ sec.categoryLine }}</span>
            </div>
            <div class="row-tags">
              <span v-if="sec.counts.approved" class="tag green">已通过 {{ sec.counts.approved }}</span>
              <span v-if="sec.counts.pending" class="tag warn">审批与处理中 {{ sec.counts.pending }}</span>
              <span v-if="sec.counts.rejected" class="tag red">未通过 {{ sec.counts.rejected }}</span>
            </div>
          </div>
          <div v-show="!collapsedSections[sec.id]" class="section-resources">
            <div v-for="r in sec.resources" :key="r.id" class="res-row">
              <div class="res-row-main">
                <div class="res-line">
                  <strong>{{ r.title }}</strong>
                  <span class="tag">{{ r.categoryText || ({ courseware: '课件', textbook: '课本', exercise: '习题' }[r.category] || '课件') }}</span>
                  <span class="tag gray">{{ r.scopeText || '按章节' }}</span>
                  <span :class="['tag', statusClass(r.status)]">{{ statusText[r.status] || r.status }}</span>
                  <span class="hint">{{ r.fileType.toUpperCase() }} · 知识库版本 v{{ r.kbVersion }}</span>
                </div>
                <div v-if="r.status === 'rejected'" class="reject-reason">未通过理由：{{ displayReason(r.auditRemark) }}</div>
              </div>
              <div class="res-actions">
                <template v-if="r.status === 'pending'">
                  <button class="primary small" @click="audit(r.id, 'approved')">通过并同步</button>
                  <button class="danger small" @click="audit(r.id, 'rejected')">驳回</button>
                  <button class="ghost small" @click="aiReview(r)">重新 AI 审批</button>
                </template>
                <button class="danger small" @click="removeResource(r)">删除</button>
              </div>
            </div>
          </div>
        </div>
      </template>
    </div>

    <div class="card" style="margin-top:18px">
      <h3 style="margin-top:0">AI 配置</h3>
      <p class="hint">点击“修改”后可编辑配置，保存后立即生效。留空 API Key 表示保留当前已配置的密钥。</p>
      <div class="row">
        <label class="field-label">Provider</label>
        <select v-model="config.provider" style="width:200px" :disabled="!editingConfig">
          <option value="mock">mock（本地模拟，无需地址和 Key）</option>
          <option value="deepseek">deepseek（真实模型）</option>
        </select>
      </div>
      <template v-if="config.provider === 'deepseek'">
        <div class="row">
          <label class="field-label">模型名称</label>
          <input v-model="config.model" placeholder="如 deepseek-flash" style="flex:1; min-width:160px" :disabled="!editingConfig" />
        </div>
        <div class="row">
          <label class="field-label">API 地址</label>
          <input v-model="config.baseUrl" placeholder="如 https://api.deepseek.com/v1" style="flex:1; min-width:240px" :disabled="!editingConfig" />
        </div>
        <div class="row">
          <label class="field-label">API Key</label>
          <input v-model="config.apiKey" type="password" :placeholder="keyPlaceholder" style="flex:1; min-width:240px" :disabled="!editingConfig" />
          <label class="check"><input type="checkbox" v-model="config.enabled" :disabled="!editingConfig" /> 启用</label>
        </div>
      </template>
      <p v-else class="hint">Mock 模式用于本地演示和测试，不需要填写模型地址和 API Key；切换到 deepseek 后再填写真实接口信息。</p>
      <div class="row">
        <label class="check"><input type="checkbox" v-model="config.webSearchEnabled" :disabled="!editingConfig" /> 启用网络搜索（Tavily）</label>
        <label class="field-label">Tavily API Key</label>
        <input v-model="config.tavilyApiKey" type="password" :placeholder="tavilyPlaceholder" style="flex:1; min-width:240px" :disabled="!editingConfig" />
      </div>
      <p v-if="error" class="msg">{{ error }}</p>
      <div class="row">
        <button class="primary small" :disabled="editingConfig" @click="startEditConfig">修改</button>
        <button class="primary small" :disabled="!editingConfig || configSaving" @click="saveConfig">{{ configSaving ? '保存中…' : '保存' }}</button>
        <span v-if="configFeedback" class="config-feedback">{{ configFeedback }}</span>
        <span class="tag" :class="savedConfig.enabled && savedConfig.provider === 'deepseek' && savedConfig.hasApiKey ? 'green' : 'gray'">
          当前生效：{{ runtimeText }}
        </span>
        <span class="tag" :class="savedConfig.webSearchEnabled && savedConfig.hasTavilyKey ? 'green' : 'gray'">
          网络搜索：{{ savedConfig.webSearchEnabled && savedConfig.hasTavilyKey ? '已启用' : '未启用' }}
        </span>
      </div>
      <div class="config-summary">
        <span>已保存配置：{{ savedConfig.provider }} / {{ savedConfig.model || '—' }}</span>
        <span v-if="savedConfig.baseUrl"> / {{ savedConfig.baseUrl }}</span>
        <span v-if="savedConfig.apiKey"> / Key：{{ savedConfig.apiKey }}</span>
        <span v-else> / 未配置 Key</span>
        <span> / {{ savedConfig.enabled ? '已启用' : '未启用' }}</span>
        <span> · Tavily：{{ savedConfig.hasTavilyKey ? savedConfig.tavilyApiKey : '未配置' }}</span>
      </div>
    </div>

    <div class="card" style="margin-top:18px">
      <h3 style="margin-top:0">用户账号管理</h3>
      <div v-if="!users.length" class="hint">暂无用户</div>
      <div v-for="u in users" :key="u.id" class="item user-row">
        <span><strong>{{ u.username }}</strong>（{{ u.name || '-' }}）</span>
        <span class="tag">{{ roleText[u.role] || u.role }}</span>
        <span class="tag" :class="u.status === 'active' ? 'green' : 'red'">{{ u.status === 'active' ? '正常' : '已停用' }}</span>
        <button v-if="u.id !== currentUserId" class="ghost small" @click="toggleUser(u)">{{ u.status === 'active' ? '停用' : '启用' }}</button>
        <span v-else class="tag gray">当前账号</span>
      </div>
    </div>

    <div class="card" style="margin-top:18px">
      <div class="log-head">
        <div>
          <h3 style="margin:0">最近 AI 调用</h3>
          <div class="hint" style="margin-top:4px">共 {{ logs.length }} 条记录<span v-if="logRefreshedAt"> · 最近刷新 {{ logRefreshedAt }}</span></div>
        </div>
        <div class="log-actions">
          <span v-if="logFeedback" class="log-feedback">{{ logFeedback }}</span>
          <button class="ghost small" :disabled="logLoading" @click="loadLogs(true)">{{ logLoading ? '刷新中…' : '刷新日志' }}</button>
          <button class="ghost small" :disabled="logLoading || !logs.length" @click="clearLogs">清空日志</button>
        </div>
      </div>
      <div v-if="!logs.length" class="hint">暂无调用记录</div>
      <div v-for="log in logs" :key="log.id" class="item log-row">
        <span class="tag">{{ log.agentText || log.agent }}</span>
        <span class="tag gray">{{ log.userName || log.username || '未知用户' }}{{ log.userRoleText ? ' · ' + log.userRoleText : '' }}</span>
        <span class="tag gray">{{ log.sceneText || log.scene }}</span>
        <span class="tag gray">{{ formatLogTime(log.createdAt) }}</span>
        <span>{{ log.provider }} / {{ log.model }}</span>
        <span class="tag" :class="log.status === 'ok' ? 'green' : 'red'">{{ log.status }}</span>
        <span>{{ log.latencyMs }} ms</span>
        <span class="hint">{{ log.error }}</span>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import http from '../api/http'

const courses = ref([])
const resources = ref([])
const chapters = ref([])
const selectedCourse = ref(null)
const stats = ref(null)
const logs = ref([])
const users = ref([])
const currentUserId = ref('')
const roleText = { student: '学生', teacher: '教师', admin: '管理员' }
const error = ref('')
const message = ref('')
const logLoading = ref(false)
const logRefreshedAt = ref('')
const logFeedback = ref('')
const editingConfig = ref(false)
const configSaving = ref(false)
const configFeedback = ref('')
const statusText = { pending: '审批与处理中', approved: '已通过', rejected: '未通过' }
const categoryOptions = [
  { value: '', label: '全部' },
  { value: 'courseware', label: '课件' },
  { value: 'textbook', label: '课本' },
  { value: 'exercise', label: '习题' },
]
const categoryFilter = ref('')
function displayReason(text) {
  let t = (text || '').replace(/^AI 审批与处理：/, '').trim()
  if (t.startsWith('{')) {
    try {
      const obj = JSON.parse(t)
      if (obj && obj.reason) t = String(obj.reason)
    } catch (e) {
      const m = t.match(/"reason"\s*:\s*"([^"]*)/)
      t = m ? m[1] : t.replace(/^\{.*?"reason"\s*:\s*"?/, '').replace(/["}]*$/, '')
    }
  }
  return t || '未填写具体理由'
}
function formatLogTime(iso) {
  if (!iso) return ''
  const hasZone = /[zZ]$|[+-]\d{2}:?\d{2}$/.test(iso)
  const date = new Date(hasZone ? iso : iso + 'Z')
  if (Number.isNaN(date.getTime())) return iso
  const pad = (n) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}
function statusClass(s) { return s === 'approved' ? 'green' : s === 'rejected' ? 'red' : 'warn' }
function statusCounts(list) {
  const counts = { pending: 0, approved: 0, rejected: 0 }
  for (const r of (list || [])) {
    if (r.status in counts) counts[r.status] += 1
    else counts.pending += 1
  }
  return counts
}
function categoryCounts(list) {
  const counts = { courseware: 0, textbook: 0, exercise: 0 }
  for (const r of (list || [])) {
    const key = r.category || 'courseware'
    if (key in counts) counts[key] += 1
  }
  return counts
}
function categoryLine(list) {
  const counts = categoryCounts(list)
  const parts = []
  if (counts.courseware) parts.push(`课件 ${counts.courseware}`)
  if (counts.textbook) parts.push(`课本 ${counts.textbook}`)
  if (counts.exercise) parts.push(`习题 ${counts.exercise}`)
  return parts.join(' · ')
}
function matchesCategory(r) {
  return !categoryFilter.value || (r.category || 'courseware') === categoryFilter.value
}
const config = reactive({ provider: 'mock', model: 'deepseek-flash', baseUrl: '', apiKey: '', enabled: false, timeout: 90, webSearchEnabled: false, tavilyApiKey: '' })
const savedConfig = reactive({ provider: 'mock', model: '', baseUrl: '', apiKey: '', hasApiKey: false, enabled: false, timeout: 90, webSearchEnabled: false, tavilyApiKey: '', hasTavilyKey: false })

const pendingCount = computed(() => resources.value.filter(r => r.status === 'pending').length)
const approvedCount = computed(() => resources.value.filter(r => r.status === 'approved').length)
const rejectedCount = computed(() => resources.value.filter(r => r.status === 'rejected').length)
const keyPlaceholder = computed(() => savedConfig.hasApiKey ? `当前已配置：${savedConfig.apiKey}（留空不修改）` : '请输入 API Key')
const tavilyPlaceholder = computed(() => savedConfig.hasTavilyKey ? `当前已配置：${savedConfig.tavilyApiKey}（留空不修改）` : '请输入 Tavily API Key')
const runtimeText = computed(() => {
  if (savedConfig.enabled && savedConfig.provider === 'deepseek' && savedConfig.hasApiKey) return 'DeepSeek 真实模型'
  return 'Mock 模式'
})
const courseCards = computed(() => courses.value.map(c => {
  const list = resources.value.filter(r => r.courseId === c.id)
  return {
    ...c,
    chapterCount: chaptersByCourse.value[c.id] || 0,
    resourceCount: list.length,
    counts: statusCounts(list),
    categories: categoryCounts(list),
  }
}))
const chaptersByCourse = ref({})

const SCOPE_TITLES = {
  course: '全课程/整本资料（不按章节）',
  midterm: '期中资料（不按章节）',
  final: '期末资料（不按章节）',
}
const collapsedSections = ref({})
function toggleSection(id) {
  collapsedSections.value = { ...collapsedSections.value, [id]: !collapsedSections.value[id] }
}
function makeSection(id, title, list) {
  return { id, title, resources: list, counts: statusCounts(list), categoryLine: categoryLine(list) }
}
// 大章节和章节下的细分资料合并展示；当前分类下没有资料的章节/范围自动隐藏
const resourceSections = computed(() => {
  if (!selectedCourse.value) return []
  const courseRes = resources.value.filter(r => r.courseId === selectedCourse.value.id && matchesCategory(r))
  const sections = []
  const chapterIds = new Set()
  for (const ch of chapters.value) {
    chapterIds.add(ch.id)
    const list = courseRes.filter(r => r.chapterId === ch.id)
    if (list.length) sections.push(makeSection(`ch:${ch.id}`, ch.title, list))
  }
  const orphan = new Map()
  for (const r of courseRes) {
    if (r.chapterId && !chapterIds.has(r.chapterId)) {
      if (!orphan.has(r.chapterId)) orphan.set(r.chapterId, { title: r.chapterTitle || '未分章资料', list: [] })
      orphan.get(r.chapterId).list.push(r)
    }
  }
  for (const [id, val] of orphan) sections.push(makeSection(`orphan:${id}`, val.title, val.list))
  for (const [scope, title] of Object.entries(SCOPE_TITLES)) {
    const list = courseRes.filter(r => !r.chapterId && (r.scope || 'course') === scope)
    if (list.length) sections.push(makeSection(`scope:${scope}`, title, list))
  }
  return sections
})

let pollTimer = null
function stopPolling() {
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null }
}
function startPolling() {
  if (pollTimer) return
  pollTimer = setInterval(async () => {
    if (!resources.value.some(r => r.status === 'pending')) { stopPolling(); return }
    try {
      resources.value = await http.get('/admin/resources')
      stats.value = await http.get('/statistics/learning')
      if (!resources.value.some(r => r.status === 'pending')) stopPolling()
    } catch (e) { /* ignore transient errors while polling */ }
  }, 3000)
}

async function loadResources() {
  error.value = ''
  try {
    resources.value = await http.get('/admin/resources')
    stats.value = await http.get('/statistics/learning')
    if (resources.value.some(r => r.status === 'pending')) startPolling()
    else stopPolling()
    courses.value = await http.get('/courses')
    if (selectedCourse.value && !courses.value.some(c => c.id === selectedCourse.value.id)) {
      selectedCourse.value = null
      chapters.value = []
      message.value = '该课程资料已全部删除，空课程已自动移除'
    }
    const map = {}
    await Promise.all(courses.value.map(async c => {
      const chs = await http.get(`/courses/${c.id}/chapters`)
      map[c.id] = (chs || []).length
    }))
    chaptersByCourse.value = map
    if (selectedCourse.value) {
      chapters.value = await http.get(`/courses/${selectedCourse.value.id}/chapters`)
    }
  } catch (e) { error.value = e.message }
}

async function openCourse(c) {
  error.value = ''
  selectedCourse.value = c
  categoryFilter.value = ''
  try {
    chapters.value = await http.get(`/courses/${c.id}/chapters`)
  } catch (e) { error.value = e.message }
}

function backToCourses() {
  selectedCourse.value = null
  chapters.value = []
}

async function audit(id, result) {
  error.value = ''
  message.value = ''
  let remark = ''
  if (result === 'rejected') {
    remark = (window.prompt('请输入未通过理由') || '').trim()
    if (!remark) return
  }
  try {
    const data = await http.post('/admin/audit', { targetType: 'resource', targetId: id, result, remark })
    message.value = `审核结果：${statusText[data.status]}，索引状态：${data.indexStatus}`
    await loadResources()
    await loadLogs()
  } catch (e) { error.value = e.message }
}

async function aiReview(r) {
  error.value = ''
  message.value = ''
  try {
    const data = await http.post(`/admin/resources/${r.id}/ai-review`)
    const resultText = data.status === 'approved' ? '通过' : '驳回'
    const webText = data.webSearchUsed ? '，已联网核查' : ''
    message.value = `AI 审批与处理：${resultText}${webText}（${data.reason}）`
    await loadResources()
    await loadLogs()
  } catch (e) { error.value = e.message }
}

async function removeResource(r) {
  if (!window.confirm(`确定删除资源“${r.title}”吗？`)) return
  error.value = ''
  message.value = ''
  try {
    await http.delete(`/admin/resources/${r.id}`)
    message.value = `已删除资源：${r.title}`
    await loadResources()
    await loadLogs()
  } catch (e) { error.value = e.message }
}

function applyConfig(data) {
  Object.assign(savedConfig, {
    provider: data.provider || 'mock',
    model: data.model || '',
    baseUrl: data.baseUrl || '',
    apiKey: data.apiKey || '',
    hasApiKey: !!data.hasApiKey || !!data.apiKey,
    enabled: !!data.enabled,
    timeout: data.timeout || 90,
    webSearchEnabled: !!data.webSearchEnabled,
    tavilyApiKey: data.tavilyApiKey || '',
    hasTavilyKey: !!data.hasTavilyKey || !!data.tavilyApiKey,
  })
  Object.assign(config, {
    provider: savedConfig.provider,
    model: savedConfig.model,
    baseUrl: savedConfig.baseUrl,
    apiKey: '',
    enabled: savedConfig.enabled,
    timeout: savedConfig.timeout,
    webSearchEnabled: savedConfig.webSearchEnabled,
    tavilyApiKey: '',
  })
  editingConfig.value = false
}

async function loadConfig() {
  error.value = ''
  try {
    applyConfig(await http.get('/admin/ai-config'))
  } catch (e) { error.value = e.message }
}

function startEditConfig() {
  error.value = ''
  configFeedback.value = ''
  editingConfig.value = true
}

async function saveConfig() {
  if (!editingConfig.value || configSaving.value) return
  error.value = ''
  configFeedback.value = ''
  configSaving.value = true
  try {
    const payload = {
      provider: config.provider,
      model: config.model,
      baseUrl: config.baseUrl,
      apiKey: config.apiKey,
      enabled: config.provider === 'deepseek' ? config.enabled : false,
      timeout: savedConfig.timeout || 90,
      webSearchEnabled: config.webSearchEnabled,
      tavilyApiKey: config.tavilyApiKey,
    }
    const data = await http.put('/admin/ai-config', payload)
    applyConfig({ ...data, hasApiKey: data.hasApiKey || savedConfig.hasApiKey, hasTavilyKey: data.hasTavilyKey || savedConfig.hasTavilyKey })
    configFeedback.value = '保存成功，配置已立即生效'
  } catch (e) {
    error.value = e.message
  } finally {
    configSaving.value = false
  }
}

async function loadLogs(manual = false) {
  if (logLoading.value) return
  logLoading.value = true
  logFeedback.value = ''
  try {
    logs.value = (await http.get('/admin/call-logs')) || []
    const now = new Date()
    logRefreshedAt.value = now.toLocaleTimeString('zh-CN', { hour12: false })
    if (manual) {
      const text = `已刷新，共 ${logs.value.length} 条`
      logFeedback.value = text
      setTimeout(() => { if (logFeedback.value === text) logFeedback.value = '' }, 2600)
    }
  } catch (e) {
    error.value = e.message
  } finally {
    logLoading.value = false
  }
}

async function loadUsers() {
  try { users.value = await http.get('/admin/users') } catch (e) { error.value = e.message }
}

async function clearLogs() {
  if (logLoading.value || !logs.value.length) return
  if (!window.confirm('确定清空全部 AI 调用日志吗？清空后不能恢复。')) return
  logLoading.value = true
  logFeedback.value = ''
  error.value = ''
  try {
    const data = await http.delete('/admin/call-logs')
    logs.value = []
    logRefreshedAt.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
    const text = `已清空 ${data?.deleted ?? 0} 条`
    logFeedback.value = text
    setTimeout(() => { if (logFeedback.value === text) logFeedback.value = '' }, 2600)
  } catch (e) {
    error.value = e.message
  } finally {
    logLoading.value = false
  }
}

async function toggleUser(u) {
  if (u.id === currentUserId.value) return
  error.value = ''
  try {
    const status = u.status === 'active' ? 'disabled' : 'active'
    await http.put(`/admin/users/${u.id}/status`, { status })
    await loadUsers()
  } catch (e) { error.value = e.message }
}

onMounted(async () => {
  try {
    courses.value = await http.get('/courses')
    const me = await http.get('/auth/me')
    currentUserId.value = me.id
    await loadConfig()
    await loadResources()
    await loadLogs()
    await loadUsers()
  } catch (e) { error.value = e.message }
})
onUnmounted(stopPolling)
</script>

<style scoped>
.stats { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; }
.filter-row { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; margin: 8px 0 10px; }
.filter-chip { border: 1px solid #cbd5e1; background: #fff; color: #475569; border-radius: 14px; padding: 4px 13px; font-size: 12.5px; cursor: pointer; }
.filter-chip:hover { border-color: #1f4e79; color: #1f4e79; }
.filter-chip.active { background: #1f4e79; border-color: #1f4e79; color: #fff; }
.row-tags { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; justify-content: flex-end; }
.section-block { border: 1px solid #e6eef6; border-radius: 8px; margin-bottom: 8px; overflow: hidden; background: #fff; }
.section-head-row { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 7px 12px; background: #f7fafc; border-bottom: 1px solid #eef2f6; flex-wrap: wrap; }
.section-title-wrap { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; min-width: 0; }
.section-toggle { border: 0; background: none; color: #1f4e79; cursor: pointer; font-size: 13px; padding: 0 2px; line-height: 1; }
.section-resources { padding: 0 12px; }
.res-row { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; padding: 7px 0; border-bottom: 1px solid #f0f4f8; }
.res-row:last-child { border-bottom: 0; }
.res-row-main { min-width: 0; flex: 1; }
.res-actions { display: flex; gap: 5px; flex-shrink: 0; flex-wrap: wrap; justify-content: flex-end; }
.res-row .res-line strong { font-size: 13.5px; }
.res-row .tag { font-size: 11.5px; padding: 1px 7px; }
.res-row .reject-reason { font-size: 12.5px; margin-top: 3px; }
.crumb { display: flex; gap: 8px; align-items: center; font-size: 14px; margin: 8px 0 12px; color: #64748b; }
.link { border: 0; background: none; color: #1f4e79; cursor: pointer; padding: 0; font-size: 14px; }
.link:hover { text-decoration: underline; }
.crumb-current { color: #1f2937; font-weight: bold; }
.course-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 14px; }
.course-card { border: 1px solid #e0eaf3; border-radius: 8px; padding: 16px; cursor: pointer; background: #fbfdff; transition: all .15s; }
.course-card:hover { border-color: #1f4e79; box-shadow: 0 3px 10px rgba(31,78,121,.12); }
.course-title { font-size: 16px; font-weight: bold; margin-bottom: 6px; }
.course-meta { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 10px; }
.chapter-list { border: 1px solid #eef2f6; border-radius: 8px; overflow: hidden; }
.chapter-row { display: flex; justify-content: space-between; align-items: center; padding: 13px 16px; border-bottom: 1px solid #eef2f6; cursor: pointer; }
.chapter-row:last-child { border-bottom: 0; }
.chapter-row:hover { background: #f5f9fd; }
.arrow { color: #1f4e79; font-size: 13px; margin-left: 8px; }
.res-line { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.res-summary { font-size: 13px; color: #5b6b7c; margin: 5px 0; }
.ok-msg { color: #1e8449; margin: 8px 0 0; }
.field-label { font-size: 13px; color: #475569; white-space: nowrap; }
.check { display: flex; align-items: center; gap: 5px; font-size: 14px; white-space: nowrap; }
.check input { padding: 0; }
.config-feedback { color: #1e8449; font-size: 12px; }
.config-summary { margin-top: 10px; font-size: 13px; color: #64748b; background: #f7fafc; border-radius: 6px; padding: 8px 10px; }
.log-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 10px; }
.log-actions { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }
.log-feedback { color: #1e8449; font-size: 12px; }
.log-row { display: flex; gap: 10px; align-items: center; font-size: 13px; flex-wrap: wrap; }
.user-row { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.res-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin: 14px 0 8px; }
.reject-reason { margin-top: 5px; color: #b42318; font-size: 13px; line-height: 1.6; }
</style>
