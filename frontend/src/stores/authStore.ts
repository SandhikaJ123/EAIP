/**
 * Auth Store
 * 
 * Manages authentication state using Zustand for EAIP.
 */

import { create } from 'zustand';
import { 
  eaipAuthApi, 
  EaipUser, 
  loadEaipTokens, 
  clearEaipTokens, 
  getEaipAccessToken 
} from '@/lib/eaipApi';

interface AuthState {
  user: EaipUser | null;
  isLoading: boolean;
  isAuthenticated: boolean;
  error: string | null;
  
  // Actions
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  checkAuth: () => Promise<void>;
  clearError: () => void;
}

export const useAuthStore = create<AuthState>((set) => ({
  user: null,
  isLoading: true,
  isAuthenticated: false,
  error: null,

  login: async (email: string, password: string) => {
    set({ isLoading: true, error: null });
    try {
      await eaipAuthApi.login({ email, password });
      const user = await eaipAuthApi.getMe();
      set({ user, isAuthenticated: true, isLoading: false });
    } catch (err) {
      set({
        error: err instanceof Error ? err.message : 'Login failed',
        isLoading: false,
      });
      throw err;
    }
  },

  logout: async () => {
    try {
      await eaipAuthApi.logout();
    } catch {
      // Ignore errors
    } finally {
      clearEaipTokens();
      set({ user: null, isAuthenticated: false });
    }
  },

  checkAuth: async () => {
    loadEaipTokens();
    const token = getEaipAccessToken();
    
    if (!token) {
      set({ isLoading: false, isAuthenticated: false });
      return;
    }

    try {
      const user = await eaipAuthApi.getMe();
      set({ user, isAuthenticated: true, isLoading: false });
    } catch {
      clearEaipTokens();
      set({ user: null, isAuthenticated: false, isLoading: false });
    }
  },

  clearError: () => set({ error: null }),
}));
