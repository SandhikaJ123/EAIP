import { useSettingsStore } from "@/stores/settingsStore";

export function useDarkMode() {
  const effectiveTheme = useSettingsStore((s) => s.effectiveTheme);
  const setTheme = useSettingsStore((s) => s.setTheme);
  
  const dark = effectiveTheme === 'dark';
  
  const toggle = () => {
    // Toggle between light and dark (skip system for simple toggle)
    setTheme(dark ? 'light' : 'dark');
  };

  return { dark, toggle };
}
