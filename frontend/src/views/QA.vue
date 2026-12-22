<template>
  <div class="qa-page">
    <aside class="history-panel">
      <button class="primary new-chat" @click="newChat">＋ 新对话</button>
      <div class="side-title">问答历史</div>
      <div class="history-list">
        <div v-if="!history.length" class="side-empty">还没有历史对话</div>
        <div v-for="c in history" :key="c.conversationId" class="history-item"
             :class="{ active: c.conversationId === sessionId }">
          <div class="history-info" @click="openHistory(c)">
            <div class="history-title">{{ c.title || '新对话' }}</div>
            <div class="history-sub">{{ c.messages.length }} 条消息</div>
          </div>
          <button class="history-del" title="删除对话" @click.stop="deleteHistory(c)">×</button>
        </div>
      </div>
    </aside>

    <section class="chat-panel">
      <header class="chat-header">
        <div class="chat-title-wrap">
          <div class="chat-avatar">AI</div>
          <div>
            <h2>AI 课程助手</h2>
            <div class="status-line">
              <span class="dot" :class="{ on: status.llmReady }"></span>
              <span>{{ status.llmReady ? '已连接真实大模型' : 'Mock 模式（本地）' }}</span>
              <span class="sep">·</span>
              <span>资料库 {{ status.resourceTotal }} 份资料</span>
              <span class="sep">·</span>
              <span>网络搜索{{ status.webSearchReady ? '可用' : '未启用' }}</span>
            </div>
          </div>
        </div>
        <div class="course-pick">
          <span class="pick-label">当前课程</span>
          <select v-model="courseId">
            <option v-for="c in courses" :key="c.id" :value="c.id">{{ c.name }}</option>
          </select>
        </div>
      </header>

      <div ref="bodyRef" class="chat-body">
        <div v-if="!messages.length" class="welcome">
          <div class="welcome-logo">AI</div>
          <h3>你好，我是 AI 课程学习助手</h3>
          <p>可以先选择右上角课程，然后直接提问。我会先查当前课程课件，未命中会扩大检索其他课程或联网搜索；找不到资料时也会结合通用知识回答并提示。</p>
          <div class="suggestions">
            <button v-for="q in suggestions" :key="q" class="suggest" @click="quickAsk(q)">{{ q }}</button>
          </div>
        </div>

        <div v-for="(m, i) in messages" :key="i" class="msg-row" :class="m.role">
          <div class="msg-avatar">{{ m.role === 'user' ? '我' : 'AI' }}</div>
          <div class="msg-content">
            <div class="bubble">
              <div v-if="m.notice" class="notice">
                <span class="notice-icon">i</span>{{ m.notice }}
              </div>
              <details v-if="m.thinking" class="thinking-box" :open="m.streaming">
                <summary>{{ m.streaming ? '思考过程（正在分析）' : '查看思考过程' }}</summary>
                <div class="thinking-text">{{ m.thinking }}</div>
              </details>
              <div v-if="m.content" class="bubble-text" v-html="renderText(m.content)"></div>
              <div v-if="m.streaming && !m.content" class="thinking-bubble" style="padding:0">
                <span class="dot-loading"></span><span class="dot-loading"></span><span class="dot-loading"></span>
                <span>{{ m.status || '正在思考…' }}</span>
              </div>
            </div>
            <details v-if="m.sources && m.sources.length" class="sources" :open="m.sources.length <= 2">
              <summary>参考资料 · {{ m.sources.length }} 条</summary>
              <div class="source-list">
                <div v-for="s in m.sources" :key="s.resourceId" class="source-item">
                  <div class="source-head">
                    <strong>{{ s.title }}</strong>
                    <span v-if="s.courseName" class="source-course">{{ s.courseName }}</span>
                  </div>
                  <div class="source-snippet">{{ s.snippet }}</div>
                  <a v-if="s.url" :href="s.url" target="_blank" rel="noopener" class="src-link">{{ s.url }}</a>
                </div>
              </div>
            </details>
            <div v-if="m.role === 'assistant' && !m.local && !m.streaming" class="feedback-row">
              <button class="fb-btn" @click="feedback(i, 5)">有帮助</button>
              <button class="fb-btn" @click="feedback(i, 1)">没帮助</button>
              <span v-if="m.feedback" class="fb-done">{{ m.feedback }}</span>
            </div>
          </div>
        </div>

      </div>

      <footer class="chat-input-bar">
        <div class="input-box">
          <textarea v-model="question" rows="1" placeholder="输入问题，Enter 发送，Shift+Enter 换行"
                    @keydown.enter.exact.prevent="send" @input="autoGrow"></textarea>
          <button class="primary send-btn" @click="send" :disabled="loading || !question.trim()">发送</button>
        </div>
        <p v-if="error" class="msg">{{ error }}</p>
        <div class="input-hint">回答内容由 AI 生成，引用来源可在回答下方查看，请注意核对。</div>
      </footer>
    </section>
  </div>
</template>

<script setup>
import { nextTick, onMounted, reactive, ref, watch } from 'vue'
import http from '../api/http'

const question = ref('')
const courses = ref([])
const courseId = ref('')
const messages = ref([])
const history = ref([])
const sessionId = ref(null)
const loading = ref(false)
const error = ref('')
const bodyRef = ref(null)
const status = reactive({ resourceTotal: 0, indexedTotal: 0, provider: 'mock', llmReady: false, webSearchReady: false })

async function loadSuggestions() {
  if (!courseId.value) { suggestions.value = []; return }
  try {
    const data = await http.get('/qa/suggestions', { params: { courseId: courseId.value } })
    suggestions.value = data?.suggestions || []
  } catch (e) {
    suggestions.value = []
  }
}
watch(courseId, (val) => { if (val) loadSuggestions() })
const suggestions = ref([])

function autoGrow(e) {
  const el = e.target
  el.style.height = 'auto'
  el.style.height = Math.min(el.scrollHeight, 120) + 'px'
}

async function scrollBottom() {
  await nextTick()
  if (bodyRef.value) bodyRef.value.scrollTop = bodyRef.value.scrollHeight
}

function renderText(text) {
  let t = (text || '')
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  t = t.replace(/^#{1,3}\s*(.+)$/gm, '<strong class="md-h">$1</strong>')
  t = t.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
  t = t.replace(/`([^`]+)`/g, '<code>$1</code>')
  return t
}

async function loadStatus() {
  try { Object.assign(status, await http.get('/qa/status')) } catch (e) { /* ignore */ }
}

async function loadHistory() {
  try { history.value = await http.get('/qa/history') } catch (e) { error.value = e.message }
}

function newChat() {
  sessionId.value = null
  messages.value = []
  error.value = ''
  question.value = ''
}

function openHistory(c) {
  if (c.courseId && courses.value.some(x => x.id === c.courseId)) courseId.value = c.courseId
  sessionId.value = c.conversationId
  messages.value = c.messages.map(m => ({ role: m.role, content: m.content, thinking: '', sources: m.sources || [], streaming: false, local: true }))
  scrollBottom()
}

async function deleteHistory(c) {
  if (!window.confirm(`确定删除历史对话“${c.title || '新对话'}”吗？`)) return
  error.value = ''
  try {
    await http.delete(`/qa/history/${c.conversationId}`)
    if (sessionId.value === c.conversationId) newChat()
    await loadHistory()
  } catch (e) { error.value = e.message }
}

async function feedback(i, score) {
  try {
    await http.post('/feedback', { targetType: 'qa', targetId: sessionId.value || 'qa', score, content: '' })
    messages.value[i].feedback = '感谢反馈'
  } catch (e) { error.value = e.message }
}

async function quickAsk(q) {
  question.value = q
  await send()
}

async function send() {
  const q = question.value.trim()
  if (!q || loading.value) return
  if (!courseId.value) { error.value = '请先选择课程'; return }
  error.value = ''
  loading.value = true
  messages.value.push({ role: 'user', content: q })
  const aiIndex = messages.value.length
  messages.value.push({
    role: 'assistant', content: '', thinking: '', sources: [], notice: '',
    status: '正在连接…', streaming: true, local: false, feedback: '',
  })
  question.value = ''
  scrollBottom()
  try {
    const token = localStorage.getItem('token') || ''
    const resp = await fetch('/api/v1/qa/ask/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
      body: JSON.stringify({ courseId: courseId.value, question: q, sessionId: sessionId.value }),
    })
    if (!resp.ok) {
      let msg = '请求失败'
      try { msg = (await resp.json()).message || msg } catch (e) { /* ignore */ }
      throw new Error(msg)
    }
    const reader = resp.body.getReader()
    const decoder = new TextDecoder('utf-8')
    let buffer = ''
    const apply = (ev) => {
      const m = messages.value[aiIndex]
      if (!m) return
      if (ev.type === 'status') {
        m.status = ev.message
      } else if (ev.type === 'meta') {
        sessionId.value = ev.conversationId
        m.notice = ev.notice || ''
        m.sources = ev.sources || []
        m.knowledgeStatus = ev.knowledgeStatus
      } else if (ev.type === 'thinking') {
        m.thinking += ev.delta || ''
      } else if (ev.type === 'content') {
        m.content += ev.delta || ''
        scrollBottom()
      } else if (ev.type === 'error') {
        error.value = ev.message || 'AI 服务异常'
        m.streaming = false
        m.status = ''
      } else if (ev.type === 'done') {
        m.streaming = false
        m.status = ''
      }
    }
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      let idx
      while ((idx = buffer.indexOf('\n\n')) >= 0) {
        const block = buffer.slice(0, idx)
        buffer = buffer.slice(idx + 2)
        for (const line of block.split('\n')) {
          if (line.startsWith('data:')) {
            try { apply(JSON.parse(line.slice(5).trim())) } catch (e) { /* ignore */ }
          }
        }
      }
    }
    const m = messages.value[aiIndex]
    if (m) { m.streaming = false; if (!m.content && !error.value) m.status = '' }
    await loadHistory()
  } catch (e) {
    const m = messages.value[aiIndex]
    if (m) { m.streaming = false; m.status = '' }
    error.value = e.message
  } finally {
    loading.value = false
    scrollBottom()
  }
}

onMounted(async () => {
  try {
    courses.value = await http.get('/courses')
    if (courses.value.length) courseId.value = courses.value[0].id
  } catch (e) { error.value = e.message }
  await Promise.all([loadStatus(), loadHistory()])
})
</script>

<style scoped>
.qa-page { display: flex; gap: 16px; height: calc(100vh - 108px); min-height: 580px; }
.history-panel { width: 230px; flex-shrink: 0; background: #fff; border-radius: 12px; padding: 16px 14px; box-shadow: 0 2px 12px rgba(15, 35, 65, .07); display: flex; flex-direction: column; overflow: hidden; }
.new-chat { width: 100%; padding: 10px; margin-bottom: 14px; }
.side-title { font-size: 12px; color: #64748b; padding: 0 4px 8px; letter-spacing: .5px; }
.history-list { flex: 1; overflow-y: auto; }
.side-empty { color: #94a3b8; font-size: 13px; padding: 8px 4px; }
.history-item { display: flex; align-items: center; gap: 4px; padding: 10px 8px 10px 10px; border-radius: 9px; margin-bottom: 6px; border: 1px solid transparent; transition: background .15s; }
.history-info { flex: 1; min-width: 0; cursor: pointer; }
.history-del { border: 0; background: transparent; color: #94a3b8; cursor: pointer; font-size: 17px; line-height: 1; padding: 2px 5px; border-radius: 4px; }
.history-del:hover { color: #c0392b; background: #fdeaea; }
.history-item:hover { background: #f4f8fc; }
.history-item.active { background: #eaf3fb; border-color: #cfe1f2; }
.history-title { font-size: 13px; color: #1f2937; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.history-sub { font-size: 11px; color: #94a3b8; margin-top: 3px; }
.chat-panel { flex: 1; min-width: 0; background: #fff; border-radius: 12px; box-shadow: 0 2px 12px rgba(15, 35, 65, .07); display: flex; flex-direction: column; overflow: hidden; }
.chat-header { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 14px 22px; border-bottom: 1px solid #eef2f6; }
.chat-title-wrap { display: flex; align-items: center; gap: 12px; min-width: 0; }
.chat-avatar { width: 40px; height: 40px; border-radius: 12px; background: linear-gradient(135deg, #1f4e79, #3a7db8); color: #fff; font-weight: bold; display: flex; align-items: center; justify-content: center; font-size: 15px; flex-shrink: 0; }
.chat-header h2 { margin: 0; font-size: 19px; }
.status-line { display: flex; align-items: center; gap: 5px; font-size: 12px; color: #64748b; margin-top: 4px; flex-wrap: wrap; }
.dot { width: 7px; height: 7px; border-radius: 50%; background: #d97706; display: inline-block; }
.dot.on { background: #16a34a; }
.sep { color: #cbd5e1; }
.course-pick { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }
.pick-label { font-size: 12px; color: #64748b; white-space: nowrap; }
.course-pick select { min-width: 150px; padding: 8px 10px; border-radius: 8px; background: #f8fafc; }
.chat-body { flex: 1; overflow-y: auto; padding: 20px 24px; background: #fbfdff; }
.welcome { text-align: center; padding: 50px 12px 24px; }
.welcome-logo { width: 58px; height: 58px; line-height: 58px; border-radius: 18px; background: linear-gradient(135deg, #1f4e79, #3a7db8); color: #fff; font-weight: bold; font-size: 20px; margin: 0 auto 14px; box-shadow: 0 6px 16px rgba(31,78,121,.22); }
.welcome h3 { margin: 0 0 8px; font-size: 19px; color: #1f2937; }
.welcome p { max-width: 560px; margin: 0 auto 20px; font-size: 14px; line-height: 1.75; color: #64748b; }
.suggestions { display: grid; grid-template-columns: repeat(2, minmax(0, 220px)); gap: 10px; justify-content: center; }
.suggest { background: #fff; border: 1px solid #dbe7f2; color: #1f4e79; padding: 10px 12px; border-radius: 10px; cursor: pointer; font-size: 13px; text-align: left; transition: all .15s; }
.suggest:hover { background: #eef5fc; border-color: #9fc0dc; }
.msg-row { display: flex; gap: 10px; margin-bottom: 18px; align-items: flex-start; }
.msg-row.user { flex-direction: row-reverse; }
.msg-avatar { width: 32px; height: 32px; min-width: 32px; line-height: 32px; text-align: center; border-radius: 50%; font-size: 12px; font-weight: bold; background: #e8f1fb; color: #1f4e79; }
.msg-row.user .msg-avatar { background: #1f4e79; color: #fff; }
.msg-content { max-width: 80%; min-width: 0; }
.msg-row.user .msg-content { display: flex; flex-direction: column; align-items: flex-end; }
.bubble { border-radius: 12px; padding: 11px 14px; }
.msg-row.user .bubble { background: linear-gradient(135deg, #1f4e79, #2c6597); color: #fff; border-top-right-radius: 4px; }
.msg-row.assistant .bubble { background: #fff; border: 1px solid #e2ecf5; border-top-left-radius: 4px; box-shadow: 0 2px 8px rgba(15, 35, 65, .04); }
.bubble-text { white-space: pre-wrap; line-height: 1.75; font-size: 14px; word-break: break-word; }
.thinking-box { background: #f4f8fc; border: 1px solid #dce8f3; border-radius: 8px; padding: 7px 10px; margin-bottom: 9px; }
.thinking-box summary { cursor: pointer; font-size: 12px; color: #64748b; outline: none; font-weight: 600; }
.thinking-text { margin-top: 7px; font-size: 12px; line-height: 1.7; color: #64748b; white-space: pre-wrap; padding-left: 2px; }
.bubble-text :deep(.md-h) { display: block; margin: 8px 0 4px; font-size: 15px; }
.bubble-text :deep(code) { background: #eef4fa; color: #1f4e79; padding: 1px 5px; border-radius: 4px; font-size: 13px; }
.notice { background: #fff8e6; border: 1px solid #f0d7a0; color: #8a5a00; font-size: 12px; border-radius: 7px; padding: 7px 10px; margin-bottom: 9px; line-height: 1.5; display: flex; gap: 6px; }
.notice-icon { width: 15px; height: 15px; min-width: 15px; border-radius: 50%; background: #e0a800; color: #fff; font-size: 11px; display: inline-flex; align-items: center; justify-content: center; margin-top: 1px; }
.sources { margin-top: 8px; background: #f8fafc; border: 1px solid #e5edf5; border-radius: 9px; padding: 8px 10px; }
.sources summary { cursor: pointer; font-size: 12px; color: #1f4e79; font-weight: 600; outline: none; }
.source-list { margin-top: 8px; display: flex; flex-direction: column; gap: 6px; }
.source-item { background: #fff; border: 1px solid #e8eff6; border-radius: 7px; padding: 7px 9px; }
.source-head { display: flex; justify-content: space-between; gap: 8px; align-items: center; font-size: 12px; }
.source-head strong { color: #1f4e79; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.source-course { background: #eef4fa; color: #4a6b8a; border-radius: 8px; padding: 1px 7px; font-size: 11px; white-space: nowrap; }
.source-snippet { font-size: 12px; color: #64748b; margin-top: 4px; line-height: 1.5; }
.src-link { display: inline-block; margin-top: 4px; font-size: 12px; color: #1f4e79; word-break: break-all; }
.feedback-row { display: flex; gap: 8px; align-items: center; margin-top: 7px; }
.fb-btn { border: 1px solid #dbe7f2; background: #fff; color: #64748b; border-radius: 12px; font-size: 12px; padding: 3px 10px; cursor: pointer; }
.fb-btn:hover { background: #eef5fc; color: #1f4e79; }
.fb-done { font-size: 12px; color: #1e8449; }
.thinking-bubble { display: inline-flex; align-items: center; gap: 4px; color: #64748b; font-size: 13px; }
.dot-loading { width: 5px; height: 5px; border-radius: 50%; background: #94a3b8; animation: blink 1.2s infinite ease-in-out; }
.dot-loading:nth-child(2) { animation-delay: .2s; }
.dot-loading:nth-child(3) { animation-delay: .4s; margin-right: 4px; }
@keyframes blink { 0%, 80%, 100% { opacity: .25; } 40% { opacity: 1; } }
.chat-input-bar { border-top: 1px solid #eef2f6; padding: 12px 20px 10px; background: #fff; }
.input-box { display: flex; gap: 10px; align-items: flex-end; }
.input-box textarea { flex: 1; min-height: 44px; max-height: 120px; padding: 11px 13px; border-radius: 10px; border: 1px solid #cbd5e1; resize: none; line-height: 1.5; }
.send-btn { height: 44px; padding: 0 24px; border-radius: 10px; }
.input-hint { font-size: 11px; color: #a0aec0; margin-top: 7px; text-align: center; }
@media (max-width: 820px) {
  .qa-page { height: auto; min-height: 0; flex-direction: column; }
  .history-panel { width: 100%; max-height: 160px; }
  .chat-panel { min-height: 70vh; }
  .msg-content { max-width: 88%; }
  .chat-header { flex-wrap: wrap; }
  .suggestions { grid-template-columns: 1fr; }
}
</style>
