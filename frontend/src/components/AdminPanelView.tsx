import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api } from "../lib/api";
import type { DepartmentItem, WardItem } from "../types";

export function AdminPanelView({ token }: { token: string }) {
  const [departments, setDepartments] = useState<DepartmentItem[]>([]);
  const [wards, setWards] = useState<WardItem[]>([]);
  const [users, setUsers] = useState<
    {
      id: string;
      auth_subject: string;
      display_name: string;
      role: string;
      department_id: string | null;
      active: boolean;
      mfa_verified: boolean;
    }[]
  >([]);
  const [auditEvents, setAuditEvents] = useState<
    {
      id: string;
      reference_code: string;
      actor_role: string;
      event_type: string;
      old_status: string | null;
      new_status: string | null;
      reason: string | null;
      created_at: string;
    }[]
  >([]);

  const [newDeptCode, setNewDeptCode] = useState("");
  const [newDeptName, setNewDeptName] = useState("");
  const [msg, setMsg] = useState<string | null>(null);

  const loadAdminData = useCallback(async () => {
    const [d, w, u, a] = await Promise.all([
      api.getDepartments(token),
      api.getWards(token),
      api.getAdminUsers(token),
      api.getAuditEvents(token),
    ]);
    setDepartments(d);
    setWards(w);
    setUsers(u);
    setAuditEvents(a);
  }, [token]);

  useEffect(() => {
    void loadAdminData();
  }, [loadAdminData]);

  const handleCreateDept = async (e: FormEvent) => {
    e.preventDefault();
    if (!newDeptCode.trim() || !newDeptName.trim()) return;
    await api.createDepartment(token, {
      code: newDeptCode.trim(),
      name: newDeptName.trim(),
      default_categories: [],
    });
    setNewDeptCode("");
    setNewDeptName("");
    setMsg("Department created.");
    await loadAdminData();
  };

  const handleRoleChange = async (
    userId: string,
    role: string,
    departmentId: string | null,
    active: boolean
  ) => {
    await api.updateUserRole(token, userId, { role, department_id: departmentId, active });
    setMsg("Updated user role.");
    await loadAdminData();
  };

  return (
    <div style={{ display: "grid", gap: "1rem" }}>
      {msg && <div className="alert alert-ok">{msg}</div>}
      <div className="grid-2">
        <div className="card">
          <h3 style={{ marginTop: 0, color: "var(--navy)" }}>Departments</h3>
          <ul>
            {departments.map((d) => (
              <li key={d.id}>
                <strong>{d.code}</strong> — {d.name}{" "}
                <span style={{ color: "var(--muted)", fontSize: "0.82rem" }}>
                  ({d.default_categories.join(", ") || "custom"})
                </span>
              </li>
            ))}
          </ul>
          <form onSubmit={(e) => void handleCreateDept(e)} style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
            <input
              type="text"
              placeholder="Code (e.g. parks)"
              value={newDeptCode}
              onChange={(e) => setNewDeptCode(e.target.value)}
            />
            <input
              type="text"
              placeholder="Department name"
              value={newDeptName}
              onChange={(e) => setNewDeptName(e.target.value)}
            />
            <button type="submit" className="btn btn-primary btn-sm">
              Add Department
            </button>
          </form>
        </div>

        <div className="card">
          <h3 style={{ marginTop: 0, color: "var(--navy)" }}>Authorised Ward Polygons</h3>
          <ul>
            {wards.map((w) => (
              <li key={w.id}>
                <strong>{w.code}</strong> — {w.name}{" "}
                <span style={{ color: "var(--muted)", fontSize: "0.82rem" }}>
                  (source: {w.source}, v{w.version})
                </span>
              </li>
            ))}
          </ul>
        </div>
      </div>

      <div className="card">
        <h3 style={{ marginTop: 0, color: "var(--navy)" }}>Tenant Roles & Access</h3>
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.88rem" }}>
            <thead>
              <tr style={{ textAlign: "left", borderBottom: "1px solid var(--border)" }}>
                <th style={{ padding: "0.4rem" }}>User</th>
                <th style={{ padding: "0.4rem" }}>Role</th>
                <th style={{ padding: "0.4rem" }}>Department</th>
                <th style={{ padding: "0.4rem" }}>MFA</th>
              </tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id} style={{ borderBottom: "1px solid #eef2f6" }}>
                  <td style={{ padding: "0.4rem" }}>
                    <strong>{u.display_name}</strong>
                    <div style={{ fontSize: "0.76rem", color: "var(--muted)" }}>{u.auth_subject}</div>
                  </td>
                  <td style={{ padding: "0.4rem" }}>
                    <select
                      value={u.role}
                      onChange={(e) =>
                        void handleRoleChange(u.id, e.target.value, u.department_id, u.active)
                      }
                    >
                      <option value="citizen">citizen</option>
                      <option value="moderator">moderator</option>
                      <option value="department_staff">department_staff</option>
                      <option value="admin">admin</option>
                    </select>
                  </td>
                  <td style={{ padding: "0.4rem" }}>
                    <select
                      value={u.department_id || ""}
                      onChange={(e) =>
                        void handleRoleChange(u.id, u.role, e.target.value || null, u.active)
                      }
                    >
                      <option value="">None</option>
                      {departments.map((d) => (
                        <option key={d.id} value={d.id}>
                          {d.code}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td style={{ padding: "0.4rem" }}>{u.mfa_verified ? "Verified" : "No"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="card">
        <h3 style={{ marginTop: 0, color: "var(--navy)" }}>Recent Immutable Audit Events</h3>
        <ul className="timeline">
          {auditEvents.slice(0, 25).map((ev) => (
            <li key={ev.id}>
              <strong>{ev.reference_code}</strong> · {ev.event_type} ({ev.old_status || "—"} →{" "}
              {ev.new_status || "—"}) · <em>{ev.actor_role}</em>
              {ev.reason && <span> — {ev.reason}</span>}
              <div style={{ fontSize: "0.75rem", color: "var(--muted)" }}>
                {new Date(ev.created_at).toLocaleString()}
              </div>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
