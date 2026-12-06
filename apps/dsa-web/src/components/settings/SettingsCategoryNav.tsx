import type React from 'react';
import { getCategoryTitleZh } from '../../utils/systemConfigI18n';
import type { SystemConfigCategorySchema, SystemConfigItem } from '../../types/systemConfig';
import { cn } from '../../utils/cn';

interface SettingsCategoryNavProps {
  categories: SystemConfigCategorySchema[];
  itemsByCategory: Record<string, SystemConfigItem[]>;
  activeCategory: string;
  onSelect: (category: string) => void;
}

export const SettingsCategoryNav: React.FC<SettingsCategoryNavProps> = ({
  categories,
  itemsByCategory,
  activeCategory,
  onSelect,
}) => {
  return (
    <nav aria-label="配置分类" className="flex gap-1 overflow-x-auto pb-1 lg:flex-col lg:overflow-visible lg:pb-0">
      {categories.map((category) => {
        const isActive = category.category === activeCategory;
        const count = (itemsByCategory[category.category] || []).length;
        const title = getCategoryTitleZh(category.category, category.title);

        return (
          <button
            key={category.category}
            type="button"
            aria-current={isActive ? 'page' : undefined}
            className={cn(
              'flex h-8 shrink-0 items-center justify-between gap-3 rounded-md px-2.5 text-left text-[13px] transition-colors',
              isActive
                ? 'bg-card font-medium text-foreground shadow-[var(--shadow-soft-card)] ring-1 ring-border'
                : 'text-secondary-text hover:bg-card/70 hover:text-foreground',
            )}
            onClick={() => onSelect(category.category)}
          >
            <span className="truncate">{title}</span>
            <span className={cn('text-[11px] tabular-nums', isActive ? 'text-primary-text' : 'text-muted-text')}>
              {count}
            </span>
          </button>
        );
      })}
    </nav>
  );
};
