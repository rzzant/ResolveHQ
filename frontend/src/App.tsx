import { FormEvent, useCallback, useEffect, useState } from "react";
import { ApiError, apiRequest, getToken, setToken } from "./api";
import { AuthPage } from "./components/AuthPage";
import {
  OverdueBadge,
  PriorityBadge,
  RoleBadge,
  StatusBadge,
  formatDate,
} from "./components/Badges";
import { ManageView } from "./components/ManageView";
import { TicketDetail } from "./components/TicketDetail";
import { WorkloadView } from "./components/WorkloadView";
import type {
  Category,
  TeamDetail,
  Ticket,
  TicketListResponse,
  TicketPriority,
  TicketStatus,
  User,
} from "./types";

const PAGE_SIZE = 10;

export default function App() {
  const [user, setUser] = useState<User | null>(null);
  const [booting, setBooting] = useState(true);
  const [tab, setTab] = useState<"tickets" | "workload" | "manage">("tickets");

  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<"" | TicketStatus>("");
  const [priorityFilter, setPriorityFilter] = useState<"" | TicketPriority>("");
  const [overdueFilter, setOverdueFilter] = useState<"" | "true" | "false">("");
  const [sortBy, setSortBy] = useState<"created_at" | "due_at">("created_at");
  const [sortOrder, setSortOrder] = useState<"asc" | "desc">("desc");
  const [listError, setListError] = useState<string | null>(null);

  const [categories, setCategories] = useState<Category[]>([]);
  const [team, setTeam] = useState<TeamDetail | null>(null);
  const [selectedTicketId, setSelectedTicketId] = useState<number | null>(null);

  const [showCreate, setShowCreate] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [newPriority, setNewPriority] = useState<TicketPriority>("medium");
  const [newCategoryId, setNewCategoryId] = useState("");
  const [createError, setCreateError] = useState<string | null>(null);

  useEffect(() => {
    async function restoreSession() {
      if (!getToken()) {
        setBooting(false);
        return;
      }
      try {
        const me = await apiRequest<User>("/api/v1/auth/me");
        setUser(me);
      } catch {
        setToken(null);
      } finally {
        setBooting(false);
      }
    }
    void restoreSession();
  }, []);

  const loadMetadata = useCallback(async (activeUser: User) => {
    try {
      const cats = await apiRequest<Category[]>("/api/v1/categories");
      setCategories(cats);
      if (activeUser.team_id) {
        const td = await apiRequest<TeamDetail>(
          `/api/v1/teams/${activeUser.team_id}`,
        );
        setTeam(td);
      } else {
        setTeam(null);
      }
    } catch {
      // Non-fatal; list view handles auth failures cleanly.
    }
  }, []);

  const loadTickets = useCallback(async () => {
    if (!user) return;
    setListError(null);
    const params = new URLSearchParams({
      limit: String(PAGE_SIZE),
      offset: String(offset),
      sort_by: sortBy,
      sort_order: sortOrder,
    });
    if (search.trim()) params.set("search", search.trim());
    if (statusFilter) params.set("status", statusFilter);
    if (priorityFilter) params.set("priority", priorityFilter);
    if (overdueFilter) params.set("overdue", overdueFilter);

    try {
      const data = await apiRequest<TicketListResponse>(
        `/api/v1/tickets?${params.toString()}`,
      );
      setTickets(data.items);
      setTotal(data.total);
    } catch (err) {
      setListError(
        err instanceof ApiError ? err.message : "Failed to load tickets.",
      );
    }
  }, [
    user,
    offset,
    search,
    statusFilter,
    priorityFilter,
    overdueFilter,
    sortBy,
    sortOrder,
  ]);

  useEffect(() => {
    if (!user) return;
    void loadMetadata(user);
  }, [user, loadMetadata]);

  useEffect(() => {
    if (!user || tab !== "tickets") return;
    void loadTickets();
  }, [user, tab, loadTickets]);

  async function handleCreateTicket(e: FormEvent) {
    e.preventDefault();
    setCreateError(null);
    try {
      await apiRequest<Ticket>("/api/v1/tickets", {
        method: "POST",
        body: JSON.stringify({
          title: newTitle,
          description: newDesc,
          priority: newPriority,
          category_id: newCategoryId ? Number(newCategoryId) : null,
        }),
      });
      setNewTitle("");
      setNewDesc("");
      setNewPriority("medium");
      setNewCategoryId("");
      setShowCreate(false);
      setOffset(0);
      await loadTickets();
    } catch (err) {
      setCreateError(
        err instanceof ApiError ? err.message : "Failed to create ticket.",
      );
    }
  }

  function handleLogout() {
    setToken(null);
    setUser(null);
    setSelectedTicketId(null);
    setTab("tickets");
  }

  if (booting) {
    return (
      <div className="flex min-h-screen items-center justify-center text-sm text-slate-500">
        Loading ResolveHQ...
      </div>
    );
  }

  if (!user) {
    return <AuthPage onAuthenticated={setUser} />;
  }

  const teamAgents = (team?.members ?? []).filter((m) => m.role === "agent");

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-3 sm:px-6">
          <div className="flex items-center gap-6">
            <span className="text-lg font-bold tracking-tight text-slate-900">
              ResolveHQ
            </span>
            <nav className="flex items-center gap-1 text-sm font-medium">
              <button
                type="button"
                onClick={() => setTab("tickets")}
                className={`rounded-lg px-3 py-1.5 ${
                  tab === "tickets"
                    ? "bg-slate-100 text-slate-900"
                    : "text-slate-600 hover:bg-slate-50"
                }`}
              >
                Tickets
              </button>
              {user.role !== "customer" && (
                <button
                  type="button"
                  onClick={() => setTab("workload")}
                  className={`rounded-lg px-3 py-1.5 ${
                    tab === "workload"
                      ? "bg-slate-100 text-slate-900"
                      : "text-slate-600 hover:bg-slate-50"
                  }`}
                >
                  Workload
                </button>
              )}
              {user.role === "manager" && (
                <button
                  type="button"
                  onClick={() => setTab("manage")}
                  className={`rounded-lg px-3 py-1.5 ${
                    tab === "manage"
                      ? "bg-slate-100 text-slate-900"
                      : "text-slate-600 hover:bg-slate-50"
                  }`}
                >
                  Team & Categories
                </button>
              )}
            </nav>
          </div>
          <div className="flex items-center gap-3">
            <div className="hidden items-center gap-2 sm:flex">
              <span className="text-sm font-medium text-slate-700">
                {user.full_name}
              </span>
              <RoleBadge role={user.role} />
            </div>
            <button
              type="button"
              onClick={handleLogout}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              Sign out
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-6 sm:px-6">
        {tab === "tickets" && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2">
                <input
                  type="search"
                  value={search}
                  onChange={(e) => {
                    setOffset(0);
                    setSearch(e.target.value);
                  }}
                  placeholder="Search ticket title..."
                  className="w-56 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm"
                />
                <select
                  value={statusFilter}
                  onChange={(e) => {
                    setOffset(0);
                    setStatusFilter(e.target.value as "" | TicketStatus);
                  }}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                >
                  <option value="">All statuses</option>
                  <option value="open">Open</option>
                  <option value="assigned">Assigned</option>
                  <option value="in_progress">In Progress</option>
                  <option value="resolved">Resolved</option>
                  <option value="closed">Closed</option>
                  <option value="reopened">Reopened</option>
                </select>
                <select
                  value={priorityFilter}
                  onChange={(e) => {
                    setOffset(0);
                    setPriorityFilter(e.target.value as "" | TicketPriority);
                  }}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                >
                  <option value="">All priorities</option>
                  <option value="urgent">Urgent</option>
                  <option value="high">High</option>
                  <option value="medium">Medium</option>
                  <option value="low">Low</option>
                </select>
                <select
                  value={overdueFilter}
                  onChange={(e) => {
                    setOffset(0);
                    setOverdueFilter(e.target.value as "" | "true" | "false");
                  }}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                >
                  <option value="">All SLA states</option>
                  <option value="true">Overdue only</option>
                  <option value="false">On track / Done</option>
                </select>
                <select
                  value={`${sortBy}:${sortOrder}`}
                  onChange={(e) => {
                    const [col, ord] = e.target.value.split(":") as [
                      "created_at" | "due_at",
                      "asc" | "desc",
                    ];
                    setSortBy(col);
                    setSortOrder(ord);
                  }}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                >
                  <option value="created_at:desc">Newest first</option>
                  <option value="created_at:asc">Oldest first</option>
                  <option value="due_at:asc">Soonest SLA due</option>
                </select>
              </div>
              {user.role === "customer" && (
                <button
                  type="button"
                  onClick={() => setShowCreate(true)}
                  className="rounded-lg bg-indigo-600 px-4 py-1.5 text-sm font-semibold text-white hover:bg-indigo-700"
                >
                  + New ticket
                </button>
              )}
            </div>

            {listError && (
              <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
                {listError}
              </div>
            )}

            <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="bg-slate-50 text-xs font-semibold uppercase text-slate-500">
                    <tr>
                      <th className="px-4 py-3">Ticket</th>
                      <th className="px-4 py-3">Status</th>
                      <th className="px-4 py-3">Priority</th>
                      <th className="px-4 py-3">SLA Due</th>
                      <th className="px-4 py-3">Assignee</th>
                      <th className="px-4 py-3 text-right">Ver</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200">
                    {tickets.length === 0 && (
                      <tr>
                        <td
                          colSpan={6}
                          className="px-4 py-10 text-center text-sm text-slate-500"
                        >
                          No tickets match the current view.
                        </td>
                      </tr>
                    )}
                    {tickets.map((t) => (
                      <tr
                        key={t.id}
                        onClick={() => setSelectedTicketId(t.id)}
                        className="cursor-pointer hover:bg-indigo-50/50"
                      >
                        <td className="px-4 py-3">
                          <div className="flex items-center gap-2">
                            <span className="font-mono text-xs text-slate-400">
                              #{t.id}
                            </span>
                            <span className="font-medium text-slate-900">
                              {t.title}
                            </span>
                            {!t.team && (
                              <span className="rounded bg-slate-200 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-slate-700">
                                Intake
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="px-4 py-3">
                          <StatusBadge status={t.status} />
                        </td>
                        <td className="px-4 py-3">
                          <PriorityBadge priority={t.priority} />
                        </td>
                        <td className="px-4 py-3 text-xs">
                          <div className="flex items-center gap-1.5">
                            <span
                              className={
                                t.is_overdue
                                  ? "font-semibold text-red-700"
                                  : "text-slate-600"
                              }
                            >
                              {formatDate(t.due_at)}
                            </span>
                            {t.is_overdue && <OverdueBadge />}
                          </div>
                        </td>
                        <td className="px-4 py-3 text-xs text-slate-600">
                          {t.assigned_to?.full_name ?? "Unassigned"}
                        </td>
                        <td className="px-4 py-3 text-right font-mono text-xs text-slate-500">
                          v{t.version}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="flex items-center justify-between border-t border-slate-200 px-4 py-3 text-xs text-slate-600">
                <span>
                  {total === 0
                    ? "0 tickets"
                    : `Showing ${offset + 1}–${Math.min(offset + PAGE_SIZE, total)} of ${total}`}
                </span>
                <div className="flex gap-2">
                  <button
                    type="button"
                    disabled={offset === 0}
                    onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                    className="rounded border border-slate-300 px-2.5 py-1 font-medium disabled:opacity-40"
                  >
                    Previous
                  </button>
                  <button
                    type="button"
                    disabled={offset + PAGE_SIZE >= total}
                    onClick={() => setOffset(offset + PAGE_SIZE)}
                    className="rounded border border-slate-300 px-2.5 py-1 font-medium disabled:opacity-40"
                  >
                    Next
                  </button>
                </div>
              </div>
            </div>
          </div>
        )}

        {tab === "workload" && user.role !== "customer" && (
          <WorkloadView currentUser={user} />
        )}

        {tab === "manage" && user.role === "manager" && (
          <ManageView
            currentUser={user}
            team={team}
            categories={categories}
            onRefresh={() => void loadMetadata(user)}
          />
        )}
      </main>

      {selectedTicketId !== null && (
        <TicketDetail
          ticketId={selectedTicketId}
          currentUser={user}
          categories={categories}
          teamAgents={teamAgents}
          onClose={() => setSelectedTicketId(null)}
          onChanged={() => void loadTickets()}
        />
      )}

      {showCreate && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
          <div className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-xl">
            <h2 className="text-lg font-semibold text-slate-900">
              Create support ticket
            </h2>
            {createError && (
              <div className="mt-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
                {createError}
              </div>
            )}
            <form onSubmit={handleCreateTicket} className="mt-4 space-y-3">
              <input
                type="text"
                required
                minLength={3}
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
                placeholder="Short summary"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
              <textarea
                required
                minLength={5}
                rows={4}
                value={newDesc}
                onChange={(e) => setNewDesc(e.target.value)}
                placeholder="Describe what happened..."
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
              <div className="grid grid-cols-2 gap-3">
                <select
                  value={newPriority}
                  onChange={(e) =>
                    setNewPriority(e.target.value as TicketPriority)
                  }
                  className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                >
                  <option value="low">Low (72h SLA)</option>
                  <option value="medium">Medium (24h SLA)</option>
                  <option value="high">High (8h SLA)</option>
                  <option value="urgent">Urgent (4h SLA)</option>
                </select>
                <select
                  value={newCategoryId}
                  onChange={(e) => setNewCategoryId(e.target.value)}
                  className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                >
                  <option value="">No category</option>
                  {categories.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowCreate(false)}
                  className="rounded-lg border border-slate-300 px-4 py-1.5 text-sm font-medium text-slate-700"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="rounded-lg bg-indigo-600 px-4 py-1.5 text-sm font-semibold text-white hover:bg-indigo-700"
                >
                  Submit ticket
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
