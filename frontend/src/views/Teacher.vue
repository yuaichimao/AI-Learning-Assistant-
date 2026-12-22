<template>
  <div class="card">
    <h2>资料上传</h2>
    <div class="stats" v-if="stats">
      <span class="tag green">已通过资源 {{ stats.resourceApproved }}/{{ stats.resourceTotal }}</span>
      <span class="tag">审批与处理中 {{ stats.resourcePending }}</span>
      <span class="tag gray">我的上传 {{ mine.length }} 份</span>
    </div>

    <h3>上传课程资源</h3>
    <p class="hint">一次可选择或拖拽多个文件；所属课程、章节、资料范围（按章节/期中/期末/全课程整本）、课件/课本/习题分类和关联知识点由审批与处理 Agent 自动判断，若属于新课程或新章节会自动创建。</p>
    <input ref="fileInput" type="file" class="file-input" accept=".pdf,.pptx,.docx,.txt,.md" multiple @change="onFile" />
    <div class="upload-area" :class="{ dragging: dragOver, 'has-file': files.length > 0 }"
         @click="openFilePicker" @dragover.prevent="onDragOver" @dragleave.prevent="onDragLeave" @drop.prevent="onDrop">
      <div class="upload-icon">＋</div>
      <div class="upload-text">
        <strong>{{ files.length ? `已选择 ${files.length} 个文件` : '点击选择文件，或将多个文件拖到这里' }}</strong>
        <span class="hint">支持 PDF、PPTX、DOCX、TXT、MD，可一次上传多个文件（旧版 .ppt 请先另存为 .pptx）</span>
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

  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import http from '../api/http'

const files = ref([])
const fileInput = ref(null)
const dragOver = ref(false)
const uploading = ref(false)
const error = ref('')
const message = ref('')
const stats = ref(null)
const mine = ref([])
const statusText = { pending: '审批与处理中', approved: '已通过', rejected: '未通过' }
function displayReason(text) { return (text || '').replace(/^AI 审批与处理：/, '') || '未填写具体理由' }


function statusClass(s) { return s === 'approved' ? 'green' : s === 'rejected' ? 'red' : 'gray' }
function openFilePicker() { fileInput.value?.click() }
function isAllowedFile(f) { return /\.(pdf|pptx|docx|txt|md)$/i.test(f?.name || '') }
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

async function loadMine() {
  try {
    mine.value = await http.get('/resources/mine')
    stats.value = await http.get('/statistics/learning')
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
    message.value = `已提交 ${items.length} 个文件，审批与处理 Agent 已自动判断课程、章节、资料分类和知识点（必要时已自动新建课程/章节），等待审批与处理`
    files.value = []
    if (fileInput.value) fileInput.value.value = ''
    await loadMine()
  } catch (e) { error.value = e.message } finally { uploading.value = false }
}

onMounted(async () => {
  await loadMine()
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
</style>
