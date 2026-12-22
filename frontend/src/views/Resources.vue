<template>
  <div class="card">
    <div class="head-row">
      <div>
        <h2>课程资料库</h2>
        <p class="hint">可查看全部课程已审核资料，支持按课程、资料分类（课件/课本/习题）和范围（按章节/期中/期末/全课程整本）筛选和关键词搜索。</p>
      </div>
      <div class="head-actions">
        <button v-if="isStudent" class="ghost small" @click="router.push('/favorites')">我的收藏</button>
        <span class="tag">共 {{ resources.length }} 份资料</span>
      </div>
    </div>

    <div class="row">
      <select v-model="courseId" style="width: 210px" @change="load">
        <option value="">全部课程</option>
        <option v-for="c in courses" :key="c.id" :value="c.id">{{ c.name }}</option>
      </select>
      <select v-model="category" style="width: 130px" @change="load">
        <option value="">全部分类</option>
        <option value="courseware">课件</option>
        <option value="textbook">课本</option>
        <option value="exercise">习题</option>
      </select>
      <select v-model="scope" style="width: 150px" @change="load">
        <option value="">全部范围</option>
        <option value="chapter">按章节</option>
        <option value="midterm">期中</option>
        <option value="final">期末</option>
        <option value="course">全课程/整本</option>
      </select>
      <input v-model="keyword" placeholder="输入标题或正文关键词" style="flex:1; min-width:200px" @keyup.enter="load" />
      <button class="primary" @click="load">搜索</button>
    </div>
    <p class="msg">{{ error }}</p>

    <div v-if="!resources.length" class="empty-box">没有找到匹配的课程资料</div>
    <div v-for="r in resources" :key="r.id" class="resource-item">
      <div class="res-main">
        <div class="res-title-row">
          <strong>{{ r.title }}</strong>
          <span class="tag">{{ r.categoryText || categoryLabel(r.category) }}</span>
          <span class="tag">{{ r.courseName }}</span>
          <span class="tag gray">{{ r.chapterTitle }}</span>
          <span class="tag gray">{{ r.fileType.toUpperCase() }}</span>
        </div>
        <div class="res-summary">{{ r.summary }}…</div>
        <div class="res-meta">知识库版本 v{{ r.kbVersion }} · {{ r.indexStatus === 'indexed' ? '已进入知识库' : '未索引' }}</div>
      </div>
      <div class="res-actions">
        <button v-if="isStudent" class="ghost small" @click="toggleFavorite(r)">{{ favIds.has(r.id) ? '已收藏' : '收藏' }}</button>
        <button class="ghost small" @click="downloadResource(r)">下载</button>
      </div>
    </div>
  </div>

</template>

<script setup>
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import http from '../api/http'

const router = useRouter()
const isStudent = (localStorage.getItem('role') || '') === 'student'

const courses = ref([])
const courseId = ref('')
const keyword = ref('')
const category = ref('')
const scope = ref('')
const resources = ref([])
const categoryNames = { courseware: '课件', textbook: '课本', exercise: '习题' }
function categoryLabel(value) { return categoryNames[value] || '课件' }
const error = ref('')
const favIds = ref(new Set())

async function load() {
  error.value = ''
  try {
    resources.value = await http.get('/resources/library', { params: { courseId: courseId.value, q: keyword.value, category: category.value, scope: scope.value } })
  } catch (e) { error.value = e.message }
}

async function loadFavorites() {
  try {
    const rows = await http.get('/favorites', { params: { targetType: 'resource' } })
    favIds.value = new Set((rows || []).map(x => x.targetId))
  } catch (e) { error.value = e.message }
}

async function toggleFavorite(r) {
  try {
    const data = await http.post('/favorites', { targetType: 'resource', targetId: r.id })
    const next = new Set(favIds.value)
    if (data.favorited) next.add(r.id); else next.delete(r.id)
    favIds.value = next
  } catch (e) { error.value = e.message }
}

async function downloadResource(r) {
  error.value = ''
  try {
    const token = localStorage.getItem('token') || ''
    const resp = await fetch(`/api/v1/resources/${r.id}/download`, {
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
    a.download = `${r.title}.${r.fileType || 'txt'}`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  } catch (e) {
    error.value = e.message
  }
}

onMounted(async () => {
  try {
    courses.value = await http.get('/courses')
    await Promise.all([load(), isStudent ? loadFavorites() : Promise.resolve()])
  } catch (e) { error.value = e.message }
})
</script>

<style scoped>
.head-row { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 8px; }
.head-actions { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }
.resource-item { display: flex; justify-content: space-between; align-items: center; gap: 16px; padding: 14px 4px; border-bottom: 1px solid #eef2f6; }
.resource-item:last-child { border-bottom: 0; }
.res-actions { display: flex; gap: 6px; flex-shrink: 0; }
.res-title-row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-bottom: 6px; }
.res-title-row strong { font-size: 15px; }
.res-summary { font-size: 13px; color: #5b6b7c; line-height: 1.5; }
.res-meta { font-size: 12px; color: #8a98a8; margin-top: 5px; }
.empty-box { text-align: center; color: #8a98a8; padding: 34px 0; }
.modal-mask { position: fixed; inset: 0; background: rgba(15, 30, 50, .45); display: flex; align-items: center; justify-content: center; z-index: 20; padding: 20px; }
.modal { width: min(760px, 94vw); max-height: 82vh; overflow-y: auto; }
.modal-head { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 10px; }
.content-box { white-space: pre-wrap; line-height: 1.8; font-size: 14px; background: #f7fafc; border: 1px solid #e4edf5; border-radius: 8px; padding: 14px 16px; margin-top: 8px; }
</style>
