import { FormEvent, useEffect, useState } from "react";
import { ApiError, apiRequest } from "../api";
import type {
  Category,
  Comment,
  CommentListResponse,
  Ticket,
  TicketHistory,
  TicketPriority,
  TicketStatus,
  User,
  UserPublic,
} from "../types";
import {
  OverdueBadge,
  PriorityBadge,
  StatusBadge,
  formatDate,
} from "./Badges";

interface TicketDetailProps {
  ticketId: number;
  currentUser: User;
  categories: Category[];
  teamAgents: UserPublic[];
  onClose: () => void;
  onChanged: () => void;
}

export function TicketDetail({
  ticketId,
  currentUser,
  categories,
  teamAgents,
  onClose,
  onChanged,
}: TicketDetailProps) {
  const [ticket, setTicket] = useState<Ticket | null>(null);
  const [comments, setComments] = useState<Comment[]>([]);
  const [history, setHistory] = useState<TicketHistory[]>([]);
  const [commentBody, setCommentBody] = useState("");
  const [assignAgentId, setAssignAgentId] = useState("");
  const [editTitle, setEditTitle] = useState("");
  const [editDesc, setEditDesc] = useState("");
  const [editPriority, setEditPriority] = useState<TicketPriority>("medium");
  const [editCategoryId, setEditCategoryId] = useState<string>("");
  const [error, setError] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);

  async function loadAll() {
    setLoading(true);
    setError(null);
    setConflict(false);
    try {
      const [t, c, h] = await Promise.all([
        apiRequest<Ticket>(`/api/v1/tickets/${ticketId}`),
        apiRequest<CommentListResponse>(
          `/api/v1/tickets/${ticketId}/comments?limit=100`,
        ),
        apiRequest<TicketHistory[]>(`/api/v1/tickets/${ticketId}/history`),
      ]);
      setTicket(t);
      setComments(c.items);
      setHistory(h);
      setEditTitle(t.title);
      setEditDesc(t.description);
      setEditPriority(t.priority);
      setEditCategoryId(t.category ? String(t.category.id) : "");
      setAssignAgentId(t.assigned_to ? String(t.assigned_to.id) : "");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load ticket.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadAll();
  }, [ticketId]);

  async function runUpdate(payload: Record<string, unknown>) {
    if (!ticket) return;
    setError(null);
    setConflict(false);
    setSubmitting(true);
    try {
      await apiRequest<Ticket>(`/api/v1/tickets/${ticket.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          expected_version: ticket.version,
          ...payload,
        }),
      });
      await loadAll();
      onChanged();
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 409) setConflict(true);
        setError(err.message);
      } else {
        setError("Update failed.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  async function handleAssign(e: FormEvent) {
    e.preventDefault();
    if (!ticket || !assignAgentId) return;
    setError(null);
    setConflict(false);
    setSubmitting(true);
    try {
      await apiRequest<Ticket>(`/api/v1/tickets/${ticket.id}/assign`, {
        method: "PATCH",
        body: JSON.stringify({
          agent_id: Number(assignAgentId),
          expected_version: ticket.version,
        }),
      });
      await loadAll();
      onChanged();
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 409) setConflict(true);
        setError(err.message);
      } else {
        setError("Assignment failed.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  async function handleComment(e: FormEvent) {
    e.preventDefault();
    if (!ticket || !commentBody.trim()) return;
    setError(null);
    setSubmitting(true);
    try {
      await apiRequest<Comment>(`/api/v1/tickets/${ticket.id}/comments`, {
        method: "POST",
        body: JSON.stringify({ body: commentBody }),
      });
      setCommentBody("");
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Comment failed.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleArchive() {
    if (!ticket) return;
    setError(null);
    setSubmitting(true);
    try {
      await apiRequest<void>(`/api/v1/tickets/${ticket.id}`, {
        method: "DELETE",
      });
      onChanged();
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Archive failed.");
      setSubmitting(false);
    }
  }

  function allowedStatusButtons(t: Ticket): TicketStatus[] {
    const role = currentUser.role;
    if (t.status === "assigned" && (role === "agent" || role === "manager")) {
      return ["in_progress"];
    }
    if (t.status === "in_progress" && (role === "agent" || role === "manager")) {
      return ["resolved"];
    }
    if (t.status === "resolved") {
      if (role === "manager") return ["closed", "reopened"];
      if (role === "customer") return ["reopened"];
    }
    if (t.status === "closed" && (role === "customer" || role === "manager")) {
      return ["reopened"];
    }
    return [];
  }

  const canEditDetails =
    ticket !== null &&
    (currentUser.role === "manager" ||
      currentUser.role === "agent" ||
      (currentUser.role === "customer" && ticket.status === "open"));

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/40">
      <div className="flex h-full w-full max-w-2xl flex-col bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
          <div className="flex items-center gap-2">
            <span className="text-sm font-semibold text-slate-500">
              #{ticketId}
            </span>
            {ticket && <StatusBadge status={ticket.status} />}
            {ticket && <PriorityBadge priority={ticket.priority} />}
            {ticket?.is_overdue && <OverdueBadge />}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg px-2.5 py-1 text-sm text-slate-600 hover:bg-slate-100"
          >
            Close
          </button>
        </div>

        <div className="flex-1 overflow-y-auto px-6 py-5 space-y-6">
          {loading && <p className="text-sm text-slate-500">Loading ticket...</p>}

          {error && (
            <div className="flex items-center justify-between rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
              <span>{error}</span>
              {conflict && (
                <button
                  type="button"
                  onClick={() => void loadAll()}
                  className="ml-3 rounded bg-red-700 px-2.5 py-1 text-xs font-semibold text-white hover:bg-red-800"
                >
                  Refresh
                </button>
              )}
            </div>
          )}

          {ticket && (
            <>
              <div>
                <h2 className="text-xl font-semibold text-slate-900">
                  {ticket.title}
                </h2>
                <p className="mt-2 whitespace-pre-wrap text-sm text-slate-700">
                  {ticket.description}
                </p>
                <dl className="mt-4 grid grid-cols-2 gap-3 rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs sm:grid-cols-3">
                  <div>
                    <dt className="text-slate-500">Creator</dt>
                    <dd className="font-medium text-slate-800">
                      {ticket.created_by.full_name}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Assigned Agent</dt>
                    <dd className="font-medium text-slate-800">
                      {ticket.assigned_to?.full_name ?? "Unassigned"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Team</dt>
                    <dd className="font-medium text-slate-800">
                      {ticket.team?.name ?? "Intake queue"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Category</dt>
                    <dd className="font-medium text-slate-800">
                      {ticket.category?.name ?? "None"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">SLA Due</dt>
                    <dd
                      className={`font-medium ${
                        ticket.is_overdue ? "text-red-700" : "text-slate-800"
                      }`}
                    >
                      {formatDate(ticket.due_at)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Version</dt>
                    <dd className="font-mono font-medium text-slate-800">
                      v{ticket.version}
                    </dd>
                  </div>
                </dl>
              </div>

              {allowedStatusButtons(ticket).length > 0 && (
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-medium text-slate-500">
                    Transition:
                  </span>
                  {allowedStatusButtons(ticket).map((nextStatus) => (
                    <button
                      key={nextStatus}
                      type="button"
                      disabled={submitting}
                      onClick={() => void runUpdate({ status: nextStatus })}
                      className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold capitalize text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
                    >
                      Move to {nextStatus.replace("_", " ")}
                    </button>
                  ))}
                </div>
              )}

              {currentUser.role === "manager" &&
                ["open", "assigned", "reopened"].includes(ticket.status) && (
                  <form
                    onSubmit={handleAssign}
                    className="flex flex-wrap items-end gap-2 rounded-xl border border-slate-200 p-3"
                  >
                    <div className="flex-1 min-w-[180px]">
                      <label className="mb-1 block text-xs font-medium text-slate-600">
                        Assign / Reassign Agent
                      </label>
                      <select
                        value={assignAgentId}
                        onChange={(e) => setAssignAgentId(e.target.value)}
                        required
                        className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-sm"
                      >
                        <option value="">Select agent...</option>
                        {teamAgents.map((a) => (
                          <option key={a.id} value={a.id}>
                            {a.full_name} (#{a.id})
                          </option>
                        ))}
                      </select>
                    </div>
                    <button
                      type="submit"
                      disabled={submitting || !assignAgentId}
                      className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
                    >
                      Assign
                    </button>
                  </form>
                )}

              {canEditDetails && (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    void runUpdate({
                      title: editTitle,
                      description: editDesc,
                      priority: editPriority,
                      category_id: editCategoryId
                        ? Number(editCategoryId)
                        : null,
                    });
                  }}
                  className="space-y-3 rounded-xl border border-slate-200 p-4"
                >
                  <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                    Update Ticket (expected v{ticket.version})
                  </p>
                  <input
                    type="text"
                    value={editTitle}
                    onChange={(e) => setEditTitle(e.target.value)}
                    minLength={3}
                    required
                    className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
                  />
                  <textarea
                    value={editDesc}
                    onChange={(e) => setEditDesc(e.target.value)}
                    rows={2}
                    minLength={5}
                    required
                    className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
                  />
                  <div className="flex flex-wrap gap-3">
                    <select
                      value={editPriority}
                      onChange={(e) =>
                        setEditPriority(e.target.value as TicketPriority)
                      }
                      className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-sm"
                    >
                      <option value="low">Low (72h SLA)</option>
                      <option value="medium">Medium (24h SLA)</option>
                      <option value="high">High (8h SLA)</option>
                      <option value="urgent">Urgent (4h SLA)</option>
                    </select>
                    <select
                      value={editCategoryId}
                      onChange={(e) => setEditCategoryId(e.target.value)}
                      className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-sm"
                    >
                      <option value="">No category</option>
                      {categories.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.name}
                        </option>
                      ))}
                    </select>
                    <button
                      type="submit"
                      disabled={submitting}
                      className="ml-auto rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                    >
                      Save changes
                    </button>
                  </div>
                </form>
              )}

              <div>
                <h3 className="mb-2 text-sm font-semibold text-slate-900">
                  Comments ({comments.length})
                </h3>
                <div className="space-y-2">
                  {comments.length === 0 && (
                    <p className="text-xs text-slate-500">No comments yet.</p>
                  )}
                  {comments.map((c) => (
                    <div
                      key={c.id}
                      className="rounded-lg border border-slate-200 bg-slate-50 p-3"
                    >
                      <div className="flex items-center justify-between text-xs text-slate-500">
                        <span className="font-semibold text-slate-800">
                          {c.author.full_name}{" "}
                          <span className="font-normal capitalize text-slate-500">
                            ({c.author.role})
                          </span>
                        </span>
                        <span>{formatDate(c.created_at)}</span>
                      </div>
                      <p className="mt-1 whitespace-pre-wrap text-sm text-slate-700">
                        {c.body}
                      </p>
                    </div>
                  ))}
                </div>

                <form onSubmit={handleComment} className="mt-3 flex gap-2">
                  <input
                    type="text"
                    value={commentBody}
                    onChange={(e) => setCommentBody(e.target.value)}
                    placeholder="Add a comment..."
                    className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
                  />
                  <button
                    type="submit"
                    disabled={submitting || !commentBody.trim()}
                    className="rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
                  >
                    Post
                  </button>
                </form>
              </div>

              <div>
                <h3 className="mb-2 text-sm font-semibold text-slate-900">
                  Audit History ({history.length})
                </h3>
                <div className="space-y-1.5 border-l-2 border-slate-200 pl-3">
                  {history.map((h) => (
                    <div key={h.id} className="text-xs text-slate-600">
                      <span className="font-semibold text-slate-800">
                        {h.action}
                      </span>
                      {h.field_name && (
                        <span>
                          {" "}
                          · {h.field_name}: {h.old_value ?? "—"} →{" "}
                          {h.new_value ?? "—"}
                        </span>
                      )}{" "}
                      <span className="text-slate-400">
                        (by user #{h.changed_by} · {formatDate(h.created_at)})
                      </span>
                    </div>
                  ))}
                </div>
              </div>

              {currentUser.role === "manager" &&
                ticket.team?.id === currentUser.team_id && (
                  <div className="border-t border-slate-200 pt-4">
                    <button
                      type="button"
                      disabled={submitting}
                      onClick={() => void handleArchive()}
                      className="rounded-lg border border-red-200 bg-red-50 px-3 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-100 disabled:opacity-50"
                    >
                      Archive ticket (soft delete)
                    </button>
                  </div>
                )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
