import { useEffect, useState } from 'react';

export type Theme = 'light' | 'dark';

function readStoredTheme(): string | null {
  if (typeof window === 'undefined') return null;
  try {
    return window.localStorage.getItem('kelbrum-theme');
  } catch {
    return null;
  }
}

function writeStoredTheme(theme: Theme): void {
  try {
    window.localStorage.setItem('kelbrum-theme', theme);
  } catch {
    // Ignore storage errors when third-party or private storage access is blocked.
  }
}

function getInitialTheme(): Theme {
  const stored = readStoredTheme();
  if (stored === 'dark') return 'dark';
  if (stored === 'light') return 'light';
  if (typeof document !== 'undefined' && document.documentElement.classList.contains('dark')) return 'dark';
  if (typeof window !== 'undefined' && window.matchMedia('(prefers-color-scheme: dark)').matches) return 'dark';
  return 'light';
}

export function useTheme() {
  const [theme, setTheme] = useState<Theme>(getInitialTheme);

  useEffect(() => {
    document.documentElement.classList.toggle('dark', theme === 'dark');
  }, [theme]);

  useEffect(() => {
    if (readStoredTheme()) return undefined;

    const mediaQuery = window.matchMedia('(prefers-color-scheme: dark)');
    const handlePreferenceChange = (event: MediaQueryListEvent) => setTheme(event.matches ? 'dark' : 'light');
    mediaQuery.addEventListener('change', handlePreferenceChange);
    return () => mediaQuery.removeEventListener('change', handlePreferenceChange);
  }, []);

  function toggleTheme() {
    const nextTheme = theme === 'dark' ? 'light' : 'dark';
    const root = document.documentElement;

    root.classList.add('theme-switching');
    setTheme(nextTheme);
    writeStoredTheme(nextTheme);

    requestAnimationFrame(() => {
      requestAnimationFrame(() => root.classList.remove('theme-switching'));
    });
  }

  return { theme, toggleTheme };
}
