import { useEffect, useMemo, useSyncExternalStore } from 'react';
import { identityApiRef, useApi } from '@backstage/frontend-plugin-api';
import { ssoAuthApiRef } from '@portal/plugin-app-module-keycloak';
import { refreshStats } from './services.mjs';

type Access = { subjectId: string; canReview: boolean; licenses: { operator: boolean } };
type Snapshot = { data?: Access; error?: string; refreshing: boolean; updated?: Date; historyLimit: number };
const pageSize = 20;

function session(auth: { getAccessToken(): Promise<string> }) {
  let snapshot: Snapshot = { refreshing: false, historyLimit: pageSize };
  let version = 0;
  const listeners = new Set<() => void>();
  function update(next: Snapshot) {
    snapshot = next;
    listeners.forEach(notify => notify());
  }
  async function api(path = '', body?: object) {
    const token = await auth.getAccessToken();
    const response = await fetch('/api/groups' + path, {
      method: body ? 'POST' : 'GET',
      headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
      body: body && JSON.stringify(body),
    });
    if (!response.headers.get('content-type')?.includes('application/json')) throw new Error('연결을 확인해 주세요.');
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || '잠시 후 다시 시도해 주세요.');
    return result;
  }
  async function refresh(afterWrite = false, historyLimit = snapshot.historyLimit): Promise<void> {
    if (snapshot.refreshing && !afterWrite) return;
    const current = ++version;
    update({ ...snapshot, refreshing: true });
    try {
      const data = await api('?historyLimit=' + historyLimit);
      if (version !== current) return;
      if (historyLimit > pageSize && data.subjectId !== snapshot.data?.subjectId) {
        update({ refreshing: false, historyLimit: pageSize });
        return refresh();
      }
      update({ data, refreshing: false, updated: new Date(), historyLimit });
    } catch {
      if (version === current) update({ ...snapshot, refreshing: false,
        error: '최신 상태를 불러오지 못했습니다. 새로 고침 후 다시 확인해 주세요.' });
    }
  }
  return {
    subscribe(notify: () => void) {
      listeners.add(notify);
      return () => { listeners.delete(notify); };
    },
    read: () => snapshot,
    api,
    refresh,
    refreshOverview: (afterWrite = false) => refresh(afterWrite, pageSize),
    loadMore: () => refresh(false, snapshot.historyLimit + pageSize),
  };
}

// Navigation and page share one read, scoped to the signed-in identity.
const sessions = new WeakMap<object, ReturnType<typeof session>>();

export function usePortalClient() {
  const identity = useApi(identityApiRef);
  const auth = useApi(ssoAuthApiRef);
  if (!sessions.has(identity)) sessions.set(identity, session(auth));
  return sessions.get(identity)!;
}

export function usePortal(showHistory = false) {
  const current = usePortalClient();
  const state = useSyncExternalStore(current.subscribe, current.read);
  // Only "내 신청" keeps fetching pages the employee expanded.
  const refresh = showHistory ? current.refresh : current.refreshOverview;
  useEffect(() => {
    const updated = current.read().updated;
    if (!updated || Date.now() - updated.getTime() > 10000) void refresh();
  }, [current, refresh]);
  return { ...state, refresh, api: current.api, loadMore: current.loadMore };
}

// Only visible portal pages poll. The sidebar shares their snapshot without starting another timer.
export function usePortalRefresh(data: Access | undefined, refresh: () => Promise<void>, paused = false) {
  const stats = useMemo(() => data && refreshStats(data), [data]);
  useEffect(() => {
    if (paused || !stats) return undefined;
    const sync = () => { if (!document.hidden) void refresh(); };
    const interval = setInterval(sync, stats.interval);
    document.addEventListener('visibilitychange', sync);
    return () => {
      clearInterval(interval);
      document.removeEventListener('visibilitychange', sync);
    };
  }, [paused, stats, refresh]);
  return stats;
}

export function useToolAccess() {
  const { data } = usePortal();
  return {
    operator: !!data?.licenses.operator,
    reviewer: !!data?.canReview,
  };
}
