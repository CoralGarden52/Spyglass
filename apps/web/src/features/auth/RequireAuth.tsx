import { Navigate, Outlet, useOutletContext } from 'react-router';
import { useIdentity } from './session';
import { ContentPlaceholder } from '../../components/ContentPlaceholder';

export function RequireAuth() {
  const outletContext = useOutletContext();
  const { data, isPending, error, refetch } = useIdentity();
  if (isPending) return <ContentPlaceholder page />;
  if (error)
    return (
      <main className="route-state" role="alert">
        <h1>暂时无法连接账户服务</h1>
        <p>请检查网络或稍后重试。</p>
        <button className="outline-button" onClick={() => void refetch()}>
          重新连接
        </button>
      </main>
    );
  if (!data) return <Navigate to="/login" replace />;
  return <Outlet context={outletContext} />;
}
