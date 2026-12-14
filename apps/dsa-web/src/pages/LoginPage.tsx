import type React from 'react';
import { useState, useEffect } from 'react';
import { BarChart3, Loader2 } from 'lucide-react';
import { Button, InlineAlert, Input } from '../components/common';
import { useNavigate, useSearchParams } from 'react-router-dom';
import type { ParsedApiError } from '../api/error';
import { isParsedApiError } from '../api/error';
import { useAuth } from '../hooks';

type PageMode = 'login' | 'register';

const MIN_PASSWORD_LEN = 10;

const LoginPage: React.FC = () => {
  const { login, register, passwordSet, setupState, registrationEnabled } = useAuth();
  const navigate = useNavigate();

  useEffect(() => {
    document.title = '登录 · StockAnalyser';
  }, []);

  const [searchParams] = useSearchParams();
  const rawRedirect = searchParams.get('redirect') ?? '';
  const redirect =
    rawRedirect.startsWith('/') && !rawRedirect.startsWith('//') ? rawRedirect : '/';

  const [mode, setMode] = useState<PageMode>('login');
  const [username, setUsername] = useState('');
  const [inviteCode, setInviteCode] = useState('');
  const [password, setPassword] = useState('');
  const [passwordConfirm, setPasswordConfirm] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | ParsedApiError | null>(null);

  const isFirstTime = setupState === 'no_password' || !passwordSet;
  const isRegister = mode === 'register';

  const validate = (): string | null => {
    if (isRegister && !inviteCode.trim()) {
      return '请输入邀请码';
    }
    if (isFirstTime || isRegister) {
      if (password.length < MIN_PASSWORD_LEN) {
        return `密码至少 ${MIN_PASSWORD_LEN} 位`;
      }
      if (password !== passwordConfirm) {
        return '两次输入的密码不一致';
      }
    }
    return null;
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    const validationError = validate();
    if (validationError) {
      setError(validationError);
      return;
    }
    setIsSubmitting(true);
    try {
      const result = isRegister
        ? await register(username.trim(), password, passwordConfirm, inviteCode.trim())
        : await login(
            username.trim() || 'admin',
            password,
            isFirstTime ? passwordConfirm : undefined
          );
      if (result.success) {
        navigate(redirect, { replace: true });
      } else {
        setError(result.error ?? (isRegister ? '注册失败' : '登录失败'));
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const switchMode = (nextMode: PageMode) => {
    setMode(nextMode);
    setError(null);
    setPassword('');
    setPasswordConfirm('');
  };

  const title = isFirstTime
    ? '初始化管理员账号'
    : isRegister
      ? '使用邀请码注册'
      : '欢迎回来';
  const description = isFirstTime
    ? '首次启用认证，请创建管理员账号并设置一个至少 10 位的密码。'
    : isRegister
      ? '输入管理员提供的一次性邀请码，创建属于你的账号。'
      : '输入用户名与密码以进入 StockAnalyser 工作台。';

  const submitLabel = isRegister ? '注册并登录' : isFirstTime ? '完成设置并登录' : '授权进入工作台';
  const pendingLabel = isRegister ? '注册中…' : isFirstTime ? '初始化中…' : '正在验证…';

  return (
    <div className="flex min-h-screen flex-col bg-background">
      <header className="flex items-center gap-2 px-5 py-4 sm:px-8">
        <div className="flex h-7 w-7 items-center justify-center rounded-md bg-primary text-primary-foreground">
          <BarChart3 className="h-4 w-4" />
        </div>
        <span className="text-[13px] font-semibold text-foreground">StockAnalyser</span>
      </header>

      <main className="flex flex-1 items-center justify-center px-4 pb-16">
        <div className="w-full max-w-[380px]">
          <div className="mb-6">
            <h1 className="text-[24px] font-semibold tracking-tight text-foreground">{title}</h1>
            <p className="mt-1.5 text-[13px] leading-6 text-secondary-text">{description}</p>
          </div>

          <div className="rounded-xl border border-border bg-card p-6">
            <form onSubmit={handleSubmit} className="space-y-4">
              <Input
                id="username"
                type="text"
                appearance="login"
                iconType="none"
                label="用户名"
                placeholder={isFirstTime ? '默认 admin' : '请输入用户名'}
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                disabled={isSubmitting}
                autoFocus={!isFirstTime}
                autoComplete="username"
              />

              {isRegister && (
                <Input
                  id="inviteCode"
                  type="text"
                  appearance="login"
                  iconType="key"
                  label="邀请码"
                  placeholder="XXXX-XXXX-XXXX-XXXX"
                  value={inviteCode}
                  onChange={(e) => setInviteCode(e.target.value)}
                  disabled={isSubmitting}
                  autoComplete="off"
                />
              )}

              <Input
                id="password"
                type="password"
                appearance="login"
                allowTogglePassword
                iconType="password"
                label={isFirstTime ? '管理员密码' : '登录密码'}
                placeholder={
                  isFirstTime || isRegister ? `至少 ${MIN_PASSWORD_LEN} 位密码` : '请输入密码'
                }
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                disabled={isSubmitting}
                autoFocus={isFirstTime}
                autoComplete={isFirstTime || isRegister ? 'new-password' : 'current-password'}
              />

              {(isFirstTime || isRegister) && (
                <Input
                  id="passwordConfirm"
                  type="password"
                  appearance="login"
                  allowTogglePassword
                  iconType="password"
                  label="确认密码"
                  placeholder="再次输入密码"
                  value={passwordConfirm}
                  onChange={(e) => setPasswordConfirm(e.target.value)}
                  disabled={isSubmitting}
                  autoComplete="new-password"
                />
              )}

              {error && (
                <InlineAlert
                  variant="danger"
                  message={isParsedApiError(error) ? error.message : error}
                />
              )}

              <Button
                type="submit"
                variant="primary"
                size="lg"
                className="mt-2 w-full"
                disabled={isSubmitting}
              >
                {isSubmitting ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    <span>{pendingLabel}</span>
                  </>
                ) : (
                  <span>{submitLabel}</span>
                )}
              </Button>
            </form>

            {!isFirstTime && registrationEnabled && (
              <div className="mt-4 border-t border-border pt-4 text-center">
                {isRegister ? (
                  <button
                    type="button"
                    className="text-[12px] text-secondary-text hover:text-foreground"
                    onClick={() => switchMode('login')}
                  >
                    已有账号？返回登录
                  </button>
                ) : (
                  <button
                    type="button"
                    className="text-[12px] text-secondary-text hover:text-foreground"
                    onClick={() => switchMode('register')}
                  >
                    没有账号？使用邀请码注册
                  </button>
                )}
              </div>
            )}
          </div>

          <p className="mt-5 text-center text-[11px] text-muted-text">
            仅限授权访问 · 账号与 API Key 仅保存在本地服务
          </p>
        </div>
      </main>
    </div>
  );
};

export default LoginPage;
