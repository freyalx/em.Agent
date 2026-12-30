export type WorkbenchTheme = 'tech' | 'midnight' | 'warm';

export const DEFAULT_THEME: WorkbenchTheme = 'tech';
export const THEME_STORAGE_KEY = 'em.agent.workbench.theme';

export const workbenchThemes = [
  {
    id: 'tech',
    name: '蓝白科技',
    desc: '首页同款 · 清爽明亮',
    badge: '默认',
    swatches: ['#0055FF', '#F2F7FF', '#00B8D9'],
  },
  {
    id: 'midnight',
    name: '深海夜航',
    desc: '深海暗色 · 专注护眼',
    badge: '',
    swatches: ['#081B36', '#132F57', '#38BDF8'],
  },
  {
    id: 'warm',
    name: '暖沙纸墨',
    desc: '经典暖色 · 温润纸感',
    badge: '',
    swatches: ['#B66319', '#FFF5EA', '#405B80'],
  },
] as const;

export function isWorkbenchTheme(value: unknown): value is WorkbenchTheme {
  return workbenchThemes.some(({ id }) => id === value);
}

export function readTheme(): WorkbenchTheme {
  try {
    const stored = localStorage.getItem(THEME_STORAGE_KEY);
    return isWorkbenchTheme(stored) ? stored : DEFAULT_THEME;
  } catch {
    return DEFAULT_THEME;
  }
}

export function applyTheme(theme: WorkbenchTheme): WorkbenchTheme {
  const next = isWorkbenchTheme(theme) ? theme : DEFAULT_THEME;
  document.documentElement.dataset.theme = next;
  try {
    localStorage.setItem(THEME_STORAGE_KEY, next);
  } catch {
    // Browsers may block persistent storage. The theme still applies to this session.
  }
  return next;
}
