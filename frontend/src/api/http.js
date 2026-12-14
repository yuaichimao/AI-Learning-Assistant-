import axios from 'axios'

const http = axios.create({ baseURL: '/api/v1', timeout: 210000 })

http.interceptors.request.use((config) => {
  const token = localStorage.getItem('token')
  if (token) config.headers.Authorization = 'Bearer ' + token
  return config
})

http.interceptors.response.use(
  (res) => {
    const body = res.data
    if (body && body.code !== 200) return Promise.reject(new Error(body.message || '请求失败'))
    return body ? body.data : null
  },
  (err) => {
    const msg = err.response?.data?.message || err.message || '网络错误'
    return Promise.reject(new Error(msg))
  }
)

export default http
