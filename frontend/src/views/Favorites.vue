<template>
  <div class="favorites-page">
    <div class="card">
      <div class="head-row">
        <div>
          <h2>我的收藏夹</h2>
          <p class="hint">集中查看收藏的课程资料，可取消收藏或直接下载资料。</p>
        </div>
        <span class="tag">资料 {{ resources.length }} 份</span>
      </div>
      <p class="msg">{{ error }}</p>

      <div v-if="!resources.length" class="empty-box">还没有收藏资料，去资料库点击“收藏”试试</div>
      <div v-for="r in resources" :key="r.targetId" class="item-row">
        <div class="item-main">
          <div class="title-row">
            <strong>{{ r.title }}</strong>
            <span class="tag">{{ r.categoryText || ({ courseware: '课件', textbook: '课本', exercise: '习题' }[r.category] || '课件') }}</span>
            <span class="tag">{{ r.courseName }}</span>
            <span class="tag gray">{{ r.chapterTitle }}</span>
            <span class="tag gray">{{ (r.fileType || 'txt').toUpperCase() }}</span>
          </div>
          <div class="summary">{{ r.summary }}…</div>
        </div>
        <div class="actions">
          <button class="ghost small" @click="cancelFavorite(r)">取消收藏</button>
          <button class="ghost small" @click="downloadResource(r)">下载</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import http from '../api/http'

const resources = ref([])
const error = ref('')

async function load() {
  error.value = ''
  try {
    resources.value = (await http.get('/favorites', { params: { targetType: 'resource' } })) || []
  } catch (e) { error.value = e.message }
}

async function cancelFavorite(item) {
  error.value = ''
  try {
    await http.post('/favorites', { targetType: 'resource', targetId: item.targetId })
    await load()
  } catch (e) { error.value = e.message }
}

async function downloadResource(r) {
  error.value = ''
  try {
    const token = localStorage.getItem('token') || ''
    const resp = await fetch(`/api/v1/resources/${r.id || r.targetId}/download`, {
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
  } catch (e) { error.value = e.message }
}

onMounted(load)
</script>

<style scoped>
.head-row { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 8px; }
.item-row { display: flex; justify-content: space-between; align-items: center; gap: 16px; padding: 14px 4px; border-bottom: 1px solid #eef2f6; }
.item-row:last-child { border-bottom: 0; }
.item-main { min-width: 0; }
.title-row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-bottom: 6px; }
.summary { font-size: 13px; color: #5b6b7c; line-height: 1.5; }
.actions { display: flex; gap: 6px; flex-shrink: 0; }
.empty-box { text-align: center; color: #8a98a8; padding: 24px 0; font-size: 13px; }
</style>
