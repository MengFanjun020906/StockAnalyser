import type React from 'react';
import { useState, useEffect } from 'react';
import { BarChart3, Loader2 } from 'lucide-react';
import { Button, InlineAlert, Input } from '../components/common';
import { useNavigate, useSearchParams } from 'react-router-dom';
import type { ParsedApiError } from '../api/error';
import { isParsedApiError } from '../api/error';
import { useAuth } from '../hooks';

const LoginPage: React.FC = () => {
  const { login, passwordSet, setupState } = useAuth();
  const navigate = useNavigate();

  useEffect(() => {
    document.title = '登录 · StockAnalyser';
  }, []);

  const [searchParams] = useSearchParams();
  const rawRedirect = searchParams.get('redirect') ?? '';
  const redirect =
    rawRedirect.startsWith('/') && !rawRedirect.startsWith('//') ? rawRedirect : '/';

  const [password, setPassword] = useState('');
  const [passwordConfirm, setPasswordConfirm] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | ParsedApiError | null>(null);

  const isFirstTime = setupState === 'no_password' || !passwordSet;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (isFirstTime && password !== passwordConfirm) {
      setError('两次输入的密码不一致');
      return;
    }
    setIsSubmitting(true);
    try {
      const result = await login(password, isFirstTime ? passwordConfirm : undefined);
      if (result.success) {
        navigate(redirect, { replace: true });
      } else {
        setError(result.error ?? '登录失败');
      }
    } finally {
      setIsSubmitting(false);
    }
  };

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
            <h1 className="text-[24px] font-semibold tracking-tight text-foreground">
              {isFirstTime ? '设置访问密码' : '欢迎回来'}
            </h1>
            <p className="mt-1.5 text-[13px] leading-6 text-secondary-text">
              {isFirstTime
                ? '首次启用认证，请为工作台设置一个管理员密码。'
                : '输入密码以进入 StockAnalyser 工作台。'}
            </p>
          </div>

          <div className="rounded-xl border border-border bg-card p-6">
            <form onSubmit={handleSubmit} className="space-y-4">
              <Input
                id="password"
                type="password"
                appearance="login"
                allowTogglePassword
                iconType="password"
                label={isFirstTime ? '管理员密码' : '登录密码'}
                placeholder={isFirstTime ? '至少 6 位密码' : '请输入密码'}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                disabled={isSubmitting}
                autoFocus
                autoComplete={isFirstTime ? 'new-password' : 'current-password'}
              />

              {isFirstTime && (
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
                    <span>{isFirstTime ? '初始化中…' : '正在验证…'}</span>
                  </>
                ) : (
                  <span>{isFirstTime ? '完成设置并登录' : '授权进入工作台'}</span>
                )}
              </Button>
            </form>
          </div>

          <p className="mt-5 text-center text-[11px] text-muted-text">
            仅限授权访问 · 凭证保存在本地服务
          </p>
        </div>
      </main>
    </div>
  );
};

export default LoginPage;
