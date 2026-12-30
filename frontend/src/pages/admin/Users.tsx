import { useRef, useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { adminApi, api, type AdminUser, type AuthRole, type NewUserRow, type BulkCreateUserResult } from '../../api';
import { useAuth } from '@/auth';
import { Search, Plus, Users as UsersIcon, X, ChevronDown, ChevronLeft, ChevronRight, ShieldCheck, UserX, UserCheck, KeyRound, Copy, Check, Trash2, ClipboardPaste, Lock, LockOpen, Eye, EyeOff, Loader2, Mail } from 'lucide-react';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader } from '@/components/ui/card';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';

const PAGE_SIZE = 25;
const HEAD_CLASS = 'h-11 px-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground';
const FILTER_CLASS = 'h-9 rounded-md border border-input bg-background px-3 text-sm text-foreground outline-none focus:border-ring cursor-pointer';
const getInitials = (name: string) => name.split(/\s+/).filter(Boolean).slice(0, 2).map(p => p[0]).join('').toUpperCase();

const ROLE_LABELS: Record<string, string> = { super_admin: 'Super Admin', admin: 'Admin', sales_lead: 'Sales Lead', ae: 'AE', user: 'User' };
const ROLE_STYLES: Record<string, string> = {
  super_admin: 'bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-500/15 dark:text-rose-300 dark:border-rose-500/30',
  admin: 'bg-purple-50 text-purple-700 border-purple-200 dark:bg-purple-500/15 dark:text-purple-300 dark:border-purple-500/30',
  sales_lead: 'bg-indigo-50 text-indigo-700 border-indigo-200 dark:bg-indigo-500/15 dark:text-indigo-300 dark:border-indigo-500/30',
  ae: 'bg-sky-50 text-sky-700 border-sky-200 dark:bg-sky-500/15 dark:text-sky-300 dark:border-sky-500/30',
  user: 'bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-500/15 dark:text-slate-300 dark:border-slate-500/30',
};

function RoleBadge({ role }: { role: string }) {
  return (
    <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold border whitespace-nowrap ${ROLE_STYLES[role] || ROLE_STYLES.user}`}>
      {(role === 'admin' || role === 'super_admin') && <ShieldCheck size={11} />}
      {ROLE_LABELS[role] || role}
    </span>
  );
}

function StatusBadge({ isActive, hasPassword }: { isActive: boolean; hasPassword: boolean }) {
  if (!isActive) return <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-bold bg-rose-50 text-rose-700 border border-rose-200 dark:bg-rose-500/15 dark:text-rose-300 dark:border-rose-500/30">Inactive</span>;
  if (!hasPassword) return <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-bold bg-amber-50 text-amber-700 border border-amber-200 dark:bg-amber-500/15 dark:text-amber-300 dark:border-amber-500/30">Pending activation</span>;
  return <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-bold bg-emerald-50 text-emerald-700 border border-emerald-200 dark:bg-emerald-500/15 dark:text-emerald-300 dark:border-emerald-500/30">Active</span>;
}

function LockedBadge() {
  return (
    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-orange-50 text-orange-700 border border-orange-200 dark:bg-orange-500/15 dark:text-orange-300 dark:border-orange-500/30 ml-1.5">
      <Lock size={10} /> Locked
    </span>
  );
}

type CheckState = 'ok' | 'fail' | 'todo' | 'off';
const CHECK_STYLES: Record<CheckState, string> = {
  ok: 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-500/15 dark:text-emerald-300 dark:border-emerald-500/30',
  fail: 'bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-500/15 dark:text-rose-300 dark:border-rose-500/30',
  todo: 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-500/15 dark:text-amber-300 dark:border-amber-500/30',
  off: 'bg-slate-50 text-slate-400 border-slate-200 dark:bg-slate-500/10 dark:text-slate-400 dark:border-slate-500/30',
};
const fmtDate = (iso: string) => new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });

// Onboarding + email-delivery checklist for one account. Email rows come from the latest
// send attempt per kind (backend latest_emails_by_user), so "failed" means the last try failed.
function userChecklist(u: AdminUser): { label: string; state: CheckState; detail: string }[] {
  const emails = u.emails || {};
  const setup = emails.setup;
  const alertKinds = ['tier_digest', 'breach_alert', 'weekly_report'] as const;
  const alertNames: Record<string, string> = { tier_digest: 'Daily digest', breach_alert: 'Breach alert', weekly_report: 'Weekly report' };
  const lastAlert = alertKinds.map(k => emails[k] && { kind: k, ...emails[k] }).filter(Boolean)
    .sort((a, b) => (a!.at < b!.at ? 1 : -1))[0];
  const items: { label: string; state: CheckState; detail: string }[] = [
    { label: 'Active', state: u.is_active && !u.pending_approval ? 'ok' : 'fail', detail: u.pending_approval ? 'Awaiting approval' : u.is_active ? 'Account active' : 'Deactivated' },
    {
      label: 'Password', state: u.has_password ? 'ok' : 'todo',
      detail: u.has_password ? 'Password set' : u.setup_link_expires_at ? `Setup link issued, expires ${fmtDate(u.setup_link_expires_at)}` : 'No password and no setup link yet',
    },
    {
      label: 'Setup email', state: setup ? (setup.status === 'sent' ? 'ok' : 'fail') : u.has_password ? 'off' : 'todo',
      detail: setup ? `${setup.status === 'sent' ? 'Sent' : 'Failed'} ${fmtDate(setup.at)}${setup.error ? ` · ${setup.error}` : ''}` : u.has_password ? 'Not needed (has password)' : 'Not sent yet',
    },
  ];
  if (u.role === 'ae') items.push({ label: 'AE code', state: u.ae_code ? 'ok' : 'fail', detail: u.ae_code ? `Scoped to ${u.ae_code}` : 'Missing, sees no data' });
  items.push({
    label: 'Alert emails',
    // Only admins and AEs are on alert mailing lists (backend email_notifications.py).
    state: !['super_admin', 'admin', 'sales_lead', 'ae'].includes(u.role) || !u.email_alerts_enabled ? 'off' : lastAlert ? (lastAlert.status === 'sent' ? 'ok' : 'fail') : 'todo',
    detail: !['super_admin', 'admin', 'sales_lead', 'ae'].includes(u.role) ? 'None for this role' : !u.email_alerts_enabled ? 'Turned off'
      : lastAlert ? `${alertNames[lastAlert.kind]} ${lastAlert.status === 'sent' ? 'sent' : 'failed'} ${fmtDate(lastAlert.at)}${lastAlert.error ? ` · ${lastAlert.error}` : ''}`
      : 'On, none sent yet',
  });
  items.push({ label: 'Logged in', state: u.last_login_at ? 'ok' : 'todo', detail: u.last_login_at ? `Last login ${fmtLastLogin(u.last_login_at)}` : 'Never logged in' });
  return items;
}

const EMAIL_ROWS: Record<string, string> = { 'Setup email': 'Setup', 'Alert emails': 'Alerts' };
const CHECK_ICON: Record<CheckState, string> = { ok: '✓', fail: '✕', todo: '•', off: '–' };

// Latest send attempt per email type, spelled out (not just a pill) so sent/failed is visible at a glance.
function EmailCell({ user }: { user: AdminUser }) {
  const items = userChecklist(user).filter(i => i.label in EMAIL_ROWS);
  return (
    <div className="space-y-1.5">
      {items.map(i => (
        <div key={i.label} className="flex items-center gap-1.5 text-xs" title={`${i.label}: ${i.detail}`}>
          <span className={`inline-flex size-4 shrink-0 items-center justify-center rounded-full border text-[11px] font-bold ${CHECK_STYLES[i.state]}`}>{CHECK_ICON[i.state]}</span>
          <span className="font-medium text-foreground">{EMAIL_ROWS[i.label]}</span>
          <span className={`hidden xl:inline truncate max-w-[12rem] ${i.state === 'fail' ? 'text-rose-500' : 'text-muted-foreground'}`}>{i.detail}</span>
        </div>
      ))}
    </div>
  );
}

function ChecklistCell({ user }: { user: AdminUser }) {
  const items = userChecklist(user).filter(i => !(i.label in EMAIL_ROWS));
  const done = items.filter(i => i.state === 'ok' || i.state === 'off').length;
  return (
    <div className="flex flex-wrap items-center gap-1" title={items.map(i => `${i.label}: ${i.detail}`).join('\n')}>
      <span className={`text-[11px] font-bold mr-0.5 ${done === items.length ? 'text-emerald-600' : 'text-slate-500'}`}>{done}/{items.length}</span>
      {items.map(i => (
        <span key={i.label} className={`inline-flex items-center px-1.5 py-0.5 rounded-full text-[11px] font-bold border ${CHECK_STYLES[i.state]}`} title={`${i.label}: ${i.detail}`}>
          {CHECK_ICON[i.state]} {i.label}
        </span>
      ))}
    </div>
  );
}

function fmtLastLogin(iso: string | null): string {
  if (!iso) return 'Never';
  const d = new Date(iso);
  const diffMs = Date.now() - d.getTime();
  const mins = Math.floor(diffMs / 60000);
  if (mins < 1) return 'Just now';
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days}d ago`;
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}

function CopyLinkRow({ link }: { link: string }) {
  const [copied, setCopied] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  // navigator.clipboard needs a "secure context" (HTTPS or localhost) — this app is
  // reachable over plain HTTP on the office LAN (192.168.101.244:3600), where that API
  // is simply unavailable and silently rejects. execCommand('copy') has no such
  // restriction, so it's the fallback rather than the primary path's error case.
  const copy = async () => {
    let ok = false;
    if (navigator.clipboard && window.isSecureContext) {
      try {
        await navigator.clipboard.writeText(link);
        ok = true;
      } catch {
        ok = false;
      }
    }
    if (!ok && inputRef.current) {
      inputRef.current.select();
      inputRef.current.setSelectionRange(0, link.length);
      try {
        ok = document.execCommand('copy');
      } catch {
        ok = false;
      }
      inputRef.current.blur();
    }
    if (ok) {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    }
  };
  return (
    <div className="flex items-center gap-2 bg-slate-50 border border-slate-200 rounded-lg px-2.5 py-2">
      <input
        ref={inputRef}
        readOnly
        value={link}
        onFocus={e => e.target.select()}
        className="flex-1 min-w-0 bg-transparent text-[11px] font-mono text-slate-600 truncate outline-none"
      />
      <button onClick={copy} className="shrink-0 flex items-center gap-1 px-2 py-1 rounded-md bg-white border border-slate-200 text-[11px] font-bold text-slate-600 hover:bg-slate-100">
        {copied ? <><Check size={11} className="text-emerald-600" /> Copied</> : <><Copy size={11} /> Copy</>}
      </button>
    </div>
  );
}

const emptyRow = (): NewUserRow => ({ email: '', display_name: '', role: 'user', ae_code: '' });

function SetPasswordDialog({ user, onClose, onSubmit, isPending, error }: { user: AdminUser | null; onClose: () => void; onSubmit: (password: string) => void; isPending: boolean; error: string }) {
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [show, setShow] = useState(false);
  if (!user) return null;
  const tooShort = password.length > 0 && password.length < 8;
  const mismatch = confirm.length > 0 && password !== confirm;
  const canSubmit = password.length >= 8 && password === confirm && !isPending;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm">
      <div className="bg-white border border-slate-200 rounded-xl shadow-2xl w-full max-w-sm p-6">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-bold text-slate-800">Set Password — {user.display_name}</h2>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-600 transition-colors"><X size={20} /></button>
        </div>
        <form onSubmit={(e) => { e.preventDefault(); if (canSubmit) onSubmit(password); }} className="space-y-3">
          <div>
            <label className="text-[11px] font-bold text-slate-400 uppercase tracking-widest mb-1 block">New Password</label>
            <div className="relative">
              <input type={show ? 'text' : 'password'} value={password} onChange={e => setPassword(e.target.value)} autoFocus
                className="w-full h-9 px-3 pr-9 bg-white border border-slate-200 rounded-lg text-xs outline-none focus:border-teal-400" />
              <button type="button" onClick={() => setShow(s => !s)} className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600">
                {show ? <EyeOff size={14} /> : <Eye size={14} />}
              </button>
            </div>
            {tooShort && <p className="text-[11px] text-rose-500 mt-1">At least 8 characters.</p>}
          </div>
          <div>
            <label className="text-[11px] font-bold text-slate-400 uppercase tracking-widest mb-1 block">Confirm Password</label>
            <input type={show ? 'text' : 'password'} value={confirm} onChange={e => setConfirm(e.target.value)}
              className="w-full h-9 px-3 bg-white border border-slate-200 rounded-lg text-xs outline-none focus:border-teal-400" />
            {mismatch && <p className="text-[11px] text-rose-500 mt-1">Passwords don't match.</p>}
          </div>
          {error && <p className="text-xs font-semibold text-rose-600 bg-rose-50 border border-rose-200 rounded-lg px-3 py-2">{error}</p>}
          <p className="text-[11px] text-slate-400">This signs {user.display_name} out of every device they're currently signed in on.</p>
          <button type="submit" disabled={!canSubmit}
            className="w-full h-9 bg-teal-700 hover:bg-teal-800 disabled:opacity-50 text-white rounded-lg text-xs font-bold flex items-center justify-center gap-1.5 transition-colors">
            {isPending ? <Loader2 size={13} className="animate-spin" /> : null}
            {isPending ? 'Setting…' : 'Set Password'}
          </button>
        </form>
      </div>
    </div>
  );
}

type AeOption = { ae_code: string; display_name?: string | null };

function PendingRow({ u, aeList }: { u: AdminUser; aeList: AeOption[] }) {
  const queryClient = useQueryClient();
  const [role, setRole] = useState<AuthRole>('user');
  const [aeCode, setAeCode] = useState('');
  const [error, setError] = useState('');
  const done = () => queryClient.invalidateQueries({ queryKey: ['admin-users'] });
  const onError = (err: any) => setError(err?.response?.data?.detail || 'Request failed');

  const approve = useMutation({ mutationFn: () => adminApi.approveUser(u.id, { role, ae_code: role === 'ae' ? aeCode : null }), onSuccess: done, onError });
  const reject = useMutation({ mutationFn: () => adminApi.rejectRegistration(u.id), onSuccess: done, onError });
  const busy = approve.isPending || reject.isPending;
  const selectClass = 'h-8 px-2 bg-white border border-slate-200 rounded-lg text-xs font-semibold text-slate-700 outline-none focus:border-primary';

  return (
    <tr className="align-top">
      <td className="px-4 py-3 font-semibold text-foreground">{u.display_name}</td>
      <td className="px-4 py-3 text-slate-600">{u.email}</td>
      <td className="px-4 py-3 text-slate-500">{fmtLastLogin(u.created_at)}</td>
      <td className="px-4 py-3">
        <div className="flex flex-wrap items-center gap-2">
          <select value={role} onChange={e => { setRole(e.target.value as AuthRole); setError(''); }} className={selectClass}>
            {Object.entries(ROLE_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
          {role === 'ae' && (
            <select value={aeCode} onChange={e => { setAeCode(e.target.value); setError(''); }} className={selectClass}>
              <option value="">Select an AE…</option>
              {aeList.map(ae => <option key={ae.ae_code} value={ae.ae_code}>{ae.ae_code}{ae.display_name ? ` — ${ae.display_name}` : ''}</option>)}
            </select>
          )}
        </div>
        {error && <div className="text-[11px] font-semibold text-rose-600 mt-1">{error}</div>}
      </td>
      <td className="px-4 py-3">
        <div className="flex justify-end gap-2">
          <button
            disabled={busy}
            onClick={() => {
              if (role === 'ae' && !aeCode) return setError('AE role requires an AE code.');
              approve.mutate();
            }}
            className="h-8 px-3 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold flex items-center gap-1.5 disabled:opacity-50"
          >
            <UserCheck size={13} /> Approve
          </button>
          <button
            disabled={busy}
            onClick={() => { if (confirm(`Reject and delete the registration from ${u.email}?`)) reject.mutate(); }}
            className="h-8 px-3 rounded-lg bg-white border border-rose-200 text-rose-600 hover:bg-rose-50 text-xs font-bold flex items-center gap-1.5 disabled:opacity-50"
          >
            <UserX size={13} /> Reject
          </button>
        </div>
      </td>
    </tr>
  );
}

function PendingApprovals({ aeList }: { aeList: AeOption[] }) {
  const { data } = useQuery({
    queryKey: ['admin-users', 'pending'],
    queryFn: () => adminApi.getUsers({ pending: true, limit: 200 }),
  });
  const pending = data?.items || [];
  if (!pending.length) return null;

  return (
    <div className="bg-card rounded-lg border border-amber-200 dark:border-amber-500/30 shadow-[0_2px_4px_rgba(15,23,42,0.04)] overflow-hidden">
      <div className="px-4 py-3 border-b border-amber-100 dark:border-amber-500/20 bg-amber-50/60 dark:bg-amber-500/10">
        <h2 className="text-sm font-bold text-foreground">Pending Approval ({pending.length})</h2>
        <p className="text-[11px] text-slate-500 mt-0.5">Self-registered accounts. Choose a role and approve, or reject to delete the request. They cannot sign in until approved.</p>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="bg-muted/50 border-b border-border">
            <tr className="text-[11px] uppercase font-bold tracking-wider text-muted-foreground">
              <th className="px-4 py-2.5">Name</th>
              <th className="px-4 py-2.5">Email</th>
              <th className="px-4 py-2.5">Requested</th>
              <th className="px-4 py-2.5">Role</th>
              <th className="px-4 py-2.5 text-right">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {pending.map(u => <PendingRow key={u.id} u={u} aeList={aeList} />)}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default function Users() {
  const { user: currentUser } = useAuth();
  const queryClient = useQueryClient();

  const [page, setPage] = useState(1);
  const [searchQuery, setSearchQuery] = useState('');
  const [roleFilter, setRoleFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [showRowMenuId, setShowRowMenuId] = useState<string | null>(null);
  const [passwordTarget, setPasswordTarget] = useState<AdminUser | null>(null);
  const [passwordError, setPasswordError] = useState('');

  // Single add / edit modal
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [modalMode, setModalMode] = useState<'add' | 'edit'>('add');
  const [modalForm, setModalForm] = useState({ id: '', email: '', display_name: '', role: 'user' as AuthRole, ae_code: '', email_alerts_enabled: true });
  const [modalError, setModalError] = useState('');
  const [createdLink, setCreatedLink] = useState<string | null>(null);
  const [editSetupLink, setEditSetupLink] = useState<string | null>(null);

  // Bulk add modal
  const [isBulkOpen, setIsBulkOpen] = useState(false);
  const [bulkRows, setBulkRows] = useState<NewUserRow[]>([emptyRow(), emptyRow()]);
  const [pasteText, setPasteText] = useState('');
  const [bulkResults, setBulkResults] = useState<BulkCreateUserResult[] | null>(null);

  const { data: aeList } = useQuery({
    queryKey: ['account-executives-for-user-assignment'],
    queryFn: () => api.getAccountExecutives(true),
  });

  const { data, isLoading, isFetching } = useQuery({
    queryKey: ['admin-users', searchQuery, roleFilter, statusFilter, page],
    queryFn: () => adminApi.getUsers({
      q: searchQuery || undefined,
      role: roleFilter || undefined,
      is_active: statusFilter ? statusFilter === 'active' : undefined,
      pending: false,
      limit: PAGE_SIZE,
      offset: (page - 1) * PAGE_SIZE,
    }),
  });

  const items = data?.items || [];
  const total = data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  const createMutation = useMutation({
    mutationFn: (body: NewUserRow) => adminApi.createUser(body),
    onSuccess: (u) => { queryClient.invalidateQueries({ queryKey: ['admin-users'] }); setCreatedLink(u.setup_link || null); },
    onError: (err: any) => setModalError(err?.response?.data?.detail || 'Failed to create user'),
  });

  const updateMutation = useMutation({
    mutationFn: ({ id, ...body }: { id: string; email?: string; display_name?: string; role?: AuthRole; ae_code?: string | null; is_active?: boolean; email_alerts_enabled?: boolean }) => adminApi.updateUser(id, body),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: ['admin-users'] }); setShowRowMenuId(null); },
    onError: (err: any) => alert(err?.response?.data?.detail || 'Failed to update user'),
  });

  const setupLinkMutation = useMutation({
    mutationFn: (userId: string) => adminApi.issueSetupLink(userId),
    onSuccess: (res) => { setEditSetupLink(res.setup_link); queryClient.invalidateQueries({ queryKey: ['admin-users'] }); },
    onError: (err: any) => alert(err?.response?.data?.detail || 'Failed to generate setup link'),
  });

  const setPasswordMutation = useMutation({
    mutationFn: ({ id, password }: { id: string; password: string }) => adminApi.setPassword(id, password),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: ['admin-users'] }); setPasswordTarget(null); setPasswordError(''); },
    onError: (err: any) => setPasswordError(err?.response?.data?.detail || 'Failed to set password'),
  });

  const [emailResult, setEmailResult] = useState<{ email: string; sent: boolean; smtpConfigured: boolean; link: string } | null>(null);
  const sendSetupEmailMutation = useMutation({
    mutationFn: (u: AdminUser) => adminApi.sendSetupEmail(u.id).then(res => ({ u, res })),
    onSuccess: ({ u, res }) => {
      setEmailResult({ email: u.email, sent: res.sent, smtpConfigured: res.smtp_configured, link: res.setup_link });
      queryClient.invalidateQueries({ queryKey: ['admin-users'] });
      setShowRowMenuId(null);
    },
    onError: (err: any) => alert(err?.response?.data?.detail || 'Failed to send setup email'),
  });

  const unlockMutation = useMutation({
    mutationFn: (userId: string) => adminApi.unlockUser(userId),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: ['admin-users'] }); setShowRowMenuId(null); },
    onError: (err: any) => alert(err?.response?.data?.detail || 'Failed to unlock user'),
  });

  const bulkCreateMutation = useMutation({
    mutationFn: (users: NewUserRow[]) => adminApi.bulkCreateUsers(users),
    onSuccess: (res) => { queryClient.invalidateQueries({ queryKey: ['admin-users'] }); setBulkResults(res.results); },
    onError: (err: any) => alert(err?.response?.data?.detail || 'Bulk creation failed'),
  });

  const openAddModal = () => {
    setModalMode('add');
    setModalForm({ id: '', email: '', display_name: '', role: 'user', ae_code: '', email_alerts_enabled: true });
    setModalError('');
    setCreatedLink(null);
    setIsModalOpen(true);
  };

  const openEditModal = (u: AdminUser) => {
    setModalMode('edit');
    setModalForm({ id: u.id, email: u.email, display_name: u.display_name, role: u.role, ae_code: u.ae_code || '', email_alerts_enabled: u.email_alerts_enabled ?? true });
    setModalError('');
    setEditSetupLink(null);
    setIsModalOpen(true);
    setShowRowMenuId(null);
  };

  const submitModal = () => {
    setModalError('');
    if (modalForm.role === 'ae' && !modalForm.ae_code.trim()) {
      setModalError('AE role requires an AE code — this is what scopes the account to its own data.');
      return;
    }
    if (!modalForm.email.trim() || !modalForm.display_name.trim()) {
      setModalError('Email and name are required');
      return;
    }
    if (modalMode === 'add') {
      createMutation.mutate({ email: modalForm.email, display_name: modalForm.display_name, role: modalForm.role, ae_code: modalForm.role === 'ae' ? modalForm.ae_code.trim() : null });
    } else {
      updateMutation.mutate({
        id: modalForm.id,
        email: modalForm.email.trim(),
        display_name: modalForm.display_name,
        role: modalForm.role,
        ae_code: modalForm.role === 'ae' ? modalForm.ae_code.trim() : null,
        email_alerts_enabled: modalForm.email_alerts_enabled,
      }, { onSuccess: () => setIsModalOpen(false) });
    }
  };

  const toggleActive = (u: AdminUser) => {
    if (u.id === currentUser?.id) return;
    const verb = u.is_active ? 'deactivate' : 'reactivate';
    if (!confirm(`Are you sure you want to ${verb} ${u.display_name}?`)) return;
    updateMutation.mutate({ id: u.id, is_active: !u.is_active });
  };

  const openBulkModal = () => {
    setBulkRows([emptyRow(), emptyRow()]);
    setPasteText('');
    setBulkResults(null);
    setIsBulkOpen(true);
  };

  const updateBulkRow = (i: number, patch: Partial<NewUserRow>) => {
    setBulkRows(rows => rows.map((r, idx) => idx === i ? { ...r, ...patch } : r));
  };

  const addBulkRow = () => setBulkRows(rows => [...rows, emptyRow()]);
  const removeBulkRow = (i: number) => setBulkRows(rows => rows.filter((_, idx) => idx !== i));

  // Parses pasted lines like "email, display name, role, ae_code" (comma or tab
  // separated) into rows — role/ae_code are optional per line, defaulting to 'user'.
  const applyPaste = () => {
    const parsed = pasteText
      .split('\n')
      .map(line => line.trim())
      .filter(Boolean)
      .map(line => {
        const parts = line.split(/\t|,/).map(p => p.trim());
        const role = (parts[2]?.toLowerCase() as AuthRole) || 'user';
        return { email: parts[0] || '', display_name: parts[1] || '', role: ['super_admin', 'admin', 'sales_lead', 'ae', 'user'].includes(role) ? role : 'user', ae_code: parts[3] || '' };
      })
      .filter(r => r.email);
    if (parsed.length) setBulkRows(parsed);
    setPasteText('');
  };

  const submitBulk = () => {
    const rows = bulkRows
      .filter(r => r.email.trim() && r.display_name.trim())
      .map(r => ({ ...r, email: r.email.trim(), display_name: r.display_name.trim(), ae_code: r.role === 'ae' ? (r.ae_code || '').trim() : null }));
    if (!rows.length) return;
    bulkCreateMutation.mutate(rows);
  };

  return (
    <div className="flex-1 overflow-y-auto bg-background relative">
      {isFetching && <div className="h-0.5 bg-gradient-to-r from-blue-400 via-indigo-500 to-blue-600 animate-pulse w-full sticky top-0 z-50" />}

      <div className="max-w-[1600px] mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-6">

        <div>
          <h1 className="text-xl sm:text-2xl font-bold text-foreground tracking-tight">Users</h1>
          <p className="mt-1 text-sm text-muted-foreground">Manage who can access Customer 360 and what they can do. New users set their own password via a one-time link — nobody types it for them.</p>
        </div>

        <PendingApprovals aeList={aeList || []} />

        {data && data.smtp_configured === false && (
          <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs font-semibold text-amber-800">
            Email sending is not configured on the server (SMTP), so setup and alert emails will show as failed. Setup links can still be copied by hand.
          </div>
        )}

        {emailResult && (
          <div className={`rounded-xl border px-4 py-3 text-xs space-y-2 ${emailResult.sent ? 'border-emerald-200 bg-emerald-50' : 'border-rose-200 bg-rose-50'}`}>
            <div className="flex items-start justify-between gap-3">
              <span className={`font-semibold ${emailResult.sent ? 'text-emerald-800' : 'text-rose-800'}`}>
                {emailResult.sent
                  ? `Setup email sent to ${emailResult.email}.`
                  : `Setup email to ${emailResult.email} was not sent${emailResult.smtpConfigured ? ' (the mail server refused it)' : ' (SMTP not configured)'}. Copy the link below and send it yourself:`}
              </span>
              <button onClick={() => setEmailResult(null)} className="text-slate-400 hover:text-slate-700"><X size={14} /></button>
            </div>
            {!emailResult.sent && <CopyLinkRow link={emailResult.link} />}
          </div>
        )}

        <Card className="overflow-hidden">
          <CardHeader className="flex flex-col gap-3 space-y-0 border-b border-border p-4 lg:flex-row lg:items-center lg:justify-between">
            <div className="flex flex-1 flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center">
              <div className="relative w-full sm:max-w-xs">
                <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={e => { setSearchQuery(e.target.value); setPage(1); }}
                  placeholder="Search by name or email..."
                  className="h-9 w-full rounded-md border border-input bg-background pl-9 pr-3 text-sm text-foreground outline-none focus:border-ring placeholder:text-muted-foreground"
                />
              </div>
              <select value={roleFilter} onChange={e => { setRoleFilter(e.target.value); setPage(1); }} className={FILTER_CLASS}>
                <option value="">All Roles</option>
                {Object.entries(ROLE_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
              <select value={statusFilter} onChange={e => { setStatusFilter(e.target.value); setPage(1); }} className={FILTER_CLASS}>
                <option value="">All Statuses</option>
                <option value="active">Active</option>
                <option value="inactive">Inactive</option>
              </select>
              {(searchQuery || roleFilter || statusFilter) && (
                <Button variant="ghost" size="sm" className="h-9 text-destructive" onClick={() => { setSearchQuery(''); setRoleFilter(''); setStatusFilter(''); setPage(1); }}>
                  <X size={14} className="mr-1" /> Clear
                </Button>
              )}
            </div>
            <div className="flex items-center gap-2">
              <Button variant="outline" size="sm" onClick={openBulkModal}><UsersIcon size={14} className="mr-2" /> Add Users (Bulk)</Button>
              <Button size="sm" onClick={openAddModal}><Plus size={14} className="mr-2" /> Add User</Button>
            </div>
          </CardHeader>
          <CardContent className="p-0 min-h-[320px]">
            <Table>
              <TableHeader>
                <TableRow className="bg-muted/50 hover:bg-muted/50">
                  <TableHead className={HEAD_CLASS}>User</TableHead>
                  <TableHead className={HEAD_CLASS}>Role</TableHead>
                  <TableHead className={`${HEAD_CLASS} hidden xl:table-cell`}>Status</TableHead>
                  <TableHead className={HEAD_CLASS}>Checklist</TableHead>
                  <TableHead className={HEAD_CLASS}>Emails</TableHead>
                  <TableHead className={`${HEAD_CLASS} hidden xl:table-cell`}>Last Login</TableHead>
                  <TableHead className={`${HEAD_CLASS} hidden 2xl:table-cell`}>Joined</TableHead>
                  <TableHead className={`${HEAD_CLASS} text-right`}>Actions</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {isLoading ? (
                  [...Array(6)].map((_, i) => (
                    <TableRow key={i} className="animate-pulse">
                      <TableCell className="p-4"><div className="flex items-center gap-3"><div className="size-10 rounded-full bg-muted" /><div className="h-4 bg-muted rounded w-40" /></div></TableCell>
                      {[14, 30, 36].map((w, j) => <TableCell key={j} className="p-4"><div className="h-4 bg-muted rounded" style={{ width: w * 4 }} /></TableCell>)}
                    </TableRow>
                  ))
                ) : items.length === 0 ? (
                  <TableRow>
                    <TableCell colSpan={8} className="px-5 py-20 text-center text-muted-foreground">
                      No users match this filter.
                    </TableCell>
                  </TableRow>
                ) : (
                  items.map(u => (
                    <TableRow key={u.id} className="hover:bg-muted/30">
                      <TableCell className="p-4">
                        <div className="flex items-center gap-3">
                          <Avatar className="size-10">
                            <AvatarFallback className="bg-primary/10 text-primary font-semibold">{getInitials(u.display_name || u.email)}</AvatarFallback>
                          </Avatar>
                          <div className="min-w-0">
                            <div className="font-medium text-foreground">
                              {u.display_name}
                              {u.id === currentUser?.id && <span className="ml-1.5 text-[11px] font-semibold text-muted-foreground uppercase">(you)</span>}
                              {u.is_locked && <LockedBadge />}
                            </div>
                            <div className="text-sm text-muted-foreground truncate max-w-[10rem] xl:max-w-[13rem]" title={u.email}>{u.email}</div>
                          </div>
                        </div>
                      </TableCell>
                      <TableCell className="px-3 py-3"><RoleBadge role={u.role} /></TableCell>
                      <TableCell className="hidden xl:table-cell px-3 py-3 whitespace-nowrap"><StatusBadge isActive={u.is_active} hasPassword={u.has_password} /></TableCell>
                      <TableCell className="px-3 py-3"><ChecklistCell user={u} /></TableCell>
                      <TableCell className="px-3 py-3"><EmailCell user={u} /></TableCell>
                      <TableCell className="hidden xl:table-cell px-3 py-3 text-sm font-medium text-foreground whitespace-nowrap">{fmtLastLogin(u.last_login_at)}</TableCell>
                      <TableCell className="hidden 2xl:table-cell px-3 py-3 text-sm text-muted-foreground whitespace-nowrap">{new Date(u.created_at).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })}</TableCell>
                      <TableCell className="px-3 py-3 text-right">
                        <DropdownMenu open={showRowMenuId === u.id} onOpenChange={(open) => setShowRowMenuId(open ? u.id : null)}>
                          <DropdownMenuTrigger asChild>
                            <Button variant="ghost" size="sm" className="h-8 px-3 text-xs">
                              Actions <ChevronDown size={14} className="ml-1" />
                            </Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent align="end" className="w-52 rounded-xl shadow-xl py-1">
                            <DropdownMenuItem onClick={() => openEditModal(u)} className="px-3 py-1.5 text-xs font-semibold text-slate-700 gap-2 cursor-pointer">
                              <KeyRound size={13} /> Edit
                            </DropdownMenuItem>
                            <DropdownMenuItem onClick={() => { setPasswordTarget(u); setPasswordError(''); setShowRowMenuId(null); }} className="px-3 py-1.5 text-xs font-semibold text-slate-700 gap-2 cursor-pointer">
                              <Lock size={13} /> Set Password
                            </DropdownMenuItem>
                            {u.is_active && !u.pending_approval && (
                              <DropdownMenuItem
                                disabled={sendSetupEmailMutation.isPending}
                                onClick={() => {
                                  const note = u.has_password ? ' They already have a password; it keeps working until they use the new link.' : '';
                                  if (confirm(`Email a new setup link to ${u.email}?${note}`)) sendSetupEmailMutation.mutate(u);
                                }}
                                className="px-3 py-1.5 text-xs font-semibold text-slate-700 gap-2 cursor-pointer"
                              >
                                <Mail size={13} /> Email setup link
                              </DropdownMenuItem>
                            )}
                            {u.is_locked && (
                              <DropdownMenuItem onClick={() => unlockMutation.mutate(u.id)} className="px-3 py-1.5 text-xs font-semibold text-emerald-600 gap-2 cursor-pointer">
                                <LockOpen size={13} /> Unlock
                              </DropdownMenuItem>
                            )}
                            {u.id !== currentUser?.id && (
                              <DropdownMenuItem
                                onClick={() => toggleActive(u)}
                                className={`px-3 py-1.5 text-xs font-semibold gap-2 cursor-pointer ${u.is_active ? 'text-rose-600' : 'text-emerald-600'}`}
                              >
                                {u.is_active ? <><UserX size={13} /> Deactivate</> : <><UserCheck size={13} /> Reactivate</>}
                              </DropdownMenuItem>
                            )}
                          </DropdownMenuContent>
                        </DropdownMenu>
                      </TableCell>
                    </TableRow>
                  ))
                )}
              </TableBody>
            </Table>

            {total > 0 && (
              <div className="flex flex-col gap-2 border-t border-border px-4 py-3 text-sm text-muted-foreground sm:flex-row sm:items-center sm:justify-between">
                <span>Showing <span className="font-medium text-foreground">{(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, total)}</span> of <span className="font-medium text-foreground">{total}</span> users</span>
                <div className="flex items-center gap-2">
                  <Button variant="outline" size="sm" className="h-8" disabled={page === 1} onClick={() => setPage(p => Math.max(1, p - 1))}><ChevronLeft size={14} className="mr-1" /> Previous</Button>
                  <span className="px-2 text-xs font-medium text-foreground">Page {page} of {totalPages}</span>
                  <Button variant="outline" size="sm" className="h-8" disabled={page === totalPages} onClick={() => setPage(p => Math.min(totalPages, p + 1))}>Next <ChevronRight size={14} className="ml-1" /></Button>
                </div>
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      <SetPasswordDialog
        user={passwordTarget}
        onClose={() => { setPasswordTarget(null); setPasswordError(''); }}
        onSubmit={(password) => setPasswordMutation.mutate({ id: passwordTarget!.id, password })}
        isPending={setPasswordMutation.isPending}
        error={passwordError}
      />

      {/* Single add / edit modal */}
      {isModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm">
          <div className="bg-white border border-slate-200 rounded-xl shadow-2xl w-full max-w-md p-6">
            <div className="flex items-center justify-between mb-4">
              <h2 className="text-lg font-bold text-slate-800">{modalMode === 'add' ? 'Add New User' : 'Edit User'}</h2>
              <button onClick={() => setIsModalOpen(false)} className="text-slate-400 hover:text-slate-600 transition-colors">
                <X size={20} />
              </button>
            </div>

            {modalMode === 'add' && createdLink ? (
              <div className="space-y-4">
                <div className="flex items-center gap-2 text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-lg px-3 py-2 text-xs font-semibold">
                  <Check size={14} /> User created. Send them this one-time setup link so they can create their own password.
                </div>
                <CopyLinkRow link={createdLink} />
                <div className="flex justify-end pt-2">
                  <button onClick={() => setIsModalOpen(false)} className="px-4 py-2 bg-primary hover:bg-blue-700 text-white text-sm font-bold rounded-lg transition-colors">Done</button>
                </div>
              </div>
            ) : (
              <>
                <div className="space-y-4">
                  <div>
                    <label htmlFor="user-email" className="block text-xs font-bold text-slate-500 uppercase tracking-wide mb-1.5">Email *</label>
                    <input id="user-email" type="email" value={modalForm.email} onChange={e => setModalForm(f => ({ ...f, email: e.target.value }))} className="w-full h-10 px-3 bg-slate-50 border border-slate-200 rounded-lg text-sm text-slate-800 outline-none focus:border-primary" placeholder="name@company.com" />
                    {modalMode === 'edit' && <p className="text-[11px] text-slate-500 mt-1">They sign in with this email, and alerts and reports go to it. Their password stays the same.</p>}
                  </div>
                  <div>
                    <label className="block text-xs font-bold text-slate-500 uppercase tracking-wide mb-1.5">Display Name *</label>
                    <input type="text" value={modalForm.display_name} onChange={e => setModalForm(f => ({ ...f, display_name: e.target.value }))} className="w-full h-10 px-3 bg-slate-50 border border-slate-200 rounded-lg text-sm text-slate-800 outline-none focus:border-primary" placeholder="e.g. Jane Doe" />
                  </div>
                  <div>
                    <label className="block text-xs font-bold text-slate-500 uppercase tracking-wide mb-1.5">Role</label>
                    <select
                      value={modalForm.role}
                      onChange={e => setModalForm(f => ({ ...f, role: e.target.value as AuthRole }))}
                      disabled={modalMode === 'edit' && modalForm.id === currentUser?.id}
                      className="w-full h-10 px-3 bg-slate-50 border border-slate-200 rounded-lg text-sm text-slate-800 outline-none focus:border-primary disabled:opacity-50"
                    >
                      <option value="user">User</option>
                      <option value="ae">AE — own data only, no Profitability</option>
                      <option value="sales_lead">Sales Lead — everything except Data Integration/Administration</option>
                      <option value="admin">Admin — everything except Data Integration/Administration</option>
                      <option value="super_admin">Super Admin — full access, including Data Integration/Administration</option>
                    </select>
                  </div>
                  {modalForm.role === 'ae' && (
                    <div>
                      <label className="block text-xs font-bold text-slate-500 uppercase tracking-wide mb-1.5">AE Code *</label>
                      <select
                        value={modalForm.ae_code}
                        onChange={e => setModalForm(f => ({ ...f, ae_code: e.target.value }))}
                        className="w-full h-10 px-3 bg-slate-50 border border-slate-200 rounded-lg text-sm text-slate-800 outline-none focus:border-primary"
                      >
                        <option value="">Select an AE…</option>
                        {(aeList || []).map(ae => (
                          <option key={ae.ae_code} value={ae.ae_code}>{ae.ae_code}{ae.display_name ? ` — ${ae.display_name}` : ''}</option>
                        ))}
                      </select>
                      <p className="text-[11px] text-slate-500 mt-1">This is what scopes the account to its own data — the same code used on shipments/customers (Rankings, AE Performance).</p>
                    </div>
                  )}

                  {modalMode === 'edit' && (
                    <div className="flex items-center justify-between py-2 border border-slate-200 rounded-lg px-3 bg-slate-50">
                      <div>
                        <div className="text-xs font-bold text-slate-700">Email alerts</div>
                        <div className="text-[11px] text-slate-500 mt-0.5">Tier alerts, breach notifications, and weekly reports</div>
                      </div>
                      <button
                        type="button"
                        onClick={() => setModalForm(f => ({ ...f, email_alerts_enabled: !f.email_alerts_enabled }))}
                        className={`relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors focus:outline-none ${modalForm.email_alerts_enabled ? 'bg-primary' : 'bg-slate-300'}`}
                      >
                        <span className={`pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform ${modalForm.email_alerts_enabled ? 'translate-x-4' : 'translate-x-0'}`} />
                      </button>
                    </div>
                  )}
                  {modalMode === 'edit' && (
                    <div>
                      <label className="block text-xs font-bold text-slate-500 uppercase tracking-wide mb-1.5">Password</label>
                      {editSetupLink ? (
                        <CopyLinkRow link={editSetupLink} />
                      ) : (
                        <button
                          type="button"
                          onClick={() => setupLinkMutation.mutate(modalForm.id)}
                          disabled={setupLinkMutation.isPending}
                          className="w-full h-10 px-3 bg-slate-50 border border-slate-200 rounded-lg text-xs font-bold text-slate-700 hover:bg-slate-100 transition-colors flex items-center justify-center gap-2 disabled:opacity-50"
                        >
                          <KeyRound size={13} /> {setupLinkMutation.isPending ? 'Generating…' : 'Generate password setup link'}
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => {
                          const target = items.find(i => i.id === modalForm.id);
                          if (!target) return;
                          setIsModalOpen(false);
                          setPasswordError('');
                          setPasswordTarget(target);
                        }}
                        className="mt-2 w-full h-10 px-3 bg-slate-50 border border-slate-200 rounded-lg text-xs font-bold text-slate-700 hover:bg-slate-100 transition-colors flex items-center justify-center gap-2 dark:bg-slate-500/10 dark:border-slate-500/30 dark:text-slate-200"
                      >
                        <Lock size={13} /> Set a new password now
                      </button>
                      <p className="text-[11px] text-slate-500 mt-1">Send a one-time link so they choose their own password, or set one yourself (signs them out of every device).</p>
                    </div>
                  )}

                  {modalError && <p className="text-xs font-semibold text-rose-600">{modalError}</p>}
                </div>

                <div className="flex items-center justify-end gap-2 mt-6 pt-4 border-t border-slate-100">
                  <button onClick={() => setIsModalOpen(false)} className="px-4 py-2 text-sm font-semibold text-slate-600 hover:bg-slate-100 rounded-lg transition-colors">Cancel</button>
                  <button
                    onClick={submitModal}
                    disabled={createMutation.isPending || updateMutation.isPending}
                    className="px-4 py-2 bg-primary hover:bg-blue-700 text-white text-sm font-bold rounded-lg transition-colors disabled:opacity-50"
                  >
                    {modalMode === 'add' ? (createMutation.isPending ? 'Creating…' : 'Create User') : (updateMutation.isPending ? 'Saving…' : 'Save Changes')}
                  </button>
                </div>
              </>
            )}
          </div>
        </div>
      )}

      {/* Bulk add modal */}
      {isBulkOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm p-4">
          <div className="bg-white border border-slate-200 rounded-xl shadow-2xl w-full max-w-2xl max-h-[85vh] overflow-y-auto p-6">
            <div className="flex items-center justify-between mb-4">
              <h2 className="text-lg font-bold text-slate-800">Add Users (Bulk)</h2>
              <button onClick={() => setIsBulkOpen(false)} className="text-slate-400 hover:text-slate-600 transition-colors">
                <X size={20} />
              </button>
            </div>

            {bulkResults ? (
              <div className="space-y-4">
                <div className="flex items-center gap-2 text-xs font-semibold">
                  <span className="text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-full px-2.5 py-1">{bulkResults.filter(r => r.status === 'created').length} created</span>
                  {bulkResults.some(r => r.status === 'error') && (
                    <span className="text-rose-700 bg-rose-50 border border-rose-200 rounded-full px-2.5 py-1">{bulkResults.filter(r => r.status === 'error').length} failed</span>
                  )}
                </div>
                <div className="space-y-2 max-h-[45vh] overflow-y-auto pr-1">
                  {bulkResults.map(r => (
                    <div key={r.row} className="border border-slate-200 rounded-lg p-2.5">
                      <div className="flex items-center justify-between mb-1">
                        <span className="text-xs font-bold text-slate-800">{r.email}</span>
                        {r.status === 'created'
                          ? <span className="text-[11px] font-bold text-emerald-600 uppercase">Created</span>
                          : <span className="text-[11px] font-bold text-rose-600 uppercase">Failed</span>}
                      </div>
                      {r.status === 'created' && r.user?.setup_link
                        ? <CopyLinkRow link={r.user.setup_link} />
                        : <p className="text-[11px] text-rose-600">{r.error}</p>}
                    </div>
                  ))}
                </div>
                <div className="flex justify-end pt-2 border-t border-slate-100">
                  <button onClick={() => setIsBulkOpen(false)} className="px-4 py-2 bg-primary hover:bg-blue-700 text-white text-sm font-bold rounded-lg transition-colors">Done</button>
                </div>
              </div>
            ) : (
              <div className="space-y-4">
                <div className="bg-slate-50 border border-slate-200 rounded-lg p-3">
                  <label className="block text-[11px] font-bold text-slate-500 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
                    <ClipboardPaste size={12} /> Paste a list (optional) — one per line: email, name, role, ae code
                  </label>
                  <textarea
                    value={pasteText}
                    onChange={e => setPasteText(e.target.value)}
                    rows={3}
                    placeholder={'jane@company.com, Jane Doe, user\nak@company.com, Akrit K, ae, AK1'}
                    className="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg text-xs font-mono text-slate-700 outline-none focus:border-primary"
                  />
                  <button onClick={applyPaste} disabled={!pasteText.trim()} className="mt-2 text-[11px] font-bold text-primary disabled:opacity-40">Apply to rows below →</button>
                </div>

                <div className="space-y-2">
                  {bulkRows.map((row, i) => (
                    <div key={i} className="flex flex-wrap items-center gap-2 border border-slate-200 rounded-lg p-2">
                      <input type="email" value={row.email} onChange={e => updateBulkRow(i, { email: e.target.value })} placeholder="Email" className="flex-1 min-w-[160px] h-9 px-2.5 bg-slate-50 border border-slate-200 rounded-md text-xs outline-none focus:border-primary" />
                      <input type="text" value={row.display_name} onChange={e => updateBulkRow(i, { display_name: e.target.value })} placeholder="Display name" className="flex-1 min-w-[140px] h-9 px-2.5 bg-slate-50 border border-slate-200 rounded-md text-xs outline-none focus:border-primary" />
                      <select value={row.role} onChange={e => updateBulkRow(i, { role: e.target.value as AuthRole })} className="h-9 px-2 bg-slate-50 border border-slate-200 rounded-md text-xs outline-none">
                        <option value="user">User</option>
                        <option value="ae">AE</option>
                        <option value="sales_lead">Sales Lead</option>
                        <option value="admin">Admin</option>
                        <option value="super_admin">Super Admin</option>
                      </select>
                      {row.role === 'ae' && (
                        <select value={row.ae_code || ''} onChange={e => updateBulkRow(i, { ae_code: e.target.value })} className="h-9 px-2 bg-slate-50 border border-slate-200 rounded-md text-xs outline-none">
                          <option value="">AE code…</option>
                          {(aeList || []).map(ae => <option key={ae.ae_code} value={ae.ae_code}>{ae.ae_code}</option>)}
                        </select>
                      )}
                      <button onClick={() => removeBulkRow(i)} disabled={bulkRows.length <= 1} className="p-1.5 text-slate-400 hover:text-rose-600 disabled:opacity-30">
                        <Trash2 size={14} />
                      </button>
                    </div>
                  ))}
                </div>
                <button onClick={addBulkRow} className="text-xs font-bold text-primary flex items-center gap-1"><Plus size={13} /> Add row</button>

                <div className="flex items-center justify-end gap-2 pt-4 border-t border-slate-100">
                  <button onClick={() => setIsBulkOpen(false)} className="px-4 py-2 text-sm font-semibold text-slate-600 hover:bg-slate-100 rounded-lg transition-colors">Cancel</button>
                  <button
                    onClick={submitBulk}
                    disabled={bulkCreateMutation.isPending || !bulkRows.some(r => r.email.trim() && r.display_name.trim())}
                    className="px-4 py-2 bg-primary hover:bg-blue-700 text-white text-sm font-bold rounded-lg transition-colors disabled:opacity-50"
                  >
                    {bulkCreateMutation.isPending ? 'Creating…' : `Create ${bulkRows.filter(r => r.email.trim() && r.display_name.trim()).length || ''} Users`}
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
