<template>
  <div class="card">
    <h2>教师端</h2>
    <div class="stats" v-if="stats">
      <span class="tag green">已审核资源 {{ stats.resourceApproved }}/{{ stats.resourceTotal }}</span>
      <span class="tag">问答会话 {{ stats.conversationTotal }}</span>
      <span class="tag">AI 调用 {{ stats.aiCallTotal }} 次</span>
      <span class="tag gray">平均 {{ stats.aiAvgLatencyMs }} ms</span>
    </div>

    <h3>上传课程资源</h3>
    <div class="row">
      <input v-model="title" placeholder="资源标题" style="flex:2; min-width:220px" />
      <select v-model="courseId" style="width:160px" @change="onCourseChange">
        <option v-for="c in courses" :key="c.id" :value="c.id">{{ c.name }}</option>
      </select>
      <select v-model="chapterId" style="width:200px">
        <option v-for="c in chapters" :key="c.id" :value="c.id">{{ c.title }}</option>
      </select>
      <button class="ghost small" @click="showNewCourse = !showNewCourse">{{ showNewCourse ? '取消' : '新增课程' }}</button>
      <button class="ghost small" :disabled="!courseId" @click="showNewChapter = !showNewChapter">{{ showNewChapter ? '取消' : '新增章节' }}</button>
    </div>
    <div v-if="showNewCourse" class="row">
      <input v-model="newCourseName" placeholder="课程名称" style="flex:1; min-width:200px" />
      <input v-model="newCourseDesc" placeholder="课程简介（可选）" style="flex:2; min-width:220px" />
      <button class="primary small" @click="createCourse">保存课程</button>
    </div>
    <div v-if="showNewChapter" class="row">
      <input v-model="newChapterTitle" placeholder="章节标题" style="flex:1; min-width:200px" />
      <button class="primary small" @click="createChapter">保存章节</button>
    </div>
    <div class="row">
      <div class="kp-box" v-if="knowledgePoints.length">
        <span class="hint">关联知识点：</span>
        <label v-for="k in knowledgePoints" :key="k.id" class="kp-item">
          <input type="checkbox" :value="k.id" v-model="selectedKps" /> {{ k.name }}
        </label>
      </div>
    </div>
    <div class="row">
      <textarea v-model="content" rows="4" placeholder="资源正文内容（txt/md 文件也可直接上传）" style="flex:1"></textarea>
    </div>
    <div class="row">
      <input type="file" @change="onFile" accept=".pdf,.docx,.txt,.md" />
      <button class="primary" @click="upload">上传（提交审核）</button>
    </div>
    <p class="msg">{{ error }}</p>
    <p v-if="message" style="color:#1e8449;">{{ message }}</p>

    <h3 style="margin-top:26px;">我的上传记录</h3>
    <div v-if="!mine.length" class="hint">还没有上传记录</div>
    <div v-for="r in mine" :key="r.id" class="item">
      <div class="res-line">
        <strong>{{ r.title }}</strong>
        <span class="tag">{{ r.courseName }} · {{ r.chapterTitle }}</span>
        <span :class="['tag', statusClass(r.status)]">{{ statusText[r.status] || r.status }}</span>
      </div>
      <div class="hint" style="margin-top:5px">索引状态：{{ r.indexStatus }} · 知识库版本 v{{ r.kbVersion }} · {{ r.fileType.toUpperCase() }}</div>
    </div>

    <h3 style="margin-top:26px;">常见问题管理</h3>
    <div class="row">
      <input v-model="faqQuestion" placeholder="问题" style="flex:1; min-width:200px" />
      <input v-model="faqAnswer" placeholder="答案" style="flex:2; min-width:240px" />
      <button class="primary small" @click="addFaq">添加常见问题</button>
    </div>
    <div v-if="!faqs.length" class="hint">当前课程还没有常见问题</div>
    <div v-for="f in faqs" :key="f.id" class="item">
      <div class="res-line">
        <strong>{{ f.question }}</strong>
        <button class="danger small" @click="deleteFaq(f.id)">删除</button>
      </div>
      <div class="hint" style="margin-top:4px">{{ f.answer }}</div>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import http from '../api/http'

const courses = ref([])
const courseId = ref('')
const chapters = ref([])
const knowledgePoints = ref([])
const selectedKps = ref([])
const title = ref('')
const chapterId = ref('')
const content = ref('')
const file = ref(null)
const error = ref('')
const message = ref('')
const stats = ref(null)
const mine = ref([])
const faqs = ref([])
const faqQuestion = ref('')
const faqAnswer = ref('')
const showNewCourse = ref(false)
const newCourseName = ref('')
const newCourseDesc = ref('')
const showNewChapter = ref(false)
const newChapterTitle = ref('')
const statusText = { pending: '待审核', approved: '已通过', rejected: '已驳回' }

function statusClass(s) { return s === 'approved' ? 'green' : s === 'rejected' ? 'red' : 'gray' }
function onFile(e) { file.value = e.target.files[0] || null }

async function onCourseChange() {
  chapterId.value = ''
  selectedKps.value = []
  if (!courseId.value) return
  try {
    const [chs, kps] = await Promise.all([
      http.get(`/courses/${courseId.value}/chapters`),
      http.get(`/courses/${courseId.value}/knowledge-points`),
    ])
    chapters.value = chs || []
    knowledgePoints.value = kps || []
    if (chapters.value.length) chapterId.value = chapters.value[0].id
    await loadFaqs()
  } catch (e) { error.value = e.message }
}

async function createCourse() {
  error.value = ''
  message.value = ''
  if (!newCourseName.value.trim()) {
    error.value = '请输入课程名称'
    return
  }
  try {
    const c = await http.post('/courses', {
      name: newCourseName.value.trim(),
      description: newCourseDesc.value.trim(),
    })
    courses.value = await http.get('/courses')
    courseId.value = c.id
    newCourseName.value = ''
    newCourseDesc.value = ''
    showNewCourse.value = false
    message.value = `已新增课程：${c.name}`
    await onCourseChange()
  } catch (e) { error.value = e.message }
}

async function createChapter() {
  error.value = ''
  message.value = ''
  if (!courseId.value) {
    error.value = '请先选择课程'
    return
  }
  if (!newChapterTitle.value.trim()) {
    error.value = '请输入章节标题'
    return
  }
  try {
    const ch = await http.post(`/courses/${courseId.value}/chapters`, {
      courseId: courseId.value,
      title: newChapterTitle.value.trim(),
      orderNo: chapters.value.length + 1,
    })
    chapters.value = await http.get(`/courses/${courseId.value}/chapters`)
    chapterId.value = ch.id
    newChapterTitle.value = ''
    showNewChapter.value = false
    message.value = `已新增章节：${ch.title}`
  } catch (e) { error.value = e.message }
}

async function loadFaqs() {
  if (!courseId.value) return
  try { faqs.value = await http.get(`/courses/${courseId.value}/faqs`) } catch (e) { error.value = e.message }
}

async function addFaq() {
  error.value = ''
  try {
    await http.post(`/courses/${courseId.value}/faqs`, { question: faqQuestion.value, answer: faqAnswer.value })
    faqQuestion.value = ''
    faqAnswer.value = ''
    await loadFaqs()
  } catch (e) { error.value = e.message }
}

async function deleteFaq(id) {
  error.value = ''
  try {
    await http.delete(`/courses/faqs/${id}`)
    await loadFaqs()
  } catch (e) { error.value = e.message }
}

async function loadMine() {
  try {
    mine.value = await http.get('/resources/mine')
    stats.value = await http.get('/statistics/learning')
  } catch (e) { error.value = e.message }
}

async function upload() {
  error.value = ''
  message.value = ''
  const form = new FormData()
  form.append('title', title.value)
  form.append('chapterId', chapterId.value)
  form.append('knowledgePointIds', selectedKps.value.join(','))
  form.append('content', content.value)
  if (file.value) form.append('file', file.value)
  try {
    const data = await http.post('/resources', form)
    message.value = `已提交：${data.title}（${statusText[data.status] || data.status}），等待管理员审核`
    title.value = ''
    content.value = ''
    file.value = null
    await loadMine()
  } catch (e) { error.value = e.message }
}

onMounted(async () => {
  try {
    courses.value = await http.get('/courses')
    if (courses.value.length) courseId.value = courses.value[0].id
    await onCourseChange()
    await loadMine()
  } catch (e) { error.value = e.message }
})
</script>

<style scoped>
.stats { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; }
.kp-box { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.kp-item { display: flex; align-items: center; gap: 4px; font-size: 13px; color: #334155; }
.kp-item input { padding: 0; }
.res-line { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
</style>
