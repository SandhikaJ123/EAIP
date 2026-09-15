/**
 * Settings Store
 * 
 * Manages app settings (theme, branding) using Zustand.
 * Settings are stored server-side and cached locally.
 */

import { create } from 'zustand';
import { persist } from 'zustand/middleware';

export type Theme = 'dark' | 'light' | 'system';

interface AppSettings {
  theme: Theme;
  productName: string;
  logoUrl: string;
  primaryColor: string;
  accentColor: string;
  useGradientButtons: boolean;
}

interface SettingsState extends AppSettings {
  // Status
  isLoading: boolean;
  isSynced: boolean;
  
  // Computed
  effectiveTheme: 'dark' | 'light';
  
  // Actions
  setTheme: (theme: Theme) => Promise<void>;
  setProductName: (name: string) => Promise<void>;
  setLogoUrl: (url: string) => Promise<void>;
  setPrimaryColor: (color: string) => Promise<void>;
  setAccentColor: (color: string) => Promise<void>;
  setUseGradientButtons: (use: boolean) => void;
  resetToDefaults: () => void;
  fetchSettings: () => Promise<void>;
  syncToServer: () => Promise<void>;
}

const defaultSettings: AppSettings = {
  theme: 'dark',
  productName: 'EAIP',
  logoUrl: '',
  primaryColor: '#3b82f6', // blue-500
  accentColor: '#10b981', // emerald-500
  useGradientButtons: true, // Enable gradient buttons by default
};

function getSystemTheme(): 'dark' | 'light' {
  if (typeof window !== 'undefined') {
    return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  }
  return 'dark';
}

function computeEffectiveTheme(theme: Theme): 'dark' | 'light' {
  if (theme === 'system') {
    return getSystemTheme();
  }
  return theme;
}

function applyTheme(theme: 'dark' | 'light') {
  if (typeof document !== 'undefined') {
    const root = document.documentElement;
    if (theme === 'dark') {
      root.classList.add('dark');
      root.classList.remove('light');
    } else {
      root.classList.add('light');
      root.classList.remove('dark');
    }
  }
}

// Convert hex color to HSL for CSS variables
function hexToHSL(hex: string): string {
  // Remove # if present
  hex = hex.replace('#', '');
  
  // Parse hex to RGB
  const r = parseInt(hex.substring(0, 2), 16) / 255;
  const g = parseInt(hex.substring(2, 4), 16) / 255;
  const b = parseInt(hex.substring(4, 6), 16) / 255;
  
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  let h = 0, s = 0;
  const l = (max + min) / 2;
  
  if (max !== min) {
    const d = max - min;
    s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
    switch (max) {
      case r: h = ((g - b) / d + (g < b ? 6 : 0)) / 6; break;
      case g: h = ((b - r) / d + 2) / 6; break;
      case b: h = ((r - g) / d + 4) / 6; break;
    }
  }
  
  return `${Math.round(h * 360)} ${Math.round(s * 100)}% ${Math.round(l * 100)}%`;
}

// Darken a hex color by a percentage
function darkenColor(hex: string, percent: number): string {
  hex = hex.replace('#', '');
  const r = Math.max(0, Math.floor(parseInt(hex.substring(0, 2), 16) * (1 - percent / 100)));
  const g = Math.max(0, Math.floor(parseInt(hex.substring(2, 4), 16) * (1 - percent / 100)));
  const b = Math.max(0, Math.floor(parseInt(hex.substring(4, 6), 16) * (1 - percent / 100)));
  return `#${r.toString(16).padStart(2, '0')}${g.toString(16).padStart(2, '0')}${b.toString(16).padStart(2, '0')}`;
}

// Apply custom colors to CSS variables and override Tailwind classes
function applyColors(primaryColor: string, accentColor: string) {
  if (typeof document !== 'undefined') {
    const root = document.documentElement;
    
    // Apply primary color
    if (primaryColor && primaryColor.startsWith('#')) {
      root.style.setProperty('--primary', hexToHSL(primaryColor));
      root.style.setProperty('--primary-hex', primaryColor);
      
      // Generate darker variant for hover
      const primaryDark = darkenColor(primaryColor, 15);
      
      // Create/update dynamic style tag to override Tailwind blue classes
      let styleTag = document.getElementById('eaip-custom-colors');
      if (!styleTag) {
        styleTag = document.createElement('style');
        styleTag.id = 'eaip-custom-colors';
        document.head.appendChild(styleTag);
      }
      
      // Override common blue button patterns with primary color
      const accentHex = accentColor && accentColor.startsWith('#') ? accentColor : '#10b981';
      const accentDark = darkenColor(accentHex, 15);
      
      styleTag.textContent = `
        /* Primary color overrides */
        .bg-blue-500 { background-color: ${primaryColor} !important; color: white !important; }
        .bg-blue-600 { background-color: ${primaryDark} !important; color: white !important; }
        .hover\\:bg-blue-600:hover { background-color: ${primaryDark} !important; }
        .bg-blue-500\\/10 { background-color: ${primaryColor}1a !important; }
        .bg-blue-500\\/20 { background-color: ${primaryColor}33 !important; }
        .border-blue-500 { border-color: ${primaryColor} !important; }
        .border-blue-500\\/30 { border-color: ${primaryColor}4d !important; }
        .border-blue-500\\/50 { border-color: ${primaryColor}80 !important; }
        .text-blue-400 { color: ${primaryColor} !important; }
        .text-blue-500 { color: ${primaryColor} !important; }
        .ring-blue-500 { --tw-ring-color: ${primaryColor} !important; }
        .focus\\:ring-blue-500:focus { --tw-ring-color: ${primaryColor} !important; }
        
        /* Accent/success color overrides */
        .bg-emerald-500 { background-color: ${accentHex} !important; color: white !important; }
        .bg-emerald-600 { background-color: ${accentDark} !important; color: white !important; }
        .hover\\:bg-emerald-600:hover { background-color: ${accentDark} !important; }
        .text-emerald-400 { color: ${accentHex} !important; }
        .text-emerald-500 { color: ${accentHex} !important; }
        .bg-emerald-500\\/20 { background-color: ${accentHex}33 !important; }
        
        /* Gradient buttons - ensure white text */
        .from-blue-500 { --tw-gradient-from: ${primaryColor} !important; }
        .to-cyan-400 { --tw-gradient-to: ${accentHex} !important; }
        .bg-gradient-to-r.from-blue-500,
        .bg-gradient-to-br.from-blue-500,
        [class*="bg-gradient-to-r"][class*="from-blue-500"],
        [class*="bg-gradient-to-br"][class*="from-blue-500"] {
          color: white !important;
        }
      `;
    }
    
    // Apply accent color to CSS variables
    if (accentColor && accentColor.startsWith('#')) {
      root.style.setProperty('--accent', hexToHSL(accentColor));
      root.style.setProperty('--accent-hex', accentColor);
      root.style.setProperty('--success', hexToHSL(accentColor));
    }
  }
}

// Apply gradient button setting
function applyGradientSetting(useGradient: boolean) {
  if (typeof document === 'undefined') return;
  
  let styleTag = document.getElementById('eaip-gradient-settings');
  if (!styleTag) {
    styleTag = document.createElement('style');
    styleTag.id = 'eaip-gradient-settings';
    document.head.appendChild(styleTag);
  }
  
  if (useGradient) {
    // Enable gradients (default behavior)
    styleTag.textContent = '';
  } else {
    // Disable gradients - convert to solid primary color with white text
    styleTag.textContent = `
      /* Disable gradient buttons - use solid primary color with white text */
      .bg-gradient-to-r.from-blue-500.to-cyan-400,
      .bg-gradient-to-r.from-blue-500,
      [class*="bg-gradient-to-r"][class*="from-blue-500"] {
        background-image: none !important;
        background-color: var(--primary-hex, #3b82f6) !important;
        color: white !important;
      }
      .bg-gradient-to-br.from-blue-500,
      [class*="bg-gradient-to-br"][class*="from-blue-500"] {
        background-image: none !important;
        background-color: var(--primary-hex, #3b82f6) !important;
        color: white !important;
      }
      .bg-gradient-to-r.from-blue-500.to-cyan-400:hover,
      [class*="bg-gradient-to-r"][class*="from-blue-500"]:hover {
        filter: brightness(0.9);
      }
    `;
  }
}

// API helper
async function fetchFromAPI(endpoint: string, options?: RequestInit) {
  const token = localStorage.getItem('eaip_access_token');
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
  };
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }
  
  const response = await fetch(`/api/v1/settings${endpoint}`, {
    ...options,
    headers: { ...headers, ...options?.headers },
  });
  
  if (!response.ok) {
    throw new Error(`API error: ${response.status}`);
  }
  
  return response.json();
}

export const useSettingsStore = create<SettingsState>()(
  persist(
    (set, get) => ({
      ...defaultSettings,
      isLoading: false,
      isSynced: false,
      effectiveTheme: computeEffectiveTheme(defaultSettings.theme),

      fetchSettings: async () => {
        set({ isLoading: true });
        try {
          // Try to get user-specific settings first (if logged in)
          const token = localStorage.getItem('eaip_access_token');
          const currentState = get();
          let data;
          let hasUserSpecificTheme = false;
          
          if (token) {
            try {
              data = await fetchFromAPI('/user');
              // Check if user has explicitly saved their theme preference
              hasUserSpecificTheme = !!data.theme && data.theme !== 'dark'; // user customized
            } catch {
              // Fallback to global settings
              data = await fetchFromAPI('');
            }
          } else {
            // Not logged in - fetch global app settings (branding + default theme)
            data = await fetchFromAPI('');
          }
          
          // Theme priority:
          // 1. User's saved theme (if logged in and has one)
          // 2. Server's default theme (set by admin)
          // 3. Current localStorage theme (for returning users)
          let theme: Theme;
          if (hasUserSpecificTheme) {
            theme = data.theme as Theme;
          } else if (data.theme) {
            // Use server's default theme for new users
            theme = data.theme as Theme;
          } else {
            theme = currentState.theme;
          }
          
          const effectiveTheme = computeEffectiveTheme(theme);
          const primaryColor = data.primary_color || '#3b82f6';
          const accentColor = data.accent_color || '#10b981';
          
          applyTheme(effectiveTheme);
          applyColors(primaryColor, accentColor);
          
          set({
            theme,
            productName: data.product_name || 'EAIP',
            logoUrl: data.logo_url || '',
            primaryColor,
            accentColor,
            effectiveTheme,
            isSynced: true,
            isLoading: false,
          });
        } catch (error) {
          console.warn('Failed to fetch settings from server, using cached values');
          set({ isLoading: false });
        }
      },

      syncToServer: async () => {
        const state = get();
        const token = localStorage.getItem('eaip_access_token');
        if (!token) return;
        
        try {
          // Sync user settings (theme)
          await fetchFromAPI('/user', {
            method: 'PUT',
            body: JSON.stringify({ theme: state.theme }),
          });
          set({ isSynced: true });
        } catch (error) {
          console.warn('Failed to sync settings to server');
        }
      },

      setTheme: async (theme: Theme) => {
        const effectiveTheme = computeEffectiveTheme(theme);
        applyTheme(effectiveTheme);
        set({ theme, effectiveTheme, isSynced: false });
        
        // Sync to server
        await get().syncToServer();
      },

      setProductName: async (productName: string) => {
        set({ productName, isSynced: false });
        // Update document title
        if (typeof document !== 'undefined') {
          document.title = `${productName} - Enterprise AI Platform`;
        }
        
        // Sync to server (admin endpoint)
        const token = localStorage.getItem('eaip_access_token');
        if (token) {
          try {
            await fetchFromAPI('', {
              method: 'PUT',
              body: JSON.stringify({ product_name: productName }),
            });
            set({ isSynced: true });
          } catch (error) {
            console.warn('Failed to save product name (admin access required)');
          }
        }
      },

      setLogoUrl: async (logoUrl: string) => {
        set({ logoUrl, isSynced: false });
        
        // Sync to server (admin endpoint)
        const token = localStorage.getItem('eaip_access_token');
        if (token) {
          try {
            await fetchFromAPI('', {
              method: 'PUT',
              body: JSON.stringify({ logo_url: logoUrl }),
            });
            set({ isSynced: true });
          } catch (error) {
            console.warn('Failed to save logo URL (admin access required)');
          }
        }
      },

      setPrimaryColor: async (primaryColor: string) => {
        applyColors(primaryColor, get().accentColor);
        set({ primaryColor, isSynced: false });
        
        // Sync to server (admin endpoint)
        const token = localStorage.getItem('eaip_access_token');
        if (token) {
          try {
            await fetchFromAPI('', {
              method: 'PUT',
              body: JSON.stringify({ primary_color: primaryColor }),
            });
            set({ isSynced: true });
          } catch (error) {
            console.warn('Failed to save primary color (admin access required)');
          }
        }
      },

      setAccentColor: async (accentColor: string) => {
        applyColors(get().primaryColor, accentColor);
        set({ accentColor, isSynced: false });
        
        // Sync to server (admin endpoint)
        const token = localStorage.getItem('eaip_access_token');
        if (token) {
          try {
            await fetchFromAPI('', {
              method: 'PUT',
              body: JSON.stringify({ accent_color: accentColor }),
            });
            set({ isSynced: true });
          } catch (error) {
            console.warn('Failed to save accent color (admin access required)');
          }
        }
      },

      setUseGradientButtons: (useGradientButtons: boolean) => {
        set({ useGradientButtons });
        applyGradientSetting(useGradientButtons);
      },

      resetToDefaults: () => {
        const effectiveTheme = computeEffectiveTheme(defaultSettings.theme);
        applyTheme(effectiveTheme);
        applyColors(defaultSettings.primaryColor, defaultSettings.accentColor);
        applyGradientSetting(defaultSettings.useGradientButtons);
        set({ ...defaultSettings, effectiveTheme, isSynced: false });
      },
    }),
    {
      name: 'eaip-settings',
      onRehydrateStorage: () => (state) => {
        // Apply theme and colors on rehydration from localStorage (immediate visual)
        if (state) {
          const effectiveTheme = computeEffectiveTheme(state.theme);
          applyTheme(effectiveTheme);
          applyColors(state.primaryColor, state.accentColor);
          applyGradientSetting(state.useGradientButtons ?? true);
          state.effectiveTheme = effectiveTheme;
          
          // Always fetch global app settings (branding/colors set by admin)
          // This ensures admin-configured colors apply to everyone
          state.fetchSettings();
        }
      },
    }
  )
);

// Listen for system theme changes
if (typeof window !== 'undefined') {
  window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => {
    const state = useSettingsStore.getState();
    if (state.theme === 'system') {
      const effectiveTheme = getSystemTheme();
      applyTheme(effectiveTheme);
      useSettingsStore.setState({ effectiveTheme });
    }
  });
}
