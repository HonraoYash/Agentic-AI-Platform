import { useState, useEffect, useCallback } from 'react';
import {
  Building2, UserPlus, Users, Shield, Loader2, CheckCircle2,
  AlertCircle, ChevronDown, ChevronRight, Trash2, Mail,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';

const API_BASE = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api/v1';

// ─── Types ────────────────────────────────────────────────────────────────────

interface Organization {
  id: string;
  name: string;
  slug: string;
  plan: string;
  is_active: boolean;
  created_at: string;
  member_count?: number;
}

interface OrgMember {
  id: string;
  user_id: string;
  role: 'admin' | 'member';
  status: 'active' | 'suspended';
  users: { email: string; display_name: string | null };
  joined_at: string;
}

interface PendingInvitation {
  id: string;
  email: string;
  role: string;
  expires_at: string;
}

// ─── Shared UI ────────────────────────────────────────────────────────────────

function Card({ children, className = '' }: { children: React.ReactNode; className?: string }) {
  return (
    <div className={`bg-platform-canvas border border-platform-border rounded-2xl p-6 shadow-sm ${className}`}>
      {children}
    </div>
  );
}

function Badge({ children, variant = 'default' }: { children: React.ReactNode; variant?: 'default' | 'success' | 'warning' | 'danger' }) {
  const colors = {
    default: 'bg-platform-sidebar text-platform-muted',
    success: 'bg-platform-success/15 text-platform-success',
    warning: 'bg-platform-warning/15 text-platform-warning',
    danger: 'bg-platform-error/15 text-platform-error',
  };
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium ${colors[variant]}`}>
      {children}
    </span>
  );
}

function InputField({ label, value, onChange, placeholder, disabled }: {
  label: string; value: string; onChange: (v: string) => void;
  placeholder?: string; disabled?: boolean;
}) {
  return (
    <div className="space-y-1.5">
      <label className="text-xs text-platform-muted font-medium uppercase tracking-wide">{label}</label>
      <input
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        disabled={disabled}
        className="w-full px-3 py-2.5 rounded-xl bg-platform-canvas border border-platform-border-input text-platform-ink text-sm
                   placeholder:text-platform-placeholder focus:outline-none focus:border-platform-accent focus:ring-1 focus:ring-platform-accent
                   disabled:opacity-50 disabled:cursor-not-allowed transition-all duration-200"
      />
    </div>
  );
}

function SelectField({ label, value, onChange, options }: {
  label: string; value: string; onChange: (v: string) => void;
  options: { value: string; label: string }[];
}) {
  return (
    <div className="space-y-1.5">
      <label className="text-xs text-platform-muted font-medium uppercase tracking-wide">{label}</label>
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="w-full px-3 py-2.5 rounded-xl bg-platform-canvas border border-platform-border-input text-platform-ink text-sm
                   focus:outline-none focus:border-platform-accent focus:ring-1 focus:ring-platform-accent
                   transition-all duration-200"
      >
        {options.map((o) => (
          <option key={o.value} value={o.value} className="bg-platform-canvas">{o.label}</option>
        ))}
      </select>
    </div>
  );
}

// ─── Create Org Section ───────────────────────────────────────────────────────

function CreateOrgSection({ onCreated }: { onCreated: () => void }) {
  const { session } = useAuth();
  const [name, setName] = useState('');
  const [slug, setSlug] = useState('');
  const [plan, setPlan] = useState('free');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');

  const autoSlug = (n: string) => n.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');

  const handleNameChange = (v: string) => {
    setName(v);
    setSlug(autoSlug(v));
  };

  const handleCreate = async () => {
    if (!name.trim() || !slug.trim()) { setError('Name and slug are required.'); return; }
    setLoading(true); setError(''); setSuccess('');
    try {
      const res = await fetch(`${API_BASE}/admin/organizations`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${session?.access_token ?? ''}`,
        },
        body: JSON.stringify({ name: name.trim(), slug: slug.trim(), plan }),
      });
      if (!res.ok) {
        const body = await res.json() as { detail?: string };
        throw new Error(body.detail ?? 'Failed to create organization');
      }
      setSuccess(`Organization "${name}" created successfully.`);
      setName(''); setSlug(''); setPlan('free');
      onCreated();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <Card>
      <div className="flex items-center gap-3 mb-5">
        <div className="w-9 h-9 rounded-xl bg-violet-100 flex items-center justify-center">
          <Building2 size={18} className="text-platform-accent" />
        </div>
        <div>
          <h3 className="text-platform-ink font-semibold text-sm">Create Organization</h3>
          <p className="text-platform-ink/40 text-xs">Provision a new tenant workspace</p>
        </div>
      </div>

      <div className="space-y-3">
        {error && (
          <div className="flex items-center gap-2 px-3 py-2 rounded-xl bg-platform-error/10 border border-platform-error/25 text-platform-error text-xs">
            <AlertCircle size={14} /> {error}
          </div>
        )}
        {success && (
          <div className="flex items-center gap-2 px-3 py-2 rounded-xl bg-platform-success/10 border border-platform-success/25 text-platform-success text-xs">
            <CheckCircle2 size={14} /> {success}
          </div>
        )}

        <div className="grid grid-cols-2 gap-3">
          <InputField label="Organization Name" value={name} onChange={handleNameChange} placeholder="Acme Corp" />
          <InputField label="Slug (URL-safe)" value={slug} onChange={setSlug} placeholder="acme-corp" />
        </div>
        <SelectField
          label="Plan"
          value={plan}
          onChange={setPlan}
          options={[
            { value: 'free', label: 'Free' },
            { value: 'pro', label: 'Pro' },
            { value: 'enterprise', label: 'Enterprise' },
          ]}
        />
        <button
          onClick={() => { void handleCreate(); }}
          disabled={loading}
          className="flex items-center gap-2 px-4 py-2.5 rounded-xl bg-platform-accent hover:bg-platform-accent-hover
                     text-platform-accent-text text-sm font-medium disabled:opacity-50 transition-all duration-200"
        >
          {loading ? <Loader2 size={14} className="animate-spin" /> : <Building2 size={14} />}
          Create Organization
        </button>
      </div>
    </Card>
  );
}

// ─── Invite User Section ──────────────────────────────────────────────────────

function InviteUserSection({ organizations }: { organizations: Organization[] }) {
  const { session } = useAuth();
  const [orgId, setOrgId] = useState('');
  const [email, setEmail] = useState('');
  const [role, setRole] = useState('member');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');

  const handleInvite = async () => {
    if (!orgId) { setError('Select an organization.'); return; }
    if (!email.includes('@')) { setError('Enter a valid email address.'); return; }
    setLoading(true); setError(''); setSuccess('');
    try {
      const res = await fetch(`${API_BASE}/invitations/send`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${session?.access_token ?? ''}`,
        },
        body: JSON.stringify({ org_id: orgId, email: email.trim(), role }),
      });
      if (!res.ok) {
        const body = await res.json() as { detail?: string };
        throw new Error(body.detail ?? 'Failed to send invitation');
      }
      setSuccess(`Invitation sent to ${email}.`);
      setEmail('');
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <Card>
      <div className="flex items-center gap-3 mb-5">
        <div className="w-9 h-9 rounded-xl bg-violet-100 flex items-center justify-center">
          <Mail size={18} className="text-platform-accent" />
        </div>
        <div>
          <h3 className="text-platform-ink font-semibold text-sm">Invite User</h3>
          <p className="text-platform-ink/40 text-xs">Send an invitation email to a new member</p>
        </div>
      </div>

      <div className="space-y-3">
        {error && (
          <div className="flex items-center gap-2 px-3 py-2 rounded-xl bg-platform-error/10 border border-platform-error/25 text-platform-error text-xs">
            <AlertCircle size={14} /> {error}
          </div>
        )}
        {success && (
          <div className="flex items-center gap-2 px-3 py-2 rounded-xl bg-platform-success/10 border border-platform-success/25 text-platform-success text-xs">
            <CheckCircle2 size={14} /> {success}
          </div>
        )}

        <SelectField
          label="Organization"
          value={orgId}
          onChange={setOrgId}
          options={[
            { value: '', label: 'Select organization…' },
            ...organizations.map((o) => ({ value: o.id, label: o.name })),
          ]}
        />
        <div className="grid grid-cols-3 gap-3">
          <div className="col-span-2">
            <InputField label="Email Address" value={email} onChange={setEmail} placeholder="user@company.com" />
          </div>
          <SelectField
            label="Role"
            value={role}
            onChange={setRole}
            options={[
              { value: 'member', label: 'Member' },
              { value: 'admin', label: 'Admin' },
            ]}
          />
        </div>
        <button
          onClick={() => { void handleInvite(); }}
          disabled={loading}
          className="flex items-center gap-2 px-4 py-2.5 rounded-xl bg-platform-accent hover:bg-platform-accent-hover
                     text-platform-accent-text text-sm font-medium disabled:opacity-50 transition-all duration-200"
        >
          {loading ? <Loader2 size={14} className="animate-spin" /> : <UserPlus size={14} />}
          Send Invitation
        </button>
      </div>
    </Card>
  );
}

// ─── Org List ─────────────────────────────────────────────────────────────────

function OrgRow({ org, session }: { org: Organization; session: { access_token: string } | null }) {
  const [expanded, setExpanded] = useState(false);
  const [members, setMembers] = useState<OrgMember[]>([]);
  const [invitations, setInvitations] = useState<PendingInvitation[]>([]);
  const [loading, setLoading] = useState(false);

  const loadDetails = useCallback(async () => {
    if (!expanded) return;
    setLoading(true);
    try {
      const [mRes, iRes] = await Promise.all([
        fetch(`${API_BASE}/admin/organizations/${org.id}/members`, {
          headers: { Authorization: `Bearer ${session?.access_token ?? ''}` },
        }),
        fetch(`${API_BASE}/admin/organizations/${org.id}/invitations`, {
          headers: { Authorization: `Bearer ${session?.access_token ?? ''}` },
        }),
      ]);
      if (mRes.ok) setMembers(await mRes.json() as OrgMember[]);
      if (iRes.ok) setInvitations(await iRes.json() as PendingInvitation[]);
    } catch { /* silent */ }
    finally { setLoading(false); }
  }, [expanded, org.id, session]);

  useEffect(() => { void loadDetails(); }, [loadDetails]);

  const revokeInvitation = async (invId: string) => {
    await fetch(`${API_BASE}/invitations/${invId}`, {
      method: 'DELETE',
      headers: { Authorization: `Bearer ${session?.access_token ?? ''}` },
    });
    setInvitations((prev) => prev.filter((i) => i.id !== invId));
  };

  return (
    <div className="border border-platform-border rounded-xl overflow-hidden">
      <button
        type="button"
        onClick={() => setExpanded((e) => !e)}
        className="w-full flex items-center gap-4 px-5 py-4 hover:bg-platform-hover transition-colors text-left"
      >
        <div className="w-8 h-8 rounded-lg bg-violet-100 flex items-center justify-center shrink-0">
          <Building2 size={16} className="text-platform-accent" />
        </div>
        <div className="flex-1 min-w-0">
          <p className="text-platform-ink font-medium text-sm truncate">{org.name}</p>
          <p className="text-platform-ink/40 text-xs">{org.slug}</p>
        </div>
        <Badge variant={org.is_active ? 'success' : 'danger'}>
          {org.is_active ? 'Active' : 'Inactive'}
        </Badge>
        <Badge>{org.plan}</Badge>
        {expanded ? <ChevronDown size={16} className="text-platform-ink/40" /> : <ChevronRight size={16} className="text-platform-ink/40" />}
      </button>

      {expanded && (
        <div className="border-t border-platform-border px-5 py-4 space-y-4">
          {loading ? (
            <div className="flex items-center gap-2 text-platform-ink/40 text-sm">
              <Loader2 size={14} className="animate-spin" /> Loading details…
            </div>
          ) : (
            <>
              {/* Members */}
              <div>
                <p className="text-xs text-platform-ink/50 font-medium uppercase tracking-wide mb-2">
                  Members ({members.length})
                </p>
                {members.length === 0 ? (
                  <p className="text-platform-ink/30 text-xs">No members yet.</p>
                ) : (
                  <div className="space-y-1">
                    {members.map((m) => (
                      <div key={m.id} className="flex items-center gap-3 py-2 px-3 rounded-lg bg-platform-sidebar text-sm">
                        <div className="w-7 h-7 rounded-full bg-platform-accent/20 flex items-center justify-center text-xs text-platform-accent font-semibold">
                          {(m.users.display_name ?? m.users.email)[0]?.toUpperCase()}
                        </div>
                        <div className="flex-1 min-w-0">
                          <p className="text-platform-ink/80 text-xs truncate">{m.users.display_name ?? m.users.email}</p>
                          <p className="text-platform-ink/30 text-xs truncate">{m.users.email}</p>
                        </div>
                        <Badge variant={m.role === 'admin' ? 'warning' : 'default'}>{m.role}</Badge>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Pending invitations */}
              {invitations.length > 0 && (
                <div>
                  <p className="text-xs text-platform-ink/50 font-medium uppercase tracking-wide mb-2">
                    Pending Invitations ({invitations.length})
                  </p>
                  <div className="space-y-1">
                    {invitations.map((inv) => (
                      <div key={inv.id} className="flex items-center gap-3 py-2 px-3 rounded-lg bg-amber-500/5 border border-amber-500/10 text-sm">
                        <Mail size={14} className="text-amber-400 shrink-0" />
                        <div className="flex-1 min-w-0">
                          <p className="text-platform-ink/70 text-xs">{inv.email}</p>
                          <p className="text-platform-ink/30 text-xs">
                            {inv.role} · Expires {new Date(inv.expires_at).toLocaleDateString()}
                          </p>
                        </div>
                        <button
                          type="button"
                          onClick={() => { void revokeInvitation(inv.id); }}
                          className="text-platform-ink/30 hover:text-red-400 transition-colors"
                          title="Revoke invitation"
                        >
                          <Trash2 size={13} />
                        </button>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}

// ─── Main Page ────────────────────────────────────────────────────────────────

export default function PlatformAdminPage() {
  const { isPlatformAdmin, session } = useAuth();
  const [organizations, setOrganizations] = useState<Organization[]>([]);
  const [loading, setLoading] = useState(true);

  const fetchOrgs = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetch(`${API_BASE}/admin/organizations`, {
        headers: { Authorization: `Bearer ${session?.access_token ?? ''}` },
      });
      if (res.ok) setOrganizations(await res.json() as Organization[]);
    } catch { /* silent */ }
    finally { setLoading(false); }
  }, [session]);

  useEffect(() => { void fetchOrgs(); }, [fetchOrgs]);

  if (!isPlatformAdmin) {
    return (
      <div className="flex-1 flex items-center justify-center p-8">
        <div className="text-center space-y-2">
          <Shield size={40} className="text-platform-ink/20 mx-auto" />
          <p className="text-platform-ink/60 font-medium">Platform Admin Only</p>
          <p className="text-platform-ink/30 text-sm">You don't have access to this section.</p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex-1 overflow-y-auto p-8">
      <div className="max-w-4xl mx-auto space-y-8">

        {/* Header */}
        <div>
          <div className="flex items-center gap-3 mb-1">
            <Shield size={20} className="text-platform-accent" />
            <h1 className="text-xl font-bold text-platform-ink">Platform Admin</h1>
          </div>
          <p className="text-platform-ink/40 text-sm ml-8">
            Manage organizations and user access across your SaaS platform.
          </p>
        </div>

        {/* Stats row */}
        <div className="grid grid-cols-3 gap-4">
          <div className="bg-violet-50 border border-platform-border rounded-2xl p-4">
            <Building2 size={20} className="text-platform-accent mb-2" />
            <p className="text-2xl font-bold text-platform-ink">{organizations.length}</p>
            <p className="text-platform-muted text-xs">Organizations</p>
          </div>
          <div className="bg-emerald-50 border border-platform-border rounded-2xl p-4">
            <CheckCircle2 size={20} className="text-platform-success mb-2" />
            <p className="text-2xl font-bold text-platform-ink">{organizations.filter((o) => o.is_active).length}</p>
            <p className="text-platform-muted text-xs">Active</p>
          </div>
          <div className="bg-platform-sidebar border border-platform-border rounded-2xl p-4">
            <Shield size={20} className="text-platform-muted mb-2" />
            <p className="text-2xl font-bold text-platform-ink">{organizations.filter((o) => o.plan !== 'free').length}</p>
            <p className="text-platform-muted text-xs">Pro / Enterprise</p>
          </div>
        </div>

        {/* Create + Invite side by side */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <CreateOrgSection onCreated={() => { void fetchOrgs(); }} />
          <InviteUserSection organizations={organizations} />
        </div>

        {/* Organization list */}
        <div>
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-platform-ink font-semibold flex items-center gap-2">
              <Users size={16} className="text-platform-ink/40" />
              All Organizations
            </h2>
            <button
              type="button"
              onClick={() => { void fetchOrgs(); }}
              className="text-xs text-platform-accent hover:text-platform-accent transition-colors"
            >
              Refresh
            </button>
          </div>

          {loading ? (
            <div className="flex items-center gap-2 text-platform-ink/40 text-sm py-8 justify-center">
              <Loader2 size={16} className="animate-spin" /> Loading organizations…
            </div>
          ) : organizations.length === 0 ? (
            <div className="text-center py-12 space-y-2">
              <Building2 size={36} className="text-platform-ink/15 mx-auto" />
              <p className="text-platform-ink/40 text-sm">No organizations yet. Create the first one above.</p>
            </div>
          ) : (
            <div className="space-y-2">
              {organizations.map((org) => (
                <OrgRow key={org.id} org={org} session={session} />
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
