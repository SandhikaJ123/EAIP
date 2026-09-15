/**
 * EAIP Login Page
 * 
 * Modern AI-themed login page with neural network background.
 */

import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuthStore } from '@/stores/authStore';
import { useSettingsStore } from '@/stores/settingsStore';
import { Brain, Eye, EyeOff, Loader2 } from 'lucide-react';

export function Login() {
  const navigate = useNavigate();
  const { login, isAuthenticated, error, clearError } = useAuthStore();
  
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);

  useEffect(() => {
    if (isAuthenticated) {
      navigate('/chat');
    }
  }, [isAuthenticated, navigate]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!email || !password) return;

    setIsSubmitting(true);
    clearError();

    try {
      await login(email, password);
      navigate('/chat');
    } catch {
      // Error is handled by store
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen relative overflow-hidden bg-background">
      {/* Neural Network Background */}
      <div className="absolute inset-0 bg-gradient-to-br from-background via-blue-950/20 dark:via-blue-950 to-background dark:from-slate-900 dark:to-slate-900">
        {/* Animated nodes */}
        <div className="absolute inset-0" style={{ opacity: 0.3 }}>
          <svg className="w-full h-full" xmlns="http://www.w3.org/2000/svg">
            <defs>
              <radialGradient id="nodeGlow" cx="50%" cy="50%" r="50%">
                <stop offset="0%" stopColor="#3b82f6" stopOpacity="0.8" />
                <stop offset="100%" stopColor="#3b82f6" stopOpacity="0" />
              </radialGradient>
            </defs>
            {/* Grid lines */}
            <g stroke="rgba(59, 130, 246, 0.1)" strokeWidth="1">
              {Array.from({ length: 20 }).map((_, i) => (
                <line key={`h${i}`} x1="0" y1={`${i * 5}%`} x2="100%" y2={`${i * 5}%`} />
              ))}
              {Array.from({ length: 20 }).map((_, i) => (
                <line key={`v${i}`} x1={`${i * 5}%`} y1="0" x2={`${i * 5}%`} y2="100%" />
              ))}
            </g>
            {/* Nodes */}
            {[
              { cx: '10%', cy: '20%', r: 4 },
              { cx: '30%', cy: '15%', r: 3 },
              { cx: '50%', cy: '30%', r: 5 },
              { cx: '70%', cy: '10%', r: 4 },
              { cx: '85%', cy: '25%', r: 3 },
              { cx: '15%', cy: '50%', r: 5 },
              { cx: '40%', cy: '60%', r: 4 },
              { cx: '60%', cy: '55%', r: 3 },
              { cx: '80%', cy: '45%', r: 4 },
              { cx: '20%', cy: '80%', r: 3 },
              { cx: '45%', cy: '85%', r: 5 },
              { cx: '75%', cy: '75%', r: 4 },
              { cx: '90%', cy: '65%', r: 3 },
            ].map((node, i) => (
              <circle key={i} cx={node.cx} cy={node.cy} r={node.r} fill="url(#nodeGlow)" className="animate-pulse" style={{ animationDelay: `${i * 0.2}s` }} />
            ))}
            {/* Connection lines */}
            <g stroke="rgba(59, 130, 246, 0.2)" strokeWidth="1">
              <line x1="10%" y1="20%" x2="30%" y2="15%" />
              <line x1="30%" y1="15%" x2="50%" y2="30%" />
              <line x1="50%" y1="30%" x2="70%" y2="10%" />
              <line x1="15%" y1="50%" x2="40%" y2="60%" />
              <line x1="40%" y1="60%" x2="60%" y2="55%" />
              <line x1="60%" y1="55%" x2="80%" y2="45%" />
              <line x1="20%" y1="80%" x2="45%" y2="85%" />
              <line x1="45%" y1="85%" x2="75%" y2="75%" />
            </g>
          </svg>
        </div>

        {/* Glowing orbs */}
        <div className="absolute top-20 left-20 w-96 h-96 bg-blue-500/20 rounded-full blur-3xl animate-pulse" />
        <div className="absolute bottom-20 right-20 w-80 h-80 bg-purple-500/20 rounded-full blur-3xl animate-pulse" style={{ animationDelay: '1s' }} />
        <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[600px] h-[600px] bg-cyan-500/10 rounded-full blur-3xl" />
      </div>

      {/* Login Card */}
      <div className="relative z-10 min-h-screen flex items-center justify-center p-4">
        <div className="w-full max-w-md">
          {/* Logo */}
          

          {/* Card */}
          <div className="bg-card/80 backdrop-blur-xl rounded-2xl border border-border p-8 shadow-2xl">
          <div className="text-center mb-8">
            {useSettingsStore.getState().logoUrl ? (
              <img
                src={useSettingsStore.getState().logoUrl}
                alt="Logo"
                className="w-20 h-20 object-contain mx-auto mb-4"
              />
            ) : (
              <div className="inline-flex items-center justify-center w-20 h-20 rounded-2xl bg-gradient-to-br from-blue-500 to-cyan-400 shadow-lg shadow-blue-500/30 mb-4">
                <Brain className="w-10 h-10 text-white" />
              </div>
            )}
            <h1 className="text-3xl font-bold text-foreground mb-2">{useSettingsStore.getState().productName || 'EAIP'}</h1>
            <p className="text-muted-foreground">Enterprise AI Intelligence Platform</p>
          </div>

            <form onSubmit={handleSubmit} className="space-y-5">
              {/* Email */}
              <div>
                <label htmlFor="email" className="block text-sm font-medium text-muted-foreground mb-2">
                  Email
                </label>
                <input
                  id="email"
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="name@company.com"
                  required
                  className="w-full px-4 py-3 rounded-xl bg-muted/50 border border-border text-foreground placeholder-muted-foreground focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all"
                />
              </div>

              {/* Password */}
              <div>
                <label htmlFor="password" className="block text-sm font-medium text-muted-foreground mb-2">
                  Password
                </label>
                <div className="relative">
                  <input
                    id="password"
                    type={showPassword ? 'text' : 'password'}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="••••••••"
                    required
                    className="w-full px-4 py-3 rounded-xl bg-muted/50 border border-border text-foreground placeholder-muted-foreground focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all pr-12"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword(!showPassword)}
                    className="absolute right-4 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground transition-colors"
                  >
                    {showPassword ? <EyeOff className="w-5 h-5" /> : <Eye className="w-5 h-5" />}
                  </button>
                </div>
              </div>

              {/* Error message */}
              {error && (
                <div className="p-3 rounded-lg bg-red-500/20 border border-red-500/30 text-red-200 text-sm">
                  {error}
                </div>
              )}

              {/* Submit */}
              <button
                type="submit"
                disabled={isSubmitting || !email || !password}
                className="w-full py-3 px-4 rounded-xl bg-gradient-to-r from-blue-500 to-cyan-400 text-white font-medium shadow-lg shadow-blue-500/30 hover:shadow-blue-500/50 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:ring-offset-2 focus:ring-offset-slate-900 disabled:opacity-50 disabled:cursor-not-allowed transition-all flex items-center justify-center gap-2"
              >
                {isSubmitting ? (
                  <>
                    <Loader2 className="w-5 h-5 animate-spin" />
                    Signing in...
                  </>
                ) : (
                  'Sign in'
                )}
              </button>
            </form>

            
          </div>

          {/* Footer */}
          <p className="text-center text-blue-200/50 text-sm mt-6">
            One chat window. Four engines. Every output format.
          </p>
        </div>
      </div>
    </div>
  );
}
