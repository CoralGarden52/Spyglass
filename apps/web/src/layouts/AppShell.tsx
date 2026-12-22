import { Suspense, useState } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router';
import { useIdentity } from '../features/auth/session';
import { ContentPlaceholder } from '../components/ContentPlaceholder';
import {
  Activity,
  BookOpen,
  CircleUserRound,
  Compass,
  FileChartColumn,
  Files,
  Home,
  Menu,
  Plus,
  Radar,
  Settings,
  Shapes,
  X,
} from 'lucide-react';

const navigation = [
  { name: '工作台', path: '/', icon: Home },
  { name: '我的调研', path: '/research', icon: Files },
  { name: '竞品档案', path: '/competitors', icon: BookOpen },
  { name: '竞争情报', path: '/intelligence', icon: Radar },
  { name: '报告中心', path: '/reports', icon: FileChartColumn },
  { name: '技能中心', path: '/skills', icon: Shapes },
  { name: '运行追踪', path: '/runs', icon: Activity },
];

export function AppShell() {
  const [menuOpen, setMenuOpen] = useState(false);
  const { data } = useIdentity();
  const location = useLocation();
  const isSession = location.pathname.startsWith('/threads/');
  const isReport = /^\/reports\/[^/]+$/.test(location.pathname);
  const pageTitle = isSession
    ? '调研会话'
    : location.pathname === '/settings'
      ? '账户与工作空间'
      : (navigation.find((item) =>
          item.path === '/' ? location.pathname === '/' : location.pathname.startsWith(item.path),
        )?.name ?? '工作台');
  return (
    <div className={`app-shell ${isSession || isReport ? 'session-shell' : ''}`}>
      <aside className={`sidebar ${menuOpen ? 'is-open' : ''}`} aria-label="全局侧边栏">
        <Link to="/" className="brand" onClick={() => setMenuOpen(false)}>
          <Compass size={32} strokeWidth={2.4} />
          <span>Spyglass</span>
        </Link>
        <button
          className="icon-button close-menu"
          aria-label="关闭导航"
          onClick={() => setMenuOpen(false)}
        >
          <X size={20} />
        </button>
        <nav aria-label="主导航">
          {navigation.map(({ name, path, icon: Icon }) => (
            <NavLink
              to={path}
              end={path === '/'}
              className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`}
              key={name}
              onClick={() => setMenuOpen(false)}
            >
              <Icon size={19} />
              {name}
            </NavLink>
          ))}
        </nav>
        <div className="workspace">
          <div className="workspace-label">
            <CircleUserRound size={17} />
            <span title={data?.tenant.name}>我的工作空间</span>
            <span className="small-badge">个人</span>
          </div>
          <div className="profile-row">
            <span className="avatar">{data?.user.display_name.slice(0, 1)}</span>
            <div>
              <strong>{data?.user.display_name}</strong>
            </div>
            <Link
              to="/settings"
              className="icon-button"
              title="账户与工作空间"
              aria-label="账户设置"
            >
              <Settings size={19} />
            </Link>
          </div>
        </div>
      </aside>
      {menuOpen && (
        <button
          className="menu-scrim"
          aria-label="关闭导航遮罩"
          onClick={() => setMenuOpen(false)}
        />
      )}
      <div className="main-shell">
        <header className="topbar">
          <div className="flex items-center gap-3">
            <button
              className="icon-button open-menu"
              aria-label="打开导航"
              aria-expanded={menuOpen}
              onClick={() => setMenuOpen(true)}
            >
              <Menu size={20} />
            </button>
            <Shapes size={18} />
            <strong>{pageTitle}</strong>
          </div>
          {location.pathname !== '/' && (
            <div className="topbar-actions">
              <Link
                to="/"
                className="soft-button"
                onClick={() =>
                  document.querySelector<HTMLTextAreaElement>('#research-input')?.focus()
                }
              >
                <Plus size={17} />
                新建调研
              </Link>
            </div>
          )}
        </header>
        <Suspense fallback={<ContentPlaceholder page />}>
          <Outlet context={{ openNavigation: () => setMenuOpen(true) }} />
        </Suspense>
      </div>
    </div>
  );
}
