type Entry = { id: string; time: number | null; state: string; applying?: boolean };

// Both templates return the newest limit + 1 completed applications and all live ones.
// Trim only after merging, so a busy seat queue cannot displace newer access requests.
export function recentHistory(workflows: Entry[], seats: Entry[], limit: number) {
  const completed = [
    ...workflows.filter(row => !row.applying && ['complete', 'rejected', 'exception'].includes(row.state)),
    ...seats.filter(row => row.state !== 'pending'),
  ];
  completed.sort((a, b) => (b.time ?? 0) - (a.time ?? 0) || b.id.localeCompare(a.id));
  const older = new Set(completed.slice(limit));
  return {
    history: workflows.filter(row => !older.has(row)),
    seatHistory: seats.filter(row => !older.has(row)),
    historyHasMore: older.size > 0,
  };
}
