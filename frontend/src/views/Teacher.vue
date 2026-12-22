<template>
  <div class="card">
    <h2>教师端</h2>
    <div class="stats" v-if="stats">
      <span class="tag green">已审核资源 {{ stats.resourceApproved }}/{{ stats.resourceTotal }}</span>
      <span class="tag">审批与处理中 {{ stats.resourcePending }}</span>
      <span class="tag gray">我的上传 {{ mine.length }} 份</span>
    </div>

    <h3>上传课程资源</h3>
    <p class="hint">一次可选择或拖拽多个文件；所属课程、资料范围（按章节/期中/期末/全课程整本）、课件/课本/习题分类和关联知识点由审批与处理 Agent 根据文件名和内容自动判断。</p>
    <input ref="fileInput" type="file" class="file-input" accept=".pdf,.ppt,.pptx,.docx,.txt,.md" multiple @change="onFile" />
    <div class="upload-area" :class="{ dragging: dragOver, 'has-file': files.length > 0 }"
         @click="openFilePicker" @dragover.prevent="onDragOver" @dragleave.prevent="onDragLeave" @drop.prevent="onDrop">
      <div class="upload-icon">＋</div>
      <div class="upload-text">
        <strong>{{ files.length ? `已选择 ${files.length} 个文件` : '点击选择文件，或将多个文件拖到这里' }}</strong>
        <span class="hint">支持 PDF、PPT/PPTX、DOCX、TXT、MD，可一次上传多个文件</span>
      </div>
    </div>
    <ul v-if="files.length" class="file-list">
      <li v-for="(f, i) in files" :key="f.name + '-' + i" class="file-item">
        <span class="file-name">{{ f.name }}</span>
        <span class="hint">{{ formatSize(f.size) }}</span>
        <button class="ghost small" @click="removeFile(i)">移除</button>
      </li>
    </ul>
    <div class="row" style="margin-top:10px; margin-bottom:0">
      <button class="primary" :disabled="uploading" @click="upload">{{ uploading ? '审批与处理 Agent 处理中…' : '上传（提交审批与处理）' }}</button>
    </div>

    <div class="row" style="margin-top:18px; margin-bottom:0">
      <button class="ghost small" @click="showNewCourse = !showNewCourse">{{ showNewCourse ? '取消' : '新增课程' }}</button>
      <button class="ghost small" @click="showNewChapter = !showNewChapter">{{ showNewChapter ? '取消' : '新增章节' }}</button>
    </div>
    <div v-if="showNewCourse" class="row">
      <input v-model="newCourseName" placeholder="课程名称" style="flex:1; min-width:200px" />
      <input v-model="newCourseDesc" placeholder="课程简介（可选）" style="flex:2; min-width:220px" />
      <button class="primary small" @click="createCourse">保存课程</button>
    </div>
    <div v-if="showNewChapter" class="row">
      <select v-model="courseId" style="width:180px" @change="onCourseChange">
        <option v-for="c in courses" :key="c.id" :value="c.id">{{ c.name }}</option>
      </select>
      <input v-model="newChapterTitle" placeholder="章节标题" style="flex:1; min-width:200px" />
      <button class="primary small" @click="createChapter">保存章节</button>
    </div>
    <p class="msg">{{ error }}</p>
    <p v-if="message" style="color:#1e8449;">{{ message }}</p>

    <h3 style="margin-top:26px;">我的上传记录</h3>
    <div v-if="!mine.length" class="hint">还没有上传记录</div>
    <div v-for="r in mine" :key="r.id" class="item">
      <div class="res-line">
        <strong>{{ r.title }}</strong>
        <span class="tag">{{ r.categoryText || ({ courseware: '课件', textbook: '课本', exercise: '习题' }[r.category] || '课件') }}</span>
        <span class="tag">{{ r.courseName }} · {{ r.chapterTitle }}</span>
        <span :class="['tag', statusClass(r.status)]">{{ statusText[r.status] || r.status }}</span>
      </div>
      <div class="hint" style="margin-top:5px">索引状态：{{ r.indexStatus }} · 知识库版本 v{{ r.kbVersion }} · {{ r.fileType.toUpperCase() }}</div>
      <div v-if="r.status === 'rejected'" class="reject-reason">未通过理由：{{ displayReason(r.auditRemark) }}</div>
      <div v-else-if="r.status === 'pending'" class="hint" style="margin-top:4px">正在等待审批与处理，通过后会自动切片写入课程 RAG 知识库。</div>
    </div>

    <h3 style="margin-top:26px;">学生学习情况</h3>
    <div class="row">
      <select v-model="overviewCourseId" style="width:200px">
        <option value="">全部课程</option>
        <option v-for="c in (overview.courses || [])" :key="c.id" :value="c.id">{{ c.name }}</option>
      </select>
      <span class="hint">查看每个学生在各课程中的知识点掌握情况；未测试默认未掌握。</span>
    </div>
    <div v-if="!overviewRows.length" class="hint">暂无学生数据</div>
    <div v-else class="overview-wrap">
      <table class="overview-table">
        <thead>
          <tr><th>学生</th><th>学号</th><th>课程</th><th>掌握进度</th><th>未掌握</th><th>不熟练</th><th>熟练</th><th>平均掌握度</th><th>最近测试</th></tr>
        </thead>
        <tbody>
          <tr v-for="row in overviewRows" :key="row.studentId + '-' + row.courseId">
            <td>{{ row.studentName }}</td>
            <td>{{ row.studentNo || '-' }}</td>
            <td>{{ row.courseName }}</td>
            <td>
              <div class="ov-progress">
                <div class="ov-bar"><div :style="{ width: row.progress + '%' }"></div></div>
                <span>{{ row.progress }}%</span>
              </div>
            </td>
            <td>{{ row.todo }}</td>
            <td>{{ row.review }}</td>
            <td>{{ row.mastered }}</td>
            <td>{{ row.avgMastery }}%</td>
            <td>{{ row.testCount ? (row.lastTestScore != null ? row.lastTestScore + ' 分' : '已测试') : '未测试' }}</td>
          </tr>
        </tbody>
      </table>
    </div>

  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import http from '../api/http'

const courses = ref([])
const courseId = ref('')
const chapters = ref([])
const files = ref([])
const fileInput = ref(null)
const dragOver = ref(false)
const uploading = ref(false)
const error = ref('')
const message = ref('')
const stats = ref(null)
const mine = ref([])
const overview = ref({ courses: [], students: [] })
const overviewCourseId = ref('')
const showNewCourse = ref(false)
const newCourseName = ref('')
const newCourseDesc = ref('')
const showNewChapter = ref(false)
const newChapterTitle = ref('')
const statusText = { pending: '审批与处理中', approved: '已通过', rejected: '未通过' }
function displayReason(text) { return (text || '').replace(/^AI 审批与处理：/, '') || '未填写具体理由' }
const overviewRows = computed(() => {
  const rows = []
  for (const s of (overview.value.students || [])) {
    for (const c of (s.courses || [])) {
      if (!c.total) continue
      if (overviewCourseId.value && c.courseId !== overviewCourseId.value) continue
      rows.push({
        studentId: s.studentId, studentName: s.studentName, studentNo: s.studentNo,
        courseId: c.courseId, courseName: c.courseName, total: c.total,
        mastered: c.mastered, review: c.review, todo: c.todo,
        avgMastery: c.avgMastery, progress: c.progress,
        testCount: c.testCount, lastTestScore: c.lastTestScore,
      })
    }
  }
  return rows
})

function statusClass(s) { return s === 'approved' ? 'green' : s === 'rejected' ? 'red' : 'gray' }
function openFilePicker() { fileInput.value?.click() }
function isAllowedFile(f) { return /\.(pdf|ppt|pptx|docx|txt|md)$/i.test(f?.name || '') }
function addFiles(list) {
  const incoming = Array.from(list || [])
  if (!incoming.length) return
  error.value = ''
  const invalid = incoming.filter(f => !isAllowedFile(f))
  if (invalid.length) {
    error.value = `已忽略不支持的文件：${invalid.map(f => f.name).join('、')}`
  }
  const valid = incoming.filter(isAllowedFile)
  const keys = new Set(files.value.map(f => `${f.name}:${f.size}`))
  for (const f of valid) {
    const key = `${f.name}:${f.size}`
    if (!keys.has(key)) {
      files.value.push(f)
      keys.add(key)
    }
  }
}
function onFile(e) {
  addFiles(e.target.files)
  e.target.value = ''
}
function onDragOver() { dragOver.value = true }
function onDragLeave() { dragOver.value = false }
function onDrop(e) {
  dragOver.value = false
  addFiles(e.dataTransfer?.files)
}
function removeFile(index) {
  files.value.splice(index, 1)
}
function formatSize(size) {
  if (!size) return '0 B'
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 / 1024).toFixed(1)} MB`
}

async function onCourseChange() {
  if (!courseId.value) return
  try {
    chapters.value = (await http.get(`/courses/${courseId.value}/chapters`)) || []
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

async function loadStudentOverview() {
  try {
    overview.value = await http.get('/statistics/students') || { courses: [], students: [] }
  } catch (e) { error.value = e.message }
}

async function upload() {
  error.value = ''
  message.value = ''
  if (!files.value.length) {
    error.value = '请点击上传区域选择文件，或将文件拖到这里'
    return
  }
  uploading.value = true
  const form = new FormData()
  for (const f of files.value) form.append('files', f)
  try {
    const data = await http.post('/resources', form)
    const items = data?.items || (data ? [data] : [])
    message.value = `已提交 ${items.length} 个文件，审批与处理 Agent 已自动判断课程、章节、资料分类和知识点，等待审批与处理`
    files.value = []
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
    await loadStudentOverview()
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
.file-list { list-style: none; margin: 10px 0 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.file-item { display: flex; align-items: center; gap: 10px; border: 1px solid #dce8f3; background: #fff; border-radius: 9px; padding: 7px 10px; }
.file-name { flex: 1; min-width: 0; font-size: 13px; color: #334155; word-break: break-all; }
.res-line { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.reject-reason { margin-top: 5px; color: #b42318; font-size: 13px; line-height: 1.6; }
.overview-wrap { overflow-x: auto; }
.overview-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.overview-table th, .overview-table td { border: 1px solid #e4edf5; padding: 8px 10px; text-align: left; white-space: nowrap; }
.overview-table th { background: #f4f8fc; color: #1f4e79; font-weight: 600; }
.ov-progress { display: flex; align-items: center; gap: 6px; min-width: 130px; }
.ov-bar { flex: 1; height: 7px; background: #e2eaf2; border-radius: 99px; overflow: hidden; }
.ov-bar > div { height: 100%; background: linear-gradient(90deg, #2f6ea3, #49a078); }
</style>
