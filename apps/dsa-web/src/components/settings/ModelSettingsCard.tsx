import type React from 'react';
import { useEffect, useState } from 'react';
import { getParsedApiError, isParsedApiError, type ParsedApiError } from '../../api/error';
import { userSettingsApi, type ModelSettings } from '../../api/userSettings';
import { Badge, Button, Input, Select } from '../common';
import { SettingsAlert } from './SettingsAlert';
import { SettingsLoading } from './SettingsLoading';
import { SettingsSectionCard } from './SettingsSectionCard';

const PROVIDER_LABELS: Record<string, string> = {
  deepseek: 'DeepSeek',
  openai: 'OpenAI / 兼容网关',
  anthropic: 'Anthropic',
  gemini: 'Google Gemini',
  openrouter: 'OpenRouter',
};

const MODEL_PLACEHOLDERS: Record<string, string> = {
  deepseek: 'deepseek-chat',
  openai: 'gpt-4o-mini',
  anthropic: 'claude-3-5-sonnet-latest',
  gemini: 'gemini-2.0-flash',
  openrouter: 'deepseek/deepseek-chat',
};

export const ModelSettingsCard: React.FC = () => {
  const [settings, setSettings] = useState<ModelSettings | null>(null);
  const [provider, setProvider] = useState('deepseek');
  const [model, setModel] = useState('');
  const [apiBase, setApiBase] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [isLoading, setIsLoading] = useState(true);
  const [isSaving, setIsSaving] = useState(false);
  const [localMode, setLocalMode] = useState(false);
  const [error, setError] = useState<string | ParsedApiError | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  const applySettings = (next: ModelSettings) => {
    setSettings(next);
    setProvider(next.provider || next.allowedProviders?.[0] || 'deepseek');
    setModel(next.model || '');
    setApiBase(next.apiBase || '');
    setApiKey('');
  };

  const load = async () => {
    setIsLoading(true);
    setError(null);
    try {
      const next = await userSettingsApi.getModelSettings();
      applySettings(next);
      setLocalMode(false);
    } catch (err: unknown) {
      const parsed = getParsedApiError(err);
      if (parsed.message.includes('本地单机模式')) {
        setLocalMode(true);
      } else {
        setError(parsed);
      }
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(null);
    setSuccessMessage(null);
    if (!model.trim()) {
      setError('请填写模型名称');
      return;
    }
    setIsSaving(true);
    try {
      const next = await userSettingsApi.updateModelSettings({
        provider,
        model: model.trim(),
        apiBase: apiBase.trim() || undefined,
        apiKey: apiKey.trim() || undefined,
      });
      applySettings(next);
      setSuccessMessage('模型配置已保存');
    } catch (err: unknown) {
      setError(getParsedApiError(err));
    } finally {
      setIsSaving(false);
    }
  };

  const handleClear = async () => {
    if (!window.confirm('确定清除当前账号的模型配置与 API Key？清除后需要重新填写才能运行分析。')) {
      return;
    }
    setIsSaving(true);
    setError(null);
    setSuccessMessage(null);
    try {
      const next = await userSettingsApi.clearModelSettings();
      applySettings(next);
      setSuccessMessage('模型配置已清除');
    } catch (err: unknown) {
      setError(getParsedApiError(err));
    } finally {
      setIsSaving(false);
    }
  };

  const allowedProviders = settings?.allowedProviders?.length
    ? settings.allowedProviders
    : Object.keys(PROVIDER_LABELS);
  const providerOptions = allowedProviders.map((value) => ({
    value,
    label: PROVIDER_LABELS[value] ?? value,
  }));
  const configured = Boolean(settings?.configured);

  return (
    <SettingsSectionCard
      title="我的模型配置"
      description="配置你自己的模型 API Key。填写后分析任务只使用你的 Key，不会消耗管理员额度。"
      actions={
        <Badge variant={configured ? 'success' : 'default'} size="sm">
          {configured ? '已配置' : '未配置'}
        </Badge>
      }
    >
      {isLoading ? (
        <SettingsLoading />
      ) : localMode ? (
        <SettingsAlert
          title="本地单机模式"
          message="当前未开启登录认证，分析任务沿用服务端环境变量中的模型配置，无需在此填写。"
          variant="warning"
        />
      ) : (
        <form className="space-y-4" onSubmit={handleSubmit}>
          <div className="grid gap-4 md:grid-cols-2">
            <Select
              label="模型提供方"
              value={provider}
              onChange={setProvider}
              options={providerOptions}
              placeholder="请选择"
              disabled={isSaving}
            />
            <Input
              label="模型名称"
              value={model}
              onChange={(event) => setModel(event.target.value)}
              placeholder={MODEL_PLACEHOLDERS[provider] ?? 'deepseek-chat'}
              disabled={isSaving}
              hint="填写提供方的模型 ID，例如 deepseek-chat"
            />
            <Input
              label="API Base（可选）"
              value={apiBase}
              onChange={(event) => setApiBase(event.target.value)}
              placeholder="https://api.deepseek.com"
              disabled={isSaving}
              hint="使用自建/兼容网关时填写；留空使用提供方默认地址"
            />
            <Input
              label="API Key"
              type="password"
              allowTogglePassword
              iconType="password"
              value={apiKey}
              onChange={(event) => setApiKey(event.target.value)}
              autoComplete="new-password"
              disabled={isSaving}
              placeholder={
                configured ? `已保存 ${settings?.apiKeyMasked ?? ''}，留空保持不变` : 'sk-...'
              }
              hint="Key 加密存储，界面与日志只显示掩码"
            />
          </div>

          {configured ? (
            <p className="text-xs leading-6 text-muted-text">
              最近更新：{settings?.updatedAt ? new Date(settings.updatedAt).toLocaleString() : '-'}
            </p>
          ) : null}

          {error ? (
            isParsedApiError(error) ? (
              <SettingsAlert title="模型配置保存失败" message={error.message} variant="error" />
            ) : (
              <SettingsAlert title="模型配置保存失败" message={error} variant="error" />
            )
          ) : null}

          {successMessage ? (
            <SettingsAlert title="操作成功" message={successMessage} variant="success" />
          ) : null}

          <div className="flex flex-wrap items-center gap-2">
            <Button type="submit" variant="settings-primary" isLoading={isSaving}>
              保存配置
            </Button>
            <Button
              type="button"
              variant="settings-secondary"
              onClick={() => void handleClear()}
              disabled={isSaving || !configured}
            >
              清除配置
            </Button>
          </div>
        </form>
      )}
    </SettingsSectionCard>
  );
};
