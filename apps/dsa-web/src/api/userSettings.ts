import apiClient from './index';

export type ModelSettings = {
  configured: boolean;
  provider: string;
  model: string;
  apiBase: string;
  apiKeyMasked: string;
  updatedAt: string | null;
  allowedProviders: string[];
  secretStoreAvailable: boolean;
};

type ModelSettingsResponse = {
  settings: ModelSettings;
};

export type ModelSettingsInput = {
  provider: string;
  model: string;
  apiBase?: string;
  apiKey?: string;
};

export const userSettingsApi = {
  async getModelSettings(): Promise<ModelSettings> {
    const { data } = await apiClient.get<ModelSettingsResponse>('/api/v1/user/model-settings');
    return data.settings;
  },

  async updateModelSettings(input: ModelSettingsInput): Promise<ModelSettings> {
    const { data } = await apiClient.put<ModelSettingsResponse>('/api/v1/user/model-settings', input);
    return data.settings;
  },

  async clearModelSettings(): Promise<ModelSettings> {
    const { data } = await apiClient.delete<ModelSettingsResponse>('/api/v1/user/model-settings');
    return data.settings;
  },
};
