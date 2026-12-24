<template>
  <div class="layout">
    <header v-if="role && route.path !== '/login'" class="topbar">
      <div class="brand">
        <span class="brand-logo">AI</span>
        <span>AI课程学习助手</span>
      </div>
      <nav>
        <router-link v-if="role === 'student'" to="/qa">AI 问答</router-link>
        <router-link v-if="role === 'student'" to="/recommend">学习画像</router-link>
        <router-link v-if="role === 'student'" to="/recommend/path">推荐学习路径</router-link>
        <router-link v-if="role !== 'admin'" to="/resources">资料库</router-link>
        <router-link v-if="role === 'student'" to="/favorites">收藏夹</router-link>
        <router-link v-if="role === 'teacher'" to="/teacher">资料上传</router-link>
        <router-link v-if="role === 'teacher'" to="/teacher/students">学生学习情况</router-link>
        <router-link v-if="role === 'admin'" to="/admin">管理端</router-link>
      </nav>
      <div class="user-chip">
        <span class="user-avatar">{{ avatarText }}</span>
        <span>{{ name }} · {{ roleText }}</span>
      </div>
      <button class="logout" @click="logout">退出</button>
    </header>
    <main class="content" :class="{ 'content-chat': role === 'student' && route.path === '/qa', 'content-auth': route.path === '/login' }">
      <router-view />
    </main>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

const router = useRouter()
const route = useRoute()
const role = ref(localStorage.getItem('role') || '')
const name = ref(localStorage.getItem('name') || '')

function refreshAuth() {
  role.value = localStorage.getItem('role') || ''
  name.value = localStorage.getItem('name') || ''
}

watch(() => route.fullPath, refreshAuth, { immediate: true })

const roleText = computed(() => ({ student: '学生', teacher: '教师', admin: '管理员' }[role.value] || ''))
const avatarText = computed(() => (name.value || roleText.value || 'U').slice(0, 1))

function logout() {
  localStorage.clear()
  refreshAuth()
  router.push('/login')
}
</script>

<style>
* { box-sizing: border-box; }
html, body, #app { height: 100%; }
body { margin: 0; font-family: "Microsoft YaHei", "PingFang SC", Arial, sans-serif; background: #f0f4f8; color: #1f2937; }
.topbar { display: flex; align-items: center; gap: 26px; padding: 0 32px; height: 62px; background: linear-gradient(90deg, #163a5c, #1f4e79); color: #fff; position: sticky; top: 0; z-index: 30; box-shadow: 0 2px 10px rgba(10, 35, 60, .18); }
.brand { display: flex; align-items: center; gap: 10px; font-size: 17px; font-weight: bold; white-space: nowrap; }
.brand-logo { width: 30px; height: 30px; border-radius: 9px; background: rgba(255,255,255,.16); display: inline-flex; align-items: center; justify-content: center; font-size: 13px; letter-spacing: .5px; }
.topbar nav { display: flex; gap: 8px; flex: 1; }
.topbar a { color: #d6e6f5; text-decoration: none; padding: 8px 14px; border-radius: 8px; font-size: 14px; transition: background .15s; }
.topbar a:hover { background: rgba(255,255,255,.1); color: #fff; }
.topbar a.router-link-active { color: #fff; font-weight: bold; background: rgba(255,255,255,.16); }
.user-chip { display: flex; align-items: center; gap: 8px; font-size: 13px; color: #e5eef8; white-space: nowrap; }
.user-avatar { width: 26px; height: 26px; border-radius: 50%; background: #fff; color: #1f4e79; font-size: 12px; font-weight: bold; display: inline-flex; align-items: center; justify-content: center; }
.topbar .logout { background: rgba(255,255,255,.92); color: #1f4e79; border: 0; padding: 7px 14px; border-radius: 8px; cursor: pointer; font-size: 13px; white-space: nowrap; }
.topbar .logout:hover { background: #fff; }
.content { max-width: 1160px; margin: 22px auto; padding: 0 18px 40px; }
.content-chat { max-width: 1280px; margin-top: 18px; }
.content-auth { max-width: none; margin: 0; padding: 0; }
.card { background: #fff; border-radius: 12px; padding: 22px 24px; box-shadow: 0 2px 12px rgba(15, 35, 65, .07); }
h2 { margin: 0 0 14px; font-size: 22px; }
h3 { font-size: 16px; margin: 18px 0 10px; }
.row { display: flex; gap: 10px; margin: 10px 0; flex-wrap: wrap; align-items: center; }
input, select, textarea { padding: 9px 10px; border: 1px solid #cbd5e1; border-radius: 6px; font-family: inherit; font-size: 14px; outline: none; background: #fff; color: #1f2937; }
input:focus, select:focus, textarea:focus { border-color: #1f4e79; box-shadow: 0 0 0 2px rgba(31, 78, 121, .12); }
textarea { resize: vertical; }
button.primary { background: #1f4e79; color: #fff; border: 0; padding: 9px 18px; border-radius: 6px; cursor: pointer; font-size: 14px; white-space: nowrap; }
button.primary:hover { background: #163a5c; }
button.primary:disabled { background: #9db2c6; cursor: not-allowed; }
button.ghost { background: #fff; color: #1f4e79; border: 1px solid #b9cde0; padding: 7px 14px; border-radius: 6px; cursor: pointer; font-size: 13px; }
button.danger { background: #fff; color: #b91c1c; border: 1px solid #f0b4b4; padding: 7px 14px; border-radius: 6px; cursor: pointer; font-size: 13px; }
button.small { padding: 5px 12px; font-size: 13px; }
.msg { color: #c0392b; margin: 8px 0 0; }
.hint { color: #8a98a8; font-size: 13px; }
.tag { display: inline-block; padding: 2px 8px; border-radius: 10px; font-size: 12px; background: #eef4fa; color: #1f4e79; }
.tag.green { background: #e8f7ee; color: #1e8449; }
.tag.warn { background: #fff4e5; color: #9a5a00; }
.tag.red { background: #fdeaea; color: #b91c1c; }
.tag.gray { background: #eef1f4; color: #64748b; }
.item { border-bottom: 1px solid #eef2f6; padding: 12px 0; }
.item:last-child { border-bottom: 0; }
@media (max-width: 760px) {
  .topbar { padding: 0 12px; gap: 10px; }
  .topbar nav { gap: 2px; }
  .topbar a { padding: 7px 9px; }
  .user-chip span:last-child { display: none; }
}
</style>
