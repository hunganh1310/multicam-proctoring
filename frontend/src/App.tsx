import { useEffect, useState } from 'react'
import { Link, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { getSession, onSebRequired, setSession } from './lib/api'
import { candidateSession } from './lib/candidateSession'
import SebRequired from './pages/candidate/SebRequired'
import Login from './pages/Login'
import Register from './pages/Register'
import CandidateHome from './pages/candidate/Home'
import PreCheck from './pages/candidate/PreCheck'
import ExamRoom from './pages/candidate/ExamRoom'
import PhoneCam from './pages/phone/PhoneCam'
import ProctorHome from './pages/proctor/Home'
import ExamEdit from './pages/proctor/ExamEdit'
import Candidates from './pages/proctor/Candidates'
import Monitor from './pages/proctor/Monitor'
import AttemptView from './pages/proctor/AttemptView'

function Guard({ role, children }: { role: 'candidate' | 'proctor'; children: JSX.Element }) {
  const s = getSession()
  if (!s) return <Navigate to="/login" replace />
  if (s.user.role !== role) return <Navigate to={s.user.role === 'proctor' ? '/proctor' : '/candidate'} replace />
  return children
}

/** `locked`: thí sinh đang làm bài. Ẩn link và nút đăng xuất để không bấm nhầm mà rời bài thi. */
function TopBar({ locked }: { locked: boolean }) {
  const s = getSession()
  const nav = useNavigate()
  const loc = useLocation()
  if (!s) return null
  const onCandidates = loc.pathname.startsWith('/proctor/candidates')
  return (
    <header className="topbar">
      {locked ? <span className="brand" translate="no">ProctorCam</span>
        : <Link to={s.user.role === 'proctor' ? '/proctor' : '/candidate'} className="brand" translate="no">ProctorCam</Link>}
      {s.user.role === 'proctor' && (
        <nav aria-label="Trang giám thị">
          <Link to="/proctor" className={onCandidates ? undefined : 'active'} aria-current={onCandidates ? undefined : 'page'}>Ca thi</Link>
          <Link to="/proctor/candidates" className={onCandidates ? 'active' : undefined} aria-current={onCandidates ? 'page' : undefined}>Thí sinh</Link>
        </nav>
      )}
      <span className="muted user">{s.user.full_name || s.user.username} · {s.user.role === 'proctor' ? 'Giám thị' : 'Thí sinh'}</span>
      {!locked && <button className="ghost small" onClick={() => { setSession(null); nav('/login') }}>Đăng xuất</button>}
    </header>
  )
}

export default function App() {
  const nav = useNavigate()
  const loc = useLocation()
  const [sebNeeded, setSebNeeded] = useState(false)
  const [examActive, setExamActive] = useState(false)
  useEffect(() => onSebRequired(() => { candidateSession.stop(); setSebNeeded(true) }), [])
  // Rời trang lượt thi (vd đăng xuất, về danh sách) thì ẩn trang hướng dẫn SEB
  useEffect(() => { if (!loc.pathname.startsWith('/candidate')) setSebNeeded(false) }, [loc.pathname])
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />
      <Route path="/phone/:attemptId" element={<PhoneCam />} />
      <Route path="*" element={
        <>
          {/* Chuyển focus bằng mã, không đổi URL (SEB tính khoá theo URL trang) */}
          <a className="skip" href="#main" onClick={(e) => { e.preventDefault(); document.getElementById('main')?.focus() }}>Tới nội dung chính</a>
          <TopBar locked={examActive} />
          <main id="main" tabIndex={-1} className="container">
            {sebNeeded ? <SebRequired onBack={() => { setSebNeeded(false); nav('/candidate') }} /> : (
            <Routes>
              <Route path="/candidate" element={<Guard role="candidate"><CandidateHome /></Guard>} />
              <Route path="/candidate/attempt/:id/check" element={<Guard role="candidate"><PreCheck /></Guard>} />
              <Route path="/candidate/attempt/:id/exam" element={<Guard role="candidate"><ExamRoom onActive={setExamActive} /></Guard>} />
              <Route path="/proctor" element={<Guard role="proctor"><ProctorHome /></Guard>} />
              <Route path="/proctor/candidates" element={<Guard role="proctor"><Candidates /></Guard>} />
              <Route path="/proctor/exam/:id" element={<Guard role="proctor"><ExamEdit /></Guard>} />
              <Route path="/proctor/exam/:id/monitor" element={<Guard role="proctor"><Monitor /></Guard>} />
              <Route path="/proctor/attempt/:id" element={<Guard role="proctor"><AttemptView /></Guard>} />
              <Route path="*" element={<Navigate to={getSession()?.user.role === 'proctor' ? '/proctor' : getSession() ? '/candidate' : '/login'} replace />} />
            </Routes>
            )}
          </main>
        </>
      } />
    </Routes>
  )
}
