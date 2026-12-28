import { useEffect, useState } from "react";
import { ApiError, apiRequest } from "../api";
import type { AgentWorkload, TeamWorkload, User } from "../types";

export function WorkloadView({ currentUser }: { currentUser: User }) {
  const [items, setItems] = useState<AgentWorkload[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    async function load() {
      setLoading(true);
      setError(null);
      try {
        if (currentUser.role === "manager") {
          const data = await apiRequest<TeamWorkload>("/api/v1/reports/workload");
          setItems(data.items);
        } else {
          const data = await apiRequest<AgentWorkload>(
            `/api/v1/reports/workload/${currentUser.id}`,
          );
          setItems([data]);
        }
      } catch (err) {
        setError(
          err instanceof ApiError ? err.message : "Failed to load workload.",
        );
      } finally {
        setLoading(false);
      }
    }
    void load();
  }, [currentUser]);

  if (loading) return <p className="text-sm text-slate-500">Loading workload...</p>;
  if (error) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700">
        {error}
      </div>
    );
  }

  return (
    <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="border-b border-slate-200 px-5 py-4">
        <h2 className="text-base font-semibold text-slate-900">
          {currentUser.role === "manager" ? "Team Workload" : "My Workload"}
        </h2>
        <p className="text-xs text-slate-500">
          Live SQL counts excluding archived tickets (cached in Redis, 60s TTL).
        </p>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-50 text-xs font-semibold uppercase text-slate-500">
            <tr>
              <th className="px-5 py-3">Agent</th>
              <th className="px-4 py-3 text-right">Open / Reopened</th>
              <th className="px-4 py-3 text-right">Assigned</th>
              <th className="px-4 py-3 text-right">In Progress</th>
              <th className="px-4 py-3 text-right">Resolved</th>
              <th className="px-5 py-3 text-right">Total Active</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200">
            {items.length === 0 && (
              <tr>
                <td
                  colSpan={6}
                  className="px-5 py-6 text-center text-sm text-slate-500"
                >
                  No active agents found in your team.
                </td>
              </tr>
            )}
            {items.map((row) => (
              <tr key={row.agent_id} className="hover:bg-slate-50">
                <td className="px-5 py-3 font-medium text-slate-900">
                  {row.agent_name}{" "}
                  <span className="text-xs font-normal text-slate-400">
                    #{row.agent_id}
                  </span>
                </td>
                <td className="px-4 py-3 text-right">{row.open_count}</td>
                <td className="px-4 py-3 text-right">{row.assigned_count}</td>
                <td className="px-4 py-3 text-right">{row.in_progress_count}</td>
                <td className="px-4 py-3 text-right">{row.resolved_count}</td>
                <td className="px-5 py-3 text-right font-semibold text-indigo-700">
                  {row.total_active_count}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
