import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { DriveLayout } from './components/DriveLayout'
import { AuthProvider } from './hooks/AuthProvider'
import { useAuth } from './hooks/useAuth'
import { DrivePage } from './pages/DrivePage'
import { LoginPage } from './pages/LoginPage'
import { PublicSharePage } from './pages/PublicSharePage'
import { RegisterPage } from './pages/RegisterPage'
import { TrashPage } from './pages/TrashPage'
import { WorkspacePage } from './pages/WorkspacePage'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      refetchOnWindowFocus: false,
    },
  },
})

function ProtectedLayout() {
  const { user, isLoading } = useAuth()
  if (isLoading) {
    return <div className="full-loading"><span className="spinner" /> Loading your drive…</div>
  }
  if (!user) return <Navigate to="/login" replace />
  return <DriveLayout />
}

function HomeRedirect() {
  const { user, isLoading } = useAuth()
  if (isLoading) return <div className="full-loading"><span className="spinner" /> Loading your drive…</div>
  return <Navigate to={user ? '/drive' : '/login'} replace />
}

function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<HomeRedirect />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route path="/public/:token" element={<PublicSharePage />} />
      <Route element={<ProtectedLayout />}>
        <Route path="/drive" element={<DrivePage />} />
        <Route path="/shared" element={<DrivePage />} />
        <Route path="/starred" element={<DrivePage />} />
        <Route path="/trash" element={<TrashPage />} />
        <Route path="/workspace" element={<WorkspacePage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <AuthProvider>
          <AppRoutes />
        </AuthProvider>
      </BrowserRouter>
    </QueryClientProvider>
  )
}
