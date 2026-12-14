import type React from 'react';
import { useEffect, useState } from 'react';
import { adminApi, type AdminInvite, type AdminUser } from '../../api/admin';
import { getParsedApiError, isParsedApiError, type ParsedApiError } from '../../api/error';
import { Badge, Button, Input } from '../common';
import { SettingsAlert } from './SettingsAlert';
import { SettingsSectionCard } from './SettingsSectionCard';

function formatTime(value: string | null): string {
  if (!value) {
    return '-';
  }
  return new Date(value).toLocaleString();
}

export const UserManagementCard: React.FC = () => {
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [invites, setInvites] = useState<AdminInvite[]>([]);
  const [note, setNote] = useState('');
  const [ttlHours, setTtlHours] = useState('24');
  const [maxUses, setMaxUses] = useState('1');
  const [createdCode, setCreatedCode] = useState<string | null>(null);
  const [busyUserId, setBusyUserId] = useState<number | null>(null);
  const [isCreating, setIsCreating] = useState(false);
  const [error, setError] = useState<string | ParsedApiError | null>(null);

  const load = async () => {
    setError(null);
    try {
      const [nextUsers, nextInvites] = await Promise.all([adminApi.listUsers(), adminApi.listInvites()]);
      setUsers(nextUsers);
      setInvites(nextInvites);
    } catch (err: unknown) {
      setError(getParsedApiError(err));
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const handleToggleUser = async (user: AdminUser) => {
    const action = user.is_active ? '禁用' : '启用';
    if (!window.confirm(`确定${action}账号 ${user.username}？禁用后该用户的会话会立即失效。`)) {
      return;
    }
    setBusyUserId(user.id);
    setError(null);
    try {
      await adminApi.setUserActive(user.id, !user.is_active);
      await load();
    } catch (err: unknown) {
      setError(getParsedApiError(err));
    } finally {
      setBusyUserId(null);
    }
  };

  const handleCreateInvite = async (event: React.FormEvent) => {
    event.preventDefault();
    setIsCreating(true);
    setError(null);
    setCreatedCode(null);
    try {
      const created = await adminApi.createInvite({
        note: note.trim() || undefined,
        ttlHours: Number(ttlHours) || 24,
        maxUses: Number(maxUses) || 1,
      });
      setCreatedCode(created.code);
      setNote('');
      await load();
    } catch (err: unknown) {
      setError(getParsedApiError(err));
    } finally {
      setIsCreating(false);
    }
  };

  const handleRevoke = async (invite: AdminInvite) => {
    if (!window.confirm('确定吊销该邀请码？')) {
      return;
    }
    setError(null);
    try {
      await adminApi.revokeInvite(invite.id);
      await load();
    } catch (err: unknown) {
      setError(getParsedApiError(err));
    }
  };

  return (
    <SettingsSectionCard
      title="用户与邀请码"
      description="签发一次性邀请码邀请他人使用；被邀请人需自行填写模型 API Key。"
      actions={<Badge variant="default" size="sm">{users.length} 个账号</Badge>}
    >
      <div className="space-y-4">
        {error ? (
          isParsedApiError(error) ? (
            <SettingsAlert title="操作失败" message={error.message} variant="error" />
          ) : (
            <SettingsAlert title="操作失败" message={error} variant="error" />
          )
        ) : null}

        <div className="rounded-xl border border-[var(--settings-border)] bg-[var(--settings-surface)] p-4">
          <p className="text-sm font-semibold text-foreground">账号列表</p>
          <div className="mt-3 divide-y divide-[var(--settings-border)]">
            {users.map((user) => (
              <div key={user.id} className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="space-y-1">
                  <p className="text-[13px] font-medium text-foreground">
                    {user.username}
                    <span className="ml-2 text-xs text-muted-text">{user.role === 'admin' ? '管理员' : '普通用户'}</span>
                  </p>
                  <p className="text-xs text-muted-text">最近登录：{formatTime(user.last_login_at)}</p>
                </div>
                <div className="flex items-center gap-2">
                  <Badge variant={user.is_active ? 'success' : 'default'} size="sm">
                    {user.is_active ? '已启用' : '已禁用'}
                  </Badge>
                  <Button
                    type="button"
                    variant="settings-secondary"
                    size="xsm"
                    isLoading={busyUserId === user.id}
                    onClick={() => void handleToggleUser(user)}
                  >
                    {user.is_active ? '禁用' : '启用'}
                  </Button>
                </div>
              </div>
            ))}
            {users.length === 0 ? <p className="py-3 text-xs text-muted-text">暂无账号</p> : null}
          </div>
        </div>

        <form className="rounded-xl border border-[var(--settings-border)] bg-[var(--settings-surface)] p-4" onSubmit={handleCreateInvite}>
          <p className="text-sm font-semibold text-foreground">签发邀请码</p>
          <div className="mt-3 grid gap-3 md:grid-cols-3">
            <Input
              label="备注（可选）"
              value={note}
              onChange={(event) => setNote(event.target.value)}
              placeholder="例如：给朋友的邀请"
              disabled={isCreating}
            />
            <Input
              label="有效期（小时）"
              type="number"
              value={ttlHours}
              onChange={(event) => setTtlHours(event.target.value)}
              disabled={isCreating}
            />
            <Input
              label="可注册次数"
              type="number"
              value={maxUses}
              onChange={(event) => setMaxUses(event.target.value)}
              disabled={isCreating}
            />
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <Button type="submit" variant="settings-primary" isLoading={isCreating}>
              生成邀请码
            </Button>
            <span className="text-xs text-muted-text">邀请码明文只显示一次，请立即复制发给对方。</span>
          </div>
          {createdCode ? (
            <SettingsAlert
              title="邀请码已生成"
              message={`${createdCode}（仅显示一次）`}
              variant="success"
            />
          ) : null}
        </form>

        <div className="rounded-xl border border-[var(--settings-border)] bg-[var(--settings-surface)] p-4">
          <p className="text-sm font-semibold text-foreground">邀请码记录</p>
          <div className="mt-3 divide-y divide-[var(--settings-border)]">
            {invites.map((invite) => (
              <div key={invite.id} className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="space-y-1">
                  <p className="font-mono text-[13px] text-foreground">{invite.codeHint || '（无提示位）'}</p>
                  <p className="text-xs text-muted-text">
                    剩余 {invite.remainingUses}/{invite.maxUses} 次 · 过期时间 {formatTime(invite.expiresAt)}
                    {invite.note ? ` · ${invite.note}` : ''}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <Badge variant={invite.usable ? 'success' : 'default'} size="sm">
                    {invite.usable ? '可用' : invite.revokedAt ? '已吊销' : '已失效'}
                  </Badge>
                  <Button
                    type="button"
                    variant="settings-secondary"
                    size="xsm"
                    disabled={!invite.usable}
                    onClick={() => void handleRevoke(invite)}
                  >
                    吊销
                  </Button>
                </div>
              </div>
            ))}
            {invites.length === 0 ? <p className="py-3 text-xs text-muted-text">暂无邀请码</p> : null}
          </div>
        </div>
      </div>
    </SettingsSectionCard>
  );
};
