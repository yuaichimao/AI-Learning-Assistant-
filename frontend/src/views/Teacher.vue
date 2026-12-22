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
      <select v-model="category" style="width:110px">
        <option value="courseware">课件</option>
        <option value="textbook">教材</option>
        <option value="exercise">习题</option>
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
    <input ref="fileInput" type="file" class="file-input" accept=".pdf,.ppt,.pptx,.docx,.txt,.md" @change="onFile" />
    <div class="upload-area" :class="{ dragging: dragOver, 'has-file': !!file }"
         @click="openFilePicker" @dragover.prevent="onDragOver" @dragleave.prevent="onDragLeave" @drop.prevent="onDrop">
      <div class="upload-icon">＋</div>
      <div v-if="file" class="upload-text">
        <strong>{{ file.name }}</strong>
        <span class="hint">{{ formatSize(file.size) }} · 点击或拖拽可更换文件</span>
      </div>
      <div v-else class="upload-text">
        <strong>点击选择文件，或将文件拖到这里</strong>
        <span class="hint">支持 PDF、PPT/PPTX、DOCX、TXT、MD，上传后由审批与处理 Agent 提取正文并审核</span>
      </div>
    </div>
    <div class="row" style="margin-top:10px; margin-bottom:0">
      <button class="primary" :disabled="uploading" @click="upload">{{ uploading ? '上传中…' : '上传（提交审批与处理）' }}</button>
    </div>
    <p class="msg">{{ error }}</p>
    <p v-if="message" style="color:#1e8449;">{{ message }}</p>

    <h3 style="margin-top:26px;">我的上传记录</h3>
    <div v-if="!mine.length" class="hint">还没有上传记录</div>
    <div v-for="r in mine" :key="r.id" class="item">
      <div class="res-line">
        <strong>{{ r.title }}</strong>
        <span class="tag">{{ r.categoryText || ({ courseware: '课件', textbook: '教材', exercise: '习题' }[r.category] || '课件') }}</span>
        <span class="tag">{{ r.courseName }} · {{ r.chapterTitle }}</span>
        <span :class="['tag', statusClass(r.status)]">{{ statusText[r.status] || r.status }}</span>
      </div>
      <div class="hint" style="margin-top:5px">索引状态：{{ r.indexStatus }} · 知识库版本 v{{ r.kbVersion }} · {{ r.fileType.toUpperCase() }}</div>
      <div v-if="r.status === 'rejected'" class="reject-reason">未通过理由：{{ displayReason(r.auditRemark) }}</div>
      <div v-else-if="r.status === 'pending'" class="hint" style="margin-top:4px">正在等待审批与处理，通过后会自动切片写入课程 RAG 知识库。</div>
    </div>

  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import http from '../api/http'

const courses = ref([])
const courseId = ref('')
const chapters = ref([])
const title = ref('')
const chapterId = ref('')
const category = ref('courseware')
const file = ref(null)
const fileInput = ref(null)
const dragOver = ref(false)
const uploading = ref(false)
const error = ref('')
const message = ref('')
const stats = ref(null)
const mine = ref([])
const showNewCourse = ref(false)
const newCourseName = ref('')
const newCourseDesc = ref('')
const showNewChapter = ref(false)
const newChapterTitle = ref('')
const statusText = { pending: '审批与处理中', approved: '已通过', rejected: '未通过' }
function displayReason(text) { return (text || '').replace(/^AI 审批与处理：/, '') || '未填写具体理由' }

function statusClass(s) { return s === 'approved' ? 'green' : s === 'rejected' ? 'red' : 'gray' }
function openFilePicker() { fileInput.value?.click() }
function isAllowedFile(f) { return /\.(pdf|ppt|pptx|docx|txt|md)$/i.test(f?.name || '') }
function setFile(f) {
  if (!f) return
  if (!isAllowedFile(f)) {
    error.value = '仅支持 pdf、ppt、pptx、docx、txt、md 格式'
    return
  }
  file.value = f
  error.value = ''
}
function onFile(e) {
  const f = e.target.files?.[0]
  setFile(f)
}
function onDragOver() { dragOver.value = true }
function onDragLeave() { dragOver.value = false }
function onDrop(e) {
  dragOver.value = false
  const f = e.dataTransfer?.files?.[0]
  setFile(f)
}
function formatSize(size) {
  if (!size) return '0 B'
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 / 1024).toFixed(1)} MB`
}

async function onCourseChange() {
  chapterId.value = ''
  if (!courseId.value) return
  try {
    chapters.value = (await http.get(`/courses/${courseId.value}/chapters`)) || []
    if (chapters.value.length) chapterId.value = chapters.value[0].id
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

async function loadMine() {
  try {
    mine.value = await http.get('/resources/mine')
    stats.value = await http.get('/statistics/learning')
  } catch (e) { error.value = e.message }
}

async function upload() {
  error.value = ''
  message.value = ''
  if (!title.value.trim()) {
    error.value = '请输入资源标题'
    return
  }
  if (!chapterId.value) {
    error.value = '请选择课程和章节'
    return
  }
  if (!file.value) {
    error.value = '请点击上传区域选择文件，或将文件拖到这里'
    return
  }
  uploading.value = true
  const form = new FormData()
  form.append('title', title.value)
  form.append('chapterId', chapterId.value)
  form.append('category', category.value)
  form.append('file', file.value)
  try {
    const data = await http.post('/resources', form)
    message.value = `已提交：${data.title}（${data.categoryText || ({ courseware: '课件', textbook: '教材', exercise: '习题' }[category.value] || '课件')}，${statusText[data.status] || data.status}），等待审批与处理`
    title.value = ''
    file.value = null
    if (fileInput.value) fileInput.value.value = ''
    await loadMine()
  } catch (e) { error.value = e.message } finally { uploading.value = false }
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
.file-input { display: none; }
.upload-area { margin-top: 12px; border: 1.5px dashed #b9cde0; border-radius: 12px; background: #f8fbfe; padding: 22px 18px; display: flex; align-items: center; gap: 14px; cursor: pointer; transition: all .15s; }
.upload-area:hover, .upload-area.dragging { border-color: #2f6ea3; background: #eef7ff; }
.upload-area.has-file { border-style: solid; border-color: #9dc4e2; background: #f3f9ff; }
.upload-icon { width: 40px; height: 40px; border-radius: 12px; background: #e3f0fb; color: #1f4e79; font-size: 26px; line-height: 1; display: inline-flex; align-items: center; justify-content: center; flex: 0 0 auto; }
.upload-text { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.upload-text strong { font-size: 14px; color: #1f4e79; word-break: break-all; }
.res-line { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.reject-reason { margin-top: 5px; color: #b42318; font-size: 13px; line-height: 1.6; }
</style>
