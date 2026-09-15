import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router-dom";
import { Toaster } from "sonner";
import { ErrorBoundary } from "./components/common/ErrorBoundary";
import { router } from "./router";
import { useSettingsStore } from "./stores/settingsStore";
import "highlight.js/styles/github-dark-dimmed.min.css";
import "./index.css";

// Convert hex color to HSL for CSS variables
function hexToHSL(hex: string): string {
  hex = hex.replace('#', '');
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

// Apply custom colors with CSS overrides
function applyColorOverrides(primaryColor: string, accentColor: string) {
  if (!primaryColor?.startsWith('#')) return;
  
  const primaryDark = darkenColor(primaryColor, 15);
  const accentHex = accentColor?.startsWith('#') ? accentColor : '#10b981';
  const accentDark = darkenColor(accentHex, 15);
  
  // Create/update dynamic style tag
  let styleTag = document.getElementById('eaip-custom-colors');
  if (!styleTag) {
    styleTag = document.createElement('style');
    styleTag.id = 'eaip-custom-colors';
    document.head.appendChild(styleTag);
  }
  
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

// Apply gradient button setting
function applyGradientSettingOnInit(useGradient: boolean) {
  let styleTag = document.getElementById('eaip-gradient-settings');
  if (!styleTag) {
    styleTag = document.createElement('style');
    styleTag.id = 'eaip-gradient-settings';
    document.head.appendChild(styleTag);
  }
  
  if (useGradient) {
    styleTag.textContent = '';
  } else {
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

// Apply theme and colors immediately on app load
const initSettings = async () => {
  const stored = localStorage.getItem('eaip-settings');
  let theme: 'dark' | 'light' | 'system' = 'dark';
  let primaryColor = '#3b82f6';
  let accentColor = '#10b981';
  let productName = 'EAIP';
  let logoUrl = '';
  let useGradientButtons = true;
  
  // Get user's theme preference from localStorage (if previously set by user)
  let userHasSetTheme = false;
  if (stored) {
    try {
      const parsed = JSON.parse(stored);
      if (parsed.state?.theme) {
        theme = parsed.state.theme;
        userHasSetTheme = true;
      }
      useGradientButtons = parsed.state?.useGradientButtons ?? true;
    } catch {
      // ignore
    }
  }
  
  // ALWAYS fetch branding settings from server (admin-controlled)
  // Colors, product name, logo, default theme are set by admin and apply to everyone
  try {
    const response = await fetch('/api/v1/settings');
    if (response.ok) {
      const data = await response.json();
      primaryColor = data.primary_color || '#3b82f6';
      accentColor = data.accent_color || '#10b981';
      productName = data.product_name || 'EAIP';
      logoUrl = data.logo_url || '';
      // Use server's default theme if user hasn't explicitly set one
      if (!userHasSetTheme && data.theme) {
        theme = data.theme;
      }
    }
  } catch {
    // Use defaults if server unavailable
  }
  
  // Save combined settings to localStorage
  const newState = {
    state: {
      theme,
      primaryColor,
      accentColor,
      useGradientButtons,
      productName,
      logoUrl,
    },
    version: 0
  };
  localStorage.setItem('eaip-settings', JSON.stringify(newState));
  
  // Apply theme
  let effectiveTheme: 'dark' | 'light' = theme === 'system'
    ? (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light')
    : theme;
  
  document.documentElement.classList.add(effectiveTheme);
  document.documentElement.classList.remove(effectiveTheme === 'dark' ? 'light' : 'dark');
  
  // Apply CSS custom properties
  if (primaryColor?.startsWith('#')) {
    document.documentElement.style.setProperty('--primary', hexToHSL(primaryColor));
    document.documentElement.style.setProperty('--primary-hex', primaryColor);
  }
  if (accentColor?.startsWith('#')) {
    document.documentElement.style.setProperty('--accent', hexToHSL(accentColor));
    document.documentElement.style.setProperty('--accent-hex', accentColor);
    document.documentElement.style.setProperty('--success', hexToHSL(accentColor));
  }
  
  // Apply Tailwind class overrides
  applyColorOverrides(primaryColor, accentColor);
  
  // Apply gradient setting
  applyGradientSettingOnInit(useGradientButtons);
};

// Initialize settings then render app
initSettings().then(() => {
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <ErrorBoundary>
        <RouterProvider router={router} />
        <Toaster position="bottom-right" richColors closeButton duration={3500} />
      </ErrorBoundary>
    </StrictMode>
  );
  
  // Fetch settings again after hydration to ensure sync
  setTimeout(() => {
    useSettingsStore.getState().fetchSettings();
  }, 100);
});
