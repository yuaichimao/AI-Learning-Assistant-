<template>
  <div class="auth-page">
    <div class="auth-shell">
      <section class="auth-intro">
        <div class="intro-brand">
          <span class="intro-logo">AI</span>
          <span>AI课程学习助手</span>
        </div>
        <h1>让课程资料<br />真正成为你的学习助手</h1>
        <p class="intro-desc">基于课程知识库的对话式问答、测验驱动的学习画像与路径推荐、智能审批与资源管理，覆盖学生、教师和管理员三种角色。</p>
        <ul class="intro-points">
          <li><span class="point-index">01</span><div><strong>课程资料问答</strong><em>对话式 Agent 优先检索所选课程资料，未命中扩大检索或联网补充，回答附引用来源。</em></div></li>
          <li><span class="point-index">02</span><div><strong>学习画像与路径推荐</strong><em>通过章节测试更新知识点掌握状态，路径推荐 Agent 按章节和先修关系生成路线图、学习计划与建议。</em></div></li>
          <li><span class="point-index">03</span><div><strong>智能审批与资源管理</strong><em>教师可一次上传多个文件，审批与处理 Agent 自动判断课程、章节、范围和分类，必要时自动新建课程章节；管理员审核资源并配置 AI 组件。</em></div></li>
        </ul>
        <div class="intro-foot">《软件系统设计与应用S》课程设计 · 潘洋熙 杨宪超 黄杰</div>
      </section>

      <section class="auth-panel">
        <div class="auth-tabs">
          <button :class="{ active: mode === 'login' }" @click="switchMode('login')">登录</button>
          <button :class="{ active: mode === 'register' }" @click="switchMode('register')">注册</button>
        </div>

        <template v-if="mode === 'login'">
          <h2>欢迎回来</h2>
          <p class="auth-sub">登录后进入对应角色的学习或管理工作台。</p>

          <label class="form-label">用户名</label>
          <div class="input-box">
            <input v-model="form.username" placeholder="请输入用户名" autocomplete="username" />
          </div>
          <label class="form-label">密码</label>
          <div class="input-box">
            <input v-model="form.password" :type="showPassword ? 'text' : 'password'" placeholder="请输入密码"
                   autocomplete="current-password" @keyup.enter="login" />
            <button type="button" class="toggle-pwd" @click="showPassword = !showPassword">{{ showPassword ? '隐藏' : '显示' }}</button>
          </div>
          <button class="primary submit-btn" @click="login" :disabled="loading">{{ loading ? '登录中…' : '登录' }}</button>

          <div class="demo-box">
            <div class="demo-title">演示账号（点击自动填入）</div>
            <div class="demo-actions">
              <button type="button" @click="fillDemo('student', 'student123')"><strong>学生</strong><span>student</span></button>
              <button type="button" @click="fillDemo('teacher', 'teacher123')"><strong>教师</strong><span>teacher</span></button>
              <button type="button" @click="fillDemo('admin', 'admin123')"><strong>管理员</strong><span>admin</span></button>
            </div>
          </div>
        </template>

        <template v-else>
          <h2>创建账号</h2>
          <p class="auth-sub">选择身份后填写基本信息，注册完成后自动登录。</p>

          <div class="role-cards">
            <button type="button" class="role-card" :class="{ active: reg.role === 'student' }" @click="reg.role = 'student'">
              <strong>学生</strong><span>提问、学习路径、资料库</span>
            </button>
            <button type="button" class="role-card" :class="{ active: reg.role === 'teacher' }" @click="reg.role = 'teacher'">
              <strong>教师</strong><span>上传资料、查看学生学习情况</span>
            </button>
          </div>

          <div class="form-grid">
            <div class="field">
              <label class="form-label">用户名 <i>*</i></label>
              <input v-model.trim="reg.username" placeholder="3 位以上，用于登录" />
            </div>
            <div class="field">
              <label class="form-label">姓名 <i>*</i></label>
              <input v-model.trim="reg.name" placeholder="请输入姓名" />
            </div>
          </div>
          <div class="form-grid">
            <div class="field">
              <label class="form-label">密码 <i>*</i></label>
              <input v-model="reg.password" type="password" placeholder="至少 6 位" />
            </div>
            <div class="field">
              <label class="form-label">确认密码 <i>*</i></label>
              <input v-model="reg.password2" type="password" placeholder="再次输入密码" @keyup.enter="register" />
            </div>
          </div>
          <div v-if="reg.role === 'student'" class="form-grid">
            <div class="field">
              <label class="form-label">学号</label>
              <input v-model.trim="reg.studentNo" placeholder="如 2025120382" />
            </div>
            <div class="field">
              <label class="form-label">专业</label>
              <input v-model.trim="reg.major" placeholder="如 软件工程" />
            </div>
          </div>
          <div v-else class="form-grid">
            <div class="field">
              <label class="form-label">工号</label>
              <input v-model.trim="reg.teacherNo" placeholder="如 T001" />
            </div>
            <div class="field">
              <label class="form-label">院系</label>
              <input v-model.trim="reg.department" placeholder="如 计算机学院" />
            </div>
          </div>

          <p class="pwd-hint">密码建议至少 6 位；请确认用户名、姓名和密码填写正确。</p>
          <button class="primary submit-btn" @click="register" :disabled="loading">{{ loading ? '注册中…' : '注册并登录' }}</button>
          <p class="auth-tip">已有账号？<button type="button" class="link-btn" @click="switchMode('login')">返回登录</button></p>
        </template>

        <p v-if="error" class="auth-error">{{ error }}</p>
      </section>
    </div>
  </div>
</template>

<script setup>
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import http from '../api/http'

const router = useRouter()
const mode = ref('login')
const loading = ref(false)
const error = ref('')
const showPassword = ref(false)
const form = reactive({ username: '', password: '' })
const reg = reactive({
  username: '', password: '', password2: '', name: '', role: 'student',
  studentNo: '', major: '', teacherNo: '', department: '',
})

function switchMode(next) {
  mode.value = next
  error.value = ''
}

function fillDemo(username, password) {
  form.username = username
  form.password = password
  error.value = ''
}

function enter(data) {
  localStorage.setItem('token', data.token)
  localStorage.setItem('role', data.user.role)
  localStorage.setItem('name', data.user.name)
  router.push(data.user.role === 'admin' ? '/admin' : data.user.role === 'teacher' ? '/teacher' : '/qa')
}

async function login() {
  error.value = ''
  if (!form.username.trim() || !form.password) {
    error.value = '请输入用户名和密码'
    return
  }
  loading.value = true
  try {
    const data = await http.post('/auth/login', { username: form.username.trim(), password: form.password })
    enter(data)
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}

async function register() {
  error.value = ''
  if (reg.username.length < 3) { error.value = '用户名至少 3 位'; return }
  if (!reg.name) { error.value = '请输入姓名'; return }
  if (reg.password.length < 6) { error.value = '密码至少 6 位'; return }
  if (reg.password !== reg.password2) { error.value = '两次输入的密码不一致'; return }
  loading.value = true
  try {
    await http.post('/auth/register', {
      username: reg.username, password: reg.password, role: reg.role, name: reg.name,
      studentNo: reg.studentNo, major: reg.major, teacherNo: reg.teacherNo, department: reg.department,
    })
    const data = await http.post('/auth/login', { username: reg.username, password: reg.password })
    enter(data)
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.auth-page { min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 28px 18px; background: radial-gradient(circle at 15% 20%, #dceaf7 0, transparent 42%), radial-gradient(circle at 85% 80%, #e2f2ea 0, transparent 38%), #f2f6fb; }
.auth-shell { width: min(1040px, 100%); display: flex; background: #fff; border-radius: 18px; overflow: hidden; box-shadow: 0 18px 50px rgba(18, 48, 80, .16); min-height: 610px; }
.auth-intro { width: 44%; padding: 38px 36px; background: linear-gradient(155deg, #174267 0%, #1f4e79 48%, #2b6b8f 100%); color: #fff; display: flex; flex-direction: column; }
.intro-brand { display: flex; align-items: center; gap: 10px; font-size: 17px; font-weight: bold; }
.intro-logo { width: 32px; height: 32px; border-radius: 9px; background: rgba(255,255,255,.18); display: inline-flex; align-items: center; justify-content: center; font-size: 13px; }
.auth-intro h1 { margin: 46px 0 14px; font-size: 28px; line-height: 1.45; font-weight: bold; }
.intro-desc { margin: 0 0 28px; font-size: 13px; line-height: 1.8; color: #d7e6f4; }
.intro-points { list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 16px; }
.intro-points li { display: flex; gap: 10px; align-items: flex-start; }
.point-index { width: 26px; height: 26px; min-width: 26px; border-radius: 50%; background: rgba(255,255,255,.16); font-size: 11px; display: inline-flex; align-items: center; justify-content: center; margin-top: 2px; }
.intro-points strong { display: block; font-size: 14px; margin-bottom: 3px; }
.intro-points em { font-style: normal; font-size: 12px; color: #c3d8eb; line-height: 1.6; }
.intro-foot { margin-top: auto; padding-top: 28px; font-size: 11px; color: #a9c3da; }
.auth-panel { flex: 1; padding: 34px 38px 28px; display: flex; flex-direction: column; }
.auth-tabs { display: flex; gap: 8px; background: #f1f5f9; border-radius: 10px; padding: 4px; margin-bottom: 22px; }
.auth-tabs button { flex: 1; padding: 9px; border: 0; background: transparent; border-radius: 8px; font-size: 14px; color: #64748b; cursor: pointer; }
.auth-tabs button.active { background: #fff; color: #1f4e79; font-weight: bold; box-shadow: 0 2px 6px rgba(15,35,65,.08); }
.auth-panel h2 { margin: 0 0 6px; font-size: 22px; }
.auth-sub { margin: 0 0 18px; font-size: 13px; color: #7b8a9b; }
.form-label { display: block; font-size: 13px; color: #475569; margin: 0 0 6px; }
.form-label i { color: #c0392b; font-style: normal; }
.input-box { position: relative; margin-bottom: 14px; }
.input-box input { width: 100%; height: 42px; padding: 0 60px 0 12px; border-radius: 8px; }
.input-box input[autocomplete="username"] { padding-right: 12px; }
.toggle-pwd { position: absolute; right: 8px; top: 50%; transform: translateY(-50%); border: 0; background: transparent; color: #64748b; font-size: 12px; cursor: pointer; padding: 4px 6px; }
.submit-btn { width: 100%; height: 42px; border-radius: 8px; font-size: 15px; margin-top: 4px; }
.demo-box { margin-top: auto; padding-top: 22px; }
.demo-title { font-size: 12px; color: #8a98a8; margin-bottom: 8px; }
.demo-actions { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
.demo-actions button { border: 1px solid #dbe7f2; background: #f9fbfd; border-radius: 8px; padding: 8px 6px; cursor: pointer; display: flex; flex-direction: column; gap: 2px; align-items: center; }
.demo-actions button:hover { border-color: #9fc0dc; background: #eef5fc; }
.demo-actions strong { font-size: 12px; color: #1f4e79; }
.demo-actions span { font-size: 11px; color: #94a3b8; }
.role-cards { display: flex; gap: 10px; margin-bottom: 14px; }
.role-card { flex: 1; border: 1px solid #dbe7f2; background: #fbfdff; border-radius: 10px; padding: 10px 12px; cursor: pointer; text-align: left; display: flex; flex-direction: column; gap: 3px; }
.role-card strong { font-size: 14px; color: #334155; }
.role-card span { font-size: 11px; color: #8a98a8; }
.role-card.active { border-color: #1f4e79; background: #eef5fc; box-shadow: 0 0 0 2px rgba(31,78,121,.08); }
.role-card.active strong { color: #1f4e79; }
.form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.field { margin-bottom: 12px; }
.field input { width: 100%; height: 40px; padding: 0 11px; border-radius: 8px; }
.pwd-hint { font-size: 11px; color: #94a3b8; margin: 2px 0 8px; }
.auth-tip { margin: 12px 0 0; font-size: 12px; color: #7b8a9b; text-align: center; }
.link-btn { border: 0; background: none; color: #1f4e79; cursor: pointer; padding: 0; font-size: 12px; }
.auth-error { margin: 12px 0 0; color: #c0392b; font-size: 13px; background: #fdf2f2; border: 1px solid #f3c7c7; border-radius: 8px; padding: 8px 10px; }
@media (max-width: 860px) {
  .auth-shell { flex-direction: column; min-height: 0; }
  .auth-intro { width: 100%; padding: 24px; }
  .auth-intro h1 { margin: 18px 0 10px; font-size: 22px; }
  .intro-points { display: none; }
  .intro-foot { padding-top: 12px; }
  .auth-panel { padding: 24px 22px; }
  .form-grid { grid-template-columns: 1fr; gap: 0; }
}
</style>
