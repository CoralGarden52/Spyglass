import { StrictMode, Suspense } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MotionConfig } from 'framer-motion';
import { createBrowserRouter, RouterProvider } from 'react-router';
import { AppShell } from './layouts/AppShell';
import {
  Workbench,
  SkillCenter,
  SkillDetails,
  AccountSettings,
  ResearchDetail,
  ResearchProjects,
  ResearchSession,
  Competitors,
  Intelligence,
  ReportCenter,
  ReportDetail,
  RunCenter,
  RunDetail,
} from './app/LazyPages';
import { AuthPage } from './pages/AuthPage';
import { RequireAuth } from './features/auth/RequireAuth';
import { ContentPlaceholder } from './components/ContentPlaceholder';
import './styles/index.css';
import './styles/research-session.css';
import './styles/workspace-centers.css';
import './styles/research-intake.css';

const client = new QueryClient({ defaultOptions: { queries: { staleTime: 30_000 } } });
const router = createBrowserRouter([
  { path: '/login', element: <AuthPage mode="login" /> },
  { path: '/register', element: <AuthPage mode="register" /> },
  {
    path: '/',
    Component: AppShell,
    children: [
      {
        Component: RequireAuth,
        children: [
          { index: true, Component: Workbench },
          { path: 'research', Component: ResearchProjects },
          { path: 'research/:id', Component: ResearchDetail },
          { path: 'threads/:id', Component: ResearchSession },
          { path: 'settings', Component: AccountSettings },
          { path: 'skills', Component: SkillCenter },
          { path: 'skills/:id', Component: SkillDetails },
          { path: 'competitors', Component: Competitors },
          { path: 'competitors/:id', Component: Competitors },
          { path: 'intelligence', Component: Intelligence },
          { path: 'reports', Component: ReportCenter },
          { path: 'reports/:id', Component: ReportDetail },
          { path: 'runs', Component: RunCenter },
          { path: 'runs/:id', Component: RunDetail },
        ],
      },
    ],
  },
]);

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={client}>
      <MotionConfig reducedMotion="user">
        <Suspense fallback={<ContentPlaceholder page />}>
          <RouterProvider router={router} />
        </Suspense>
      </MotionConfig>
    </QueryClientProvider>
  </StrictMode>,
);
