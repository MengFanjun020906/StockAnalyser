import { useState } from 'react';
import type React from 'react';
import { Badge, Button, FIELD_INPUT_CLASS, Select, Input } from '../common';
import type { ConfigValidationIssue, SystemConfigFieldSchema, SystemConfigItem } from '../../types/systemConfig';
import { getFieldDescriptionZh, getFieldTitleZh } from '../../utils/systemConfigI18n';
import { cn } from '../../utils/cn';

function normalizeSelectOptions(options: SystemConfigFieldSchema['options'] = []) {
  return options.map((option) => {
    if (typeof option === 'string') {
      return { value: option, label: option };
    }

    return option;
  });
}

function isMultiValueField(item: SystemConfigItem): boolean {
  const validation = (item.schema?.validation ?? {}) as Record<string, unknown>;
  return Boolean(validation.multiValue ?? validation.multi_value);
}

function parseMultiValues(value: string): string[] {
  if (!value) {
    return [''];
  }

  const values = value.split(',').map((entry) => entry.trim());
  return values.length ? values : [''];
}

function serializeMultiValues(values: string[]): string {
  return values.map((entry) => entry.trim()).join(',');
}

function inferPasswordIconType(key: string): 'password' | 'key' {
  return key.toUpperCase().includes('PASSWORD') ? 'password' : 'key';
}

interface SettingsFieldProps {
  item: SystemConfigItem;
  value: string;
  disabled?: boolean;
  onChange: (key: string, value: string) => void;
  issues?: ConfigValidationIssue[];
}

function renderFieldControl(
  item: SystemConfigItem,
  value: string,
  disabled: boolean,
  onChange: (nextValue: string) => void,
  isPasswordEditable: boolean,
  onPasswordFocus: () => void,
  controlId: string,
) {
  const schema = item.schema;
  const commonClass = FIELD_INPUT_CLASS;
  const controlType = schema?.uiControl ?? 'text';
  const isMultiValue = isMultiValueField(item);

  if (controlType === 'textarea') {
    return (
      <textarea
        id={controlId}
        className={`${commonClass} h-auto min-h-[92px] resize-y py-2 leading-6`}
        value={value}
        disabled={disabled || !schema?.isEditable}
        onChange={(event) => onChange(event.target.value)}
      />
    );
  }

  if (controlType === 'select' && schema?.options?.length) {
    return (
        <Select
          id={controlId}
          value={value}
          onChange={onChange}
          options={normalizeSelectOptions(schema.options)}
          disabled={disabled || !schema.isEditable}
          placeholder="请选择"
        />
      );
  }

  if (controlType === 'switch') {
    const checked = value.trim().toLowerCase() === 'true';
    const switchDisabled = disabled || !schema?.isEditable;
    return (
      <label className={cn('inline-flex items-center gap-2.5', switchDisabled ? 'cursor-not-allowed opacity-60' : 'cursor-pointer')}>
        <input
          id={controlId}
          type="checkbox"
          role="switch"
          className="peer sr-only"
          checked={checked}
          disabled={switchDisabled}
          onChange={(event) => onChange(event.target.checked ? 'true' : 'false')}
        />
        <span
          aria-hidden="true"
          className={cn(
            'relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors',
            'peer-focus-visible:ring-2 peer-focus-visible:ring-primary/30 peer-focus-visible:ring-offset-1',
            checked ? 'bg-primary' : 'bg-foreground/15',
          )}
        >
          <span
            className={cn(
              'inline-block h-4 w-4 rounded-full bg-white shadow-sm transition-transform',
              checked ? 'translate-x-[18px]' : 'translate-x-0.5',
            )}
          />
        </span>
        <span className="text-[13px] text-secondary-text">{checked ? '已启用' : '未启用'}</span>
      </label>
    );
  }

  if (controlType === 'password') {
    const iconType = inferPasswordIconType(item.key);

    if (isMultiValue) {
      const values = parseMultiValues(value);

      return (
        <div className="space-y-2">
          {values.map((entry, index) => (
            <div className="flex items-center gap-2" key={`${item.key}-${index}`}>
              <div className="flex-1">
                <Input
                  type="password"
                  allowTogglePassword
                  iconType={iconType}
                  id={index === 0 ? controlId : `${controlId}-${index}`}
                  readOnly={!isPasswordEditable}
                  onFocus={onPasswordFocus}
                  value={entry}
                  disabled={disabled || !schema?.isEditable}
                  onChange={(event) => {
                    const nextValues = [...values];
                    nextValues[index] = event.target.value;
                    onChange(serializeMultiValues(nextValues));
                  }}
                />
              </div>
              <Button
                type="button"
                variant="ghost"
                size="md"
                className="px-2.5 text-xs text-muted-text hover:text-danger"
                disabled={disabled || !schema?.isEditable || values.length <= 1}
                onClick={() => {
                  const nextValues = values.filter((_, rowIndex) => rowIndex !== index);
                  onChange(serializeMultiValues(nextValues.length ? nextValues : ['']));
                }}
              >
                删除
              </Button>
            </div>
          ))}

          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="secondary"
              size="sm"
              disabled={disabled || !schema?.isEditable}
              onClick={() => onChange(serializeMultiValues([...values, '']))}
            >
              添加 Key
            </Button>
          </div>
        </div>
      );
    }

    return (
      <Input
        type="password"
        allowTogglePassword
        iconType={iconType}
        id={controlId}
        readOnly={!isPasswordEditable}
        onFocus={onPasswordFocus}
        value={value}
        disabled={disabled || !schema?.isEditable}
        onChange={(event) => onChange(event.target.value)}
      />
    );
  }

  const inputType = controlType === 'number' ? 'number' : controlType === 'time' ? 'time' : 'text';

  return (
    <input
      id={controlId}
      type={inputType}
      className={commonClass}
      value={value}
      disabled={disabled || !schema?.isEditable}
      onChange={(event) => onChange(event.target.value)}
    />
  );
}

export const SettingsField: React.FC<SettingsFieldProps> = ({
  item,
  value,
  disabled = false,
  onChange,
  issues = [],
}) => {
  const schema = item.schema;
  const isMultiValue = isMultiValueField(item);
  const title = getFieldTitleZh(item.key, item.key);
  const description = getFieldDescriptionZh(item.key, schema?.description);
  const hasError = issues.some((issue) => issue.severity === 'error');
  const [isPasswordEditable, setIsPasswordEditable] = useState(false);
  const controlId = `setting-${item.key}`;

  return (
    <div className="grid grid-cols-1 gap-3 py-4 first:pt-1 last:pb-1 md:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)] md:gap-8">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-1.5">
          <label className="text-[13px] font-medium text-foreground" htmlFor={controlId}>
            {title}
          </label>
          {schema?.isSensitive ? (
            <Badge variant="history" size="sm">
              敏感
            </Badge>
          ) : null}
          {!schema?.isEditable ? (
            <Badge variant="default" size="sm">
              只读
            </Badge>
          ) : null}
        </div>
        {description ? (
          <p className="mt-1 text-xs leading-5 text-muted-text">{description}</p>
        ) : null}
        {title !== item.key ? (
          <p className="mt-1 font-mono text-[11px] text-muted-text/80">{item.key}</p>
        ) : null}
      </div>

      <div className="min-w-0">
        <div className={cn(hasError && '[&_.input-surface]:border-danger/50')}>
          {renderFieldControl(
            item,
            value,
            disabled,
            (nextValue) => onChange(item.key, nextValue),
            isPasswordEditable,
            () => setIsPasswordEditable(true),
            controlId,
          )}
        </div>

        {schema?.isSensitive ? (
          <p className="mt-1.5 text-[11px] leading-5 text-muted-text">
            敏感内容默认隐藏，点击眼睛图标查看明文。
            {isMultiValue ? ' 支持增删多个 Key。' : ''}
          </p>
        ) : null}

        {issues.length ? (
          <div className="mt-1.5 space-y-0.5">
            {issues.map((issue, index) => (
              <p
                key={`${issue.code}-${issue.key}-${index}`}
                className={issue.severity === 'error' ? 'text-xs text-danger' : 'text-xs text-warning'}
              >
                {issue.message}
              </p>
            ))}
          </div>
        ) : null}
      </div>
    </div>
  );
};
