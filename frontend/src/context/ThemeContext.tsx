import React, { createContext, useContext, useEffect, useState } from 'react';

export type ThemeMode = 'oled' | 'dark' | 'midnight' | 'charcoal' | 'forest' | 'light' | 'system';

export interface ThemePresetOption {
  id: ThemeMode;
  label: string;
  description: string;
  isDark: boolean;
  swatchBg: string;
  swatchSurface: string;
  swatchBorder: string;
}

export const THEME_OPTIONS: ThemePresetOption[] = [
  {
    id: 'oled',
    label: 'OLED Pitch Black',
    description: 'True #000000 black for lowest eye strain',
    isDark: true,
    swatchBg: '#000000',
    swatchSurface: '#09090b',
    swatchBorder: '#26262f',
  },
  {
    id: 'dark',
    label: 'Studio Dark',
    description: 'Balanced graphite dark mode (default)',
    isDark: true,
    swatchBg: '#0c0d10',
    swatchSurface: '#14161c',
    swatchBorder: '#282c38',
  },
  {
    id: 'midnight',
    label: 'Midnight Navy',
    description: 'Deep slate-blue cool studio surface',
    isDark: true,
    swatchBg: '#080d1a',
    swatchSurface: '#0f172a',
    swatchBorder: '#26354d',
  },
  {
    id: 'charcoal',
    label: 'Warm Charcoal',
    description: 'Low-blue-light warm dark for long edits',
    isDark: true,
    swatchBg: '#141312',
    swatchSurface: '#1d1b19',
    swatchBorder: '#35312c',
  },
  {
    id: 'forest',
    label: 'Deep Forest',
    description: 'Calm dark green-slate night palette',
    isDark: true,
    swatchBg: '#08110e',
    swatchSurface: '#0f1b17',
    swatchBorder: '#213a31',
  },
  {
    id: 'light',
    label: 'Crisp Light',
    description: 'Clean bright daylight interface',
    isDark: false,
    swatchBg: '#fafafa',
    swatchSurface: '#ffffff',
    swatchBorder: '#e4e4e7',
  },
  {
    id: 'system',
    label: 'System Default',
    description: 'Follows your OS light/dark preference',
    isDark: true,
    swatchBg: 'linear-gradient(135deg, #0c0d10 50%, #fafafa 50%)',
    swatchSurface: '#14161c',
    swatchBorder: '#52525b',
  },
];

const VALID_THEMES = new Set<ThemeMode>(THEME_OPTIONS.map((t) => t.id));

interface ThemeContextType {
  theme: ThemeMode;
  resolvedTheme: 'dark' | 'light';
  setTheme: (theme: ThemeMode) => void;
}

const ThemeContext = createContext<ThemeContextType | undefined>(undefined);

const THEME_STORAGE_KEY = 'zezedit_theme_preference';

export const ThemeProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [theme, setThemeState] = useState<ThemeMode>(() => {
    try {
      const stored = localStorage.getItem(THEME_STORAGE_KEY) as ThemeMode | null;
      if (stored && VALID_THEMES.has(stored)) {
        return stored;
      }
    } catch {
      // ignore
    }
    return 'dark'; // Dark default for professional NLE editor
  });

  const [resolvedTheme, setResolvedTheme] = useState<'dark' | 'light'>('dark');

  useEffect(() => {
    const root = document.documentElement;

    const updateResolved = () => {
      let base: 'dark' | 'light' = 'dark';
      let appliedAttr = theme;

      if (theme === 'system') {
        base = window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
        appliedAttr = base;
      } else if (theme === 'light') {
        base = 'light';
      } else {
        base = 'dark';
      }

      setResolvedTheme(base);
      root.setAttribute('data-theme', appliedAttr);
      if (base === 'dark') {
        root.classList.add('dark');
        root.classList.remove('light');
      } else {
        root.classList.remove('dark');
        root.classList.add('light');
      }
    };

    updateResolved();

    if (theme === 'system') {
      const media = window.matchMedia('(prefers-color-scheme: dark)');
      const listener = () => updateResolved();
      media.addEventListener('change', listener);
      return () => media.removeEventListener('change', listener);
    }
  }, [theme]);

  const setTheme = (newTheme: ThemeMode) => {
    setThemeState(newTheme);
    try {
      localStorage.setItem(THEME_STORAGE_KEY, newTheme);
    } catch {
      // ignore
    }
  };

  return (
    <ThemeContext.Provider value={{ theme, resolvedTheme, setTheme }}>
      {children}
    </ThemeContext.Provider>
  );
};

const DEFAULT_THEME_CONTEXT: ThemeContextType = {
  theme: 'dark',
  resolvedTheme: 'dark',
  setTheme: () => {},
};

export const useTheme = (): ThemeContextType => {
  const ctx = useContext(ThemeContext);
  if (!ctx) {
    return DEFAULT_THEME_CONTEXT;
  }
  return ctx;
};
