import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import './styles.css'
import { auth } from './api'
import Start from './pages/Start'
import Login from './pages/Login'
import Signup from './pages/Signup'
import Main from './pages/Main'
import My from './pages/My'
import Detect from './pages/Detect'
import Agent from './pages/Agent'

// 다크모드: 선택한 모드를 브라우저에 저장 (main F-04)
document.documentElement.dataset.theme = localStorage.getItem('wop_theme') || 'light'

const Private = ({ children }) => (auth.token ? children : <Navigate to="/login" replace />)

ReactDOM.createRoot(document.getElementById('root')).render(
  <BrowserRouter>
    <Routes>
      <Route path="/" element={auth.token ? <Navigate to="/main" /> : <Start />} />
      <Route path="/login" element={<Login />} />
      <Route path="/signup" element={<Signup />} />
      <Route path="/main" element={<Private><Main /></Private>} />
      <Route path="/my" element={<Private><My /></Private>} />
      <Route path="/detect" element={<Private><Detect /></Private>} />
      <Route path="/agent" element={<Private><Agent /></Private>} />
      <Route path="*" element={<Navigate to="/" />} />
    </Routes>
  </BrowserRouter>
)
