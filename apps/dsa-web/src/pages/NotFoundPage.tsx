import type React from 'react';
import { useEffect } from 'react';
import { Compass } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { Button } from '../components/common';

const NotFoundPage: React.FC = () => {
  const navigate = useNavigate();

  // Set page title
  useEffect(() => {
    document.title = '页面未找到 - StockAnalyser';
  }, []);

  return (
    <div className="flex min-h-[80vh] flex-col items-center justify-center px-4 text-center">
      <div className="flex h-12 w-12 items-center justify-center rounded-full bg-primary-soft text-primary-text">
        <Compass className="h-6 w-6" />
      </div>
      <p className="mt-5 font-mono text-[13px] text-muted-text">404</p>
      <h1 className="mt-1 text-[22px] font-semibold tracking-tight text-foreground">页面未找到</h1>
      <p className="mt-2 max-w-sm text-[13px] leading-6 text-secondary-text">抱歉，您访问的页面不存在或已被移动。</p>
      <Button className="mt-6" onClick={() => navigate('/agent-trace')}>
        返回链路
      </Button>
    </div>
  );
};

export default NotFoundPage;
