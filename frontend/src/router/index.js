import { createRouter, createWebHashHistory } from 'vue-router'

import Login from '../views/Login.vue'
import QA from '../views/QA.vue'
import Recommend from '../views/Recommend.vue'
import Resources from '../views/Resources.vue'
import Favorites from '../views/Favorites.vue'
import Teacher from '../views/Teacher.vue'
import Admin from '../views/Admin.vue'

const routes = [
  { path: '/login', component: Login, meta: { public: true } },
  { path: '/qa', component: QA, meta: { roles: ['student'] } },
  { path: '/recommend', component: Recommend, meta: { roles: ['student'] } },
  { path: '/recommend/path', component: Recommend, meta: { roles: ['student'] } },
  { path: '/resources', component: Resources, meta: { roles: ['student', 'teacher'] } },
  { path: '/favorites', component: Favorites, meta: { roles: ['student'] } },
  { path: '/teacher', component: Teacher, meta: { roles: ['teacher'] } },
  { path: '/teacher/students', component: () => import('../views/TeacherStudents.vue'), meta: { roles: ['teacher'] } },
  { path: '/admin', component: Admin, meta: { roles: ['admin'] } },
  { path: '/', redirect: '/login' }
]

const router = createRouter({ history: createWebHashHistory(), routes })

router.beforeEach((to) => {
  const token = localStorage.getItem('token')
  const role = localStorage.getItem('role')
  if (to.meta.public) return true
  if (!token) return '/login'
  if (to.meta.roles && !to.meta.roles.includes(role)) {
    return role === 'admin' ? '/admin' : role === 'teacher' ? '/teacher' : '/qa'
  }
  return true
})

export default router
