import React, { useState } from 'react';
import { useAuth } from '../../context/AuthContext';
import { Button, Input } from '../ui';
import { KeyRound } from 'lucide-react';
import { MascotLogo } from '../brand/MascotLogo';

export const LoginModal: React.FC = () => {
  const { user, loginModalOpen, login } = useAuth();
  const [username, setUsername] = useState('admin');
  const [password, setPassword] = useState('admin123');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  if (!loginModalOpen || user?.authenticated) {
    return null;
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      await login(username.trim(), password);
      window.location.reload();
    } catch (err: any) {
      setError(err.message || 'Login failed. Please check your credentials.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm p-3 sm:p-4">
      <div className="w-full max-w-md rounded-2xl hairline-border bg-white dark:bg-[#131317] p-6 sm:p-7 shadow-2xl space-y-6">
        <div className="flex flex-col items-center text-center space-y-2.5">
          <MascotLogo size={42} />
          <div>
            <h2 className="text-lg font-semibold tracking-tight text-neutral-950 dark:text-white">
              Sign in to Autopilot
            </h2>
            <p className="text-xs text-neutral-500 dark:text-neutral-400 mt-1 max-w-xs">
              Manage your TikTok affiliate pipelines, FFmpeg rendering studio, and encrypted API vault.
            </p>
          </div>
        </div>

        {error && (
          <div className="rounded-xl border border-rose-200 dark:border-rose-500/30 bg-rose-50 dark:bg-rose-500/10 p-3 text-xs text-rose-600 dark:text-rose-400">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-neutral-600 dark:text-neutral-400">
              Username
            </label>
            <Input
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="admin"
              required
            />
          </div>

          <div className="space-y-1.5">
            <label className="text-xs font-medium text-neutral-600 dark:text-neutral-400">
              Master Password
            </label>
            <Input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="••••••••"
              required
            />
            <p className="text-[11px] text-neutral-400 pt-0.5">
              Default first-run password:{' '}
              <code className="bg-neutral-100 dark:bg-white/10 px-1.5 py-0.5 rounded font-mono">
                admin123
              </code>
            </p>
          </div>

          <Button
            type="submit"
            variant="primary"
            className="w-full h-10 rounded-xl flex items-center justify-center gap-2"
            disabled={loading}
          >
            <KeyRound className="w-4 h-4" />
            {loading ? 'Authenticating...' : 'Continue to Studio'}
          </Button>
        </form>
      </div>
    </div>
  );
};
