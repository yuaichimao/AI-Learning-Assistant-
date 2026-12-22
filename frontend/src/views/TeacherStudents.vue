<template>
  <div class="card">
    <div class="head-row">
      <div>
        <h2>学生学习情况</h2>
        <p class="hint">查看每个学生在各课程中的知识点掌握情况；未测试知识点默认未掌握，测试评阅后自动更新。</p>
      </div>
      <span class="tag">学生 {{ (overview.students || []).length }} 人</span>
    </div>

    <div class="row" style="margin-top:12px">
      <select v-model="overviewCourseId" style="width:220px">
        <option value="">全部课程</option>
        <option v-for="c in (overview.courses || [])" :key="c.id" :value="c.id">{{ c.name }}</option>
      </select>
      <span class="hint">按学生和课程查看未掌握/不熟练/熟练数量、平均掌握度和最近测试成绩。</span>
    </div>
    <p v-if="error" class="msg">{{ error }}</p>

    <div v-if="!overviewRows.length" class="empty-box">暂无学生学习数据</div>
    <div v-else class="overview-wrap">
      <table class="overview-table">
        <thead>
          <tr>
            <th>学生</th><th>学号</th><th>课程</th><th>掌握进度</th>
            <th>未掌握</th><th>不熟练</th><th>熟练</th><th>平均掌握度</th><th>最近测试</th>
          </tr>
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

const overview = ref({ courses: [], students: [] })
const overviewCourseId = ref('')
const error = ref('')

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

async function loadStudentOverview() {
  error.value = ''
  try {
    overview.value = await http.get('/statistics/students') || { courses: [], students: [] }
  } catch (e) { error.value = e.message }
}

onMounted(loadStudentOverview)
</script>

<style scoped>
.head-row { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 8px; }
.empty-box { text-align: center; color: #8a98a8; padding: 28px 0; }
.overview-wrap { overflow-x: auto; }
.overview-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.overview-table th, .overview-table td { border: 1px solid #e4edf5; padding: 8px 10px; text-align: left; white-space: nowrap; }
.overview-table th { background: #f4f8fc; color: #1f4e79; font-weight: 600; }
.ov-progress { display: flex; align-items: center; gap: 6px; min-width: 130px; }
.ov-bar { flex: 1; height: 7px; background: #e2eaf2; border-radius: 99px; overflow: hidden; }
.ov-bar > div { height: 100%; background: linear-gradient(90deg, #2f6ea3, #49a078); }
</style>
