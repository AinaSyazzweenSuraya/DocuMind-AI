import { Navigate, Route, Routes } from 'react-router-dom'
import AppLayout from './components/layout/AppLayout'
import Chat from './pages/Chat'
import Dashboard from './pages/Dashboard'
import DocumentDetails from './pages/DocumentDetails'
import Documents from './pages/Documents'
import ReviewCenter from './pages/ReviewCenter'

export default function App() {
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route path="/" element={<Dashboard />} />
        <Route path="/documents" element={<Documents />} />
        <Route path="/documents/:id" element={<DocumentDetails />} />
        <Route path="/review" element={<ReviewCenter />} />
        <Route path="/chat" element={<Chat />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}
