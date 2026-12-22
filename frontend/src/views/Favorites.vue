<template>
  <div class="favorites-page">
    <div class="card">
      <div class="head-row">
        <div>
          <h2>我的收藏夹</h2>
          <p class="hint">集中查看收藏的课程资料和学习路径，可取消收藏或直接下载资料。</p>
        </div>
        <span class="tag">资料 {{ resources.length }} 份 · 路径 {{ paths.length }} 条</span>
      </div>
      <p class="msg">{{ error }}</p>

      <h3>收藏的资料</h3>
      <div v-if="!resources.length" class="empty-box">还没有收藏资料，去资料库点击“收藏”试试</div>
      <div v-for="r in resources" :key="r.targetId" class="item-row">
        <div class="item-main">
          <div class="title-row">
            <strong>{{ r.title }}</strong>
            <span class="tag">{{ r.courseName }}</span>
            <span class="tag gray">{{ r.chapterTitle }}</span>
            <span class="tag green">{{ (r.fileType || 'txt').toUpperCase() }}</span>
          </div>
          <div class="summary">{{ r.summary }}…</div>
        </div>
        <div class="actions">
          <button class="ghost small" @click="cancelFavorite(r, 'resource')">取消收藏</button>
          <button class="ghost small" @click="downloadResource(r)">下载</button>
        </div>
      </div>

      <h3 style="margin-top:26px">收藏的学习路径</h3>
      <div v-if="!paths.length" class="empty-box">还没有收藏学习路径，去学习路径页面点击“收藏路径”试试</div>
      <div v-for="p in paths" :key="p.targetId" class="path-card">
        <div class="path-main">
          <div class="title-row">
            <strong>{{ p.courseName }}</strong>
            <span class="tag gray">{{ statusText[p.status] || p.status }}</span>
            <span class="tag">{{ p.stepCount }} 个步骤</span>
          </div>
          <div class="summary">学习目标：{{ p.goal || '按课程先修顺序学习' }}</div>
          <div v-if="p.advice" class="advice">{{ p.advice }}</div>
        </div>
        <div class="actions">
          <button class="ghost small" @click="goRecommend">查看学习路径</button>
          <button class="danger small" @click="cancelFavorite(p, 'path')">取消收藏</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import http from '../api/http'

const router = useRouter()
const resources = ref([])
const paths = ref([])
const error = ref('')
const statusText = { draft: '草稿', generating: '生成中', generated: '已生成', favorited: '已收藏', adopted: '已采纳', abandoned: '已废弃' }

async function load() {
  error.value = ''
  try {
    const [resList, pathList] = await Promise.all([
      http.get('/favorites', { params: { targetType: 'resource' } }),
      http.get('/favorites', { params: { targetType: 'path' } }),
    ])
    resources.value = resList || []
    paths.value = pathList || []
  } catch (e) { error.value = e.message }
}

async function cancelFavorite(item, targetType) {
  error.value = ''
  try {
    await http.post('/favorites', { targetType, targetId: item.targetId })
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

function goRecommend() {
  router.push('/recommend')
}

onMounted(load)
</script>

<style scoped>
.head-row { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 8px; }
.item-row, .path-card { display: flex; justify-content: space-between; align-items: center; gap: 16px; padding: 14px 4px; border-bottom: 1px solid #eef2f6; }
.item-row:last-child, .path-card:last-child { border-bottom: 0; }
.item-main, .path-main { min-width: 0; }
.title-row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-bottom: 6px; }
.summary { font-size: 13px; color: #5b6b7c; line-height: 1.5; }
.advice { font-size: 12px; color: #64748b; margin-top: 5px; line-height: 1.6; }
.actions { display: flex; gap: 6px; flex-shrink: 0; }
.empty-box { text-align: center; color: #8a98a8; padding: 24px 0; font-size: 13px; }
</style>
