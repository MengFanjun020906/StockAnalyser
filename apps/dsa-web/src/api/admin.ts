import apiClient from './index';

export type AdminUser = {
  id: number;
  username: string;
  role: 'admin' | 'user';
  is_active: boolean;
  last_login_at: string | null;
  created_at: string | null;
};

export type AdminInvite = {
  id: number;
  codeHint: string | null;
  maxUses: number;
  usedCount: number;
  remainingUses: number;
  expiresAt: string | null;
  revokedAt: string | null;
  note: string | null;
  createdAt: string | null;
  usable: boolean;
};

export type CreatedInvite = {
  invite: AdminInvite;
  code: string;
};

export const adminApi = {
  async listUsers(): Promise<AdminUser[]> {
    const { data } = await apiClient.get<{ items: AdminUser[] }>('/api/v1/admin/users');
    return data.items;
  },

  async setUserActive(userId: number, active: boolean): Promise<void> {
    await apiClient.post(`/api/v1/admin/users/${userId}/active`, { active });
  },

  async listInvites(): Promise<AdminInvite[]> {
    const { data } = await apiClient.get<{ items: AdminInvite[] }>('/api/v1/admin/invites');
    return data.items;
  },

  async createInvite(input: { note?: string; ttlHours?: number; maxUses?: number }): Promise<CreatedInvite> {
    const { data } = await apiClient.post<CreatedInvite>('/api/v1/admin/invites', {
      note: input.note,
      ttlHours: input.ttlHours ?? 24,
      maxUses: input.maxUses ?? 1,
    });
    return data;
  },

  async revokeInvite(inviteId: number): Promise<void> {
    await apiClient.delete(`/api/v1/admin/invites/${inviteId}`);
  },
};
