import { FormEvent, useState } from "react";
import { ApiError, apiRequest } from "../api";
import type { Category, TeamDetail, User } from "../types";
import { RoleBadge } from "./Badges";

interface ManageViewProps {
  currentUser: User;
  team: TeamDetail | null;
  categories: Category[];
  onRefresh: () => void;
}

export function ManageView({
  currentUser,
  team,
  categories,
  onRefresh,
}: ManageViewProps) {
  const [memberUserId, setMemberUserId] = useState("");
  const [catName, setCatName] = useState("");
  const [catDesc, setCatDesc] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function handleAddMember(e: FormEvent) {
    e.preventDefault();
    if (!team || !memberUserId) return;
    setError(null);
    try {
      await apiRequest(`/api/v1/teams/${team.id}/members`, {
        method: "POST",
        body: JSON.stringify({ user_id: Number(memberUserId) }),
      });
      setMemberUserId("");
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add member.");
    }
  }

  async function handleRemoveMember(userId: number) {
    if (!team) return;
    setError(null);
    try {
      await apiRequest(`/api/v1/teams/${team.id}/members/${userId}`, {
        method: "DELETE",
      });
      onRefresh();
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to remove member.",
      );
    }
  }

  async function handleCreateCategory(e: FormEvent) {
    e.preventDefault();
    if (!catName.trim()) return;
    setError(null);
    try {
      await apiRequest("/api/v1/categories", {
        method: "POST",
        body: JSON.stringify({
          name: catName,
          description: catDesc || null,
        }),
      });
      setCatName("");
      setCatDesc("");
      onRefresh();
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to create category.",
      );
    }
  }

  async function handleDeactivateCategory(categoryId: number) {
    setError(null);
    try {
      await apiRequest(`/api/v1/categories/${categoryId}`, {
        method: "DELETE",
      });
      onRefresh();
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Failed to deactivate category.",
      );
    }
  }

  return (
    <div className="space-y-6">
      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
          {error}
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="text-base font-semibold text-slate-900">
            Team: {team?.name ?? "None assigned"}
          </h2>
          {team && (
            <>
              <ul className="mt-4 divide-y divide-slate-200">
                {team.members.map((m) => (
                  <li
                    key={m.id}
                    className="flex items-center justify-between py-2.5 text-sm"
                  >
                    <div className="flex items-center gap-2">
                      <span className="font-medium text-slate-800">
                        {m.full_name}
                      </span>
                      <RoleBadge role={m.role} />
                      <span className="text-xs text-slate-400">#{m.id}</span>
                    </div>
                    {m.id !== currentUser.id && (
                      <button
                        type="button"
                        onClick={() => void handleRemoveMember(m.id)}
                        className="text-xs font-medium text-red-600 hover:underline"
                      >
                        Remove
                      </button>
                    )}
                  </li>
                ))}
              </ul>
              <form onSubmit={handleAddMember} className="mt-4 flex gap-2">
                <input
                  type="number"
                  min={1}
                  required
                  value={memberUserId}
                  onChange={(e) => setMemberUserId(e.target.value)}
                  placeholder="User ID"
                  className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
                />
                <button
                  type="submit"
                  className="rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
                >
                  Add member
                </button>
              </form>
            </>
          )}
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="text-base font-semibold text-slate-900">
            Active Categories
          </h2>
          <ul className="mt-4 divide-y divide-slate-200">
            {categories.map((c) => (
              <li
                key={c.id}
                className="flex items-center justify-between py-2.5 text-sm"
              >
                <div>
                  <p className="font-medium text-slate-800">{c.name}</p>
                  {c.description && (
                    <p className="text-xs text-slate-500">{c.description}</p>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => void handleDeactivateCategory(c.id)}
                  className="text-xs font-medium text-red-600 hover:underline"
                >
                  Deactivate
                </button>
              </li>
            ))}
          </ul>
          <form onSubmit={handleCreateCategory} className="mt-4 space-y-2">
            <input
              type="text"
              minLength={2}
              required
              value={catName}
              onChange={(e) => setCatName(e.target.value)}
              placeholder="New category name"
              className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
            />
            <div className="flex gap-2">
              <input
                type="text"
                value={catDesc}
                onChange={(e) => setCatDesc(e.target.value)}
                placeholder="Description (optional)"
                className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
              />
              <button
                type="submit"
                className="rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
              >
                Add
              </button>
            </div>
          </form>
        </div>
      </div>
    </div>
  );
}
