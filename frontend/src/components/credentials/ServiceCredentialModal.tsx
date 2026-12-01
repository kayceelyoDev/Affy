import React, { useState, useEffect } from 'react';
import { Button, Input } from '../ui';
import { api } from '../../api/client';
import {
  KeyRound,
  X,
  Play,
  CheckCircle2,
  AlertTriangle,
  RefreshCw,
  Eye,
  EyeOff,
  CloudUpload,
  Send,
  Sparkles,
  Share2,
} from 'lucide-react';

export type SupportedCredService = 'buffer' | 'zernio' | 'gemini' | 'telegram' | 'cloudinary';

interface SettingItem {
  key: string;
  value: string;
  is_secret: boolean;
}

interface ServiceCredentialModalProps {
  service: SupportedCredService | null;
  settings: SettingItem[];
  onClose: () => void;
  onSuccess: (service: SupportedCredService) => void;
}

export const ServiceCredentialModal: React.FC<ServiceCredentialModalProps> = ({
  service,
  settings,
  onClose,
  onSuccess,
}) => {
  // Cloudinary fields
  const [cloudName, setCloudName] = useState('');
  const [cloudinaryKey, setCloudinaryKey] = useState('');
  const [cloudinarySecret, setCloudinarySecret] = useState('');
  const [cloudinaryUrlPaste, setCloudinaryUrlPaste] = useState('');
  const [cloudinaryPreset, setCloudinaryPreset] = useState('tiktok');
  const [mediaHostProvider, setMediaHostProvider] = useState('cloudinary');

  // Buffer fields
  const [bufferToken, setBufferToken] = useState('');
  const [bufferChannelId, setBufferChannelId] = useState('');
  const [detectedChannels, setDetectedChannels] = useState<Array<{ id: string; name?: string; service?: string }>>([]);

  // Zernio fields
  const [zernioApiKey, setZernioApiKey] = useState('');
  const [zernioAccountId, setZernioAccountId] = useState('');
  const [zernioAccountName, setZernioAccountName] = useState('');
  const [zernioDispatchMode, setZernioDispatchMode] = useState('app_schedule');
  const [zernioPrivacyLevel, setZernioPrivacyLevel] = useState('PUBLIC_TO_EVERYONE');
  const [zernioAllowComment, setZernioAllowComment] = useState(true);
  const [zernioAllowDuet, setZernioAllowDuet] = useState(true);
  const [zernioAllowStitch, setZernioAllowStitch] = useState(true);
  const [detectedZernioAccounts, setDetectedZernioAccounts] = useState<Array<{ id: string; name?: string; platform?: string }>>([]);
  const [zernioDiag, setZernioDiag] = useState<any>(null);

  // Gemini fields
  const [geminiKey, setGeminiKey] = useState('');
  const [geminiModel, setGeminiModel] = useState('gemini-3.5-flash-lite');

  // Telegram fields
  const [telegramToken, setTelegramToken] = useState('');
  const [telegramChatIds, setTelegramChatIds] = useState('');
  const [detectedChats, setDetectedChats] = useState<Array<{ chat_id: string; username?: string; first_name?: string; type?: string }>>([]);

  // Buffer diagnostic state
  const [bufferDiag, setBufferDiag] = useState<any>(null);
  const [diagLoading, setDiagLoading] = useState(false);

  // Shared UI states
  const [showSecrets, setShowSecrets] = useState(false);
  const [testing, setTesting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testResult, setTestResult] = useState<{ ok: boolean; message: string } | null>(null);

  const getSettingVal = (k: string) => settings.find((s) => s.key === k && !s.is_secret)?.value || '';
  const hasSecretVal = (k: string) => Boolean(settings.find((s) => s.key === k && s.is_secret)?.value);

  useEffect(() => {
    if (!service) return;
    setTestResult(null);
    setShowSecrets(false);
    setDetectedChannels([]);
    setDetectedZernioAccounts([]);
    setDetectedChats([]);
    setBufferDiag(null);
    setZernioDiag(null);

    if (service === 'cloudinary') {
      setCloudName(getSettingVal('CLOUDINARY_CLOUD_NAME'));
      setCloudinaryKey('');
      setCloudinarySecret('');
      setCloudinaryUrlPaste('');
      setCloudinaryPreset(getSettingVal('CLOUDINARY_UPLOAD_PRESET') || 'tiktok');
      setMediaHostProvider(getSettingVal('MEDIA_HOST_PROVIDER') || 'cloudinary');
    } else if (service === 'buffer') {
      setBufferToken('');
      setBufferChannelId(getSettingVal('BUFFER_CHANNEL_ID'));
    } else if (service === 'zernio') {
      setZernioApiKey('');
      setZernioAccountId(getSettingVal('ZERNIO_ACCOUNT_ID'));
      setZernioAccountName(getSettingVal('ZERNIO_ACCOUNT_NAME'));
      setZernioDispatchMode(getSettingVal('ZERNIO_DISPATCH_MODE') || 'app_schedule');
      setZernioPrivacyLevel(getSettingVal('ZERNIO_PRIVACY_LEVEL') || 'PUBLIC_TO_EVERYONE');
      setZernioAllowComment(getSettingVal('ZERNIO_ALLOW_COMMENT') !== 'false');
      setZernioAllowDuet(getSettingVal('ZERNIO_ALLOW_DUET') !== 'false');
      setZernioAllowStitch(getSettingVal('ZERNIO_ALLOW_STITCH') !== 'false');
    } else if (service === 'gemini') {
      setGeminiKey('');
      setGeminiModel(getSettingVal('ai_vision_model') || getSettingVal('GEMINI_MODEL') || 'gemini-3.5-flash-lite');
    } else if (service === 'telegram') {
      setTelegramToken('');
      setTelegramChatIds(getSettingVal('TELEGRAM_ALLOWED_CHAT_IDS'));
    }
  }, [service, settings]);

  if (!service) return null;

  const handleCloudinaryUrlPasteChange = (raw: string) => {
    setCloudinaryUrlPaste(raw);
    const cleaned = raw.trim().replace(/^CLOUDINARY_URL=/i, '').replace(/^['"]|['"]$/g, '');
    const m = cleaned.match(/^cloudinary:\/\/([^:]+):([^@]+)@([^\s/]+)$/);
    if (m) {
      setCloudinaryKey(m[1]);
      setCloudinarySecret(m[2]);
      setCloudName(m[3]);
      setTestResult({
        ok: true,
        message: `Parsed Cloud Name (${m[3]}), API Key, and API Secret from CLOUDINARY_URL.`,
      });
    }
  };

  const handleTest = async () => {
    setTesting(true);
    setTestResult(null);
    try {
      let credential: Record<string, string> | undefined;
      if (service === 'cloudinary') {
        credential = {
          ...(cloudName.trim() ? { cloud_name: cloudName.trim() } : {}),
          ...(cloudinaryKey.trim() ? { api_key: cloudinaryKey.trim() } : {}),
          ...(cloudinarySecret.trim() ? { api_secret: cloudinarySecret.trim() } : {}),
          ...(cloudinaryUrlPaste.trim() ? { cloudinary_url: cloudinaryUrlPaste.trim() } : {}),
          upload_preset: cloudinaryPreset.trim(),
        };
      } else if (service === 'buffer' && bufferToken.trim()) {
        credential = { access_token: bufferToken.trim() };
      } else if (service === 'zernio' && zernioApiKey.trim()) {
        credential = { api_key: zernioApiKey.trim() };
      } else if (service === 'gemini' && geminiKey.trim()) {
        credential = { api_key: geminiKey.trim() };
      } else if (service === 'telegram' && telegramToken.trim()) {
        credential = { bot_token: telegramToken.trim() };
      }

      const res = await api.post(`/api/settings/test/${service}`, credential ? { credential } : {});
      setTestResult({
        ok: Boolean(res.ok),
        message: res.message || (res.ok ? 'Connection verified!' : 'Connection failed'),
      });
      if (service === 'buffer' && Array.isArray(res.channels)) {
        setDetectedChannels(res.channels);
      }
      if (service === 'zernio' && Array.isArray(res.accounts)) {
        setDetectedZernioAccounts(res.accounts);
        if (!zernioAccountId && res.accounts.length === 1) {
          setZernioAccountId(res.accounts[0].id);
          setZernioAccountName(res.accounts[0].name || '');
        }
      }
    } catch (e: any) {
      setTestResult({ ok: false, message: e.message || 'Failed to test connection' });
    } finally {
      setTesting(false);
    }
  };

  const handleDetectTelegramChats = async () => {
    setTesting(true);
    setTestResult(null);
    try {
      const res = await api.post<any>(
        '/api/settings/telegram/detect-chat',
        telegramToken.trim() ? { bot_token: telegramToken.trim() } : {}
      );
      if (Array.isArray(res.chats) && res.chats.length > 0) {
        setDetectedChats(res.chats);
        if (!telegramChatIds.trim()) {
          setTelegramChatIds(res.chats.map((c: any) => c.chat_id).join(','));
        }
        setTestResult({
          ok: true,
          message: `Detected ${res.chats.length} Telegram chat(s)${res.auto_saved ? ' and saved automatically.' : '.'}`,
        });
      } else {
        setTestResult({
          ok: Boolean(res.ok),
          message: res.error || 'No recent Telegram chats found. Open your bot in Telegram and send /start first.',
        });
      }
    } catch (e: any) {
      setTestResult({ ok: false, message: e.message || 'Failed to detect Telegram chat ID' });
    } finally {
      setTesting(false);
    }
  };

  const handleSendTelegramTest = async () => {
    setTesting(true);
    setTestResult(null);
    try {
      const res = await api.post<any>('/api/settings/telegram/test-message', {});
      setTestResult({
        ok: true,
        message: res.message || 'Test ping sent to Telegram!',
      });
    } catch (e: any) {
      setTestResult({ ok: false, message: e.message || 'Failed to send Telegram test message' });
    } finally {
      setTesting(false);
    }
  };

  const handleDiagnoseBuffer = async () => {
    setDiagLoading(true);
    setTestResult(null);
    try {
      const diag = await api.post<any>('/api/settings/buffer/diagnose', {});
      setBufferDiag(diag);
      setTestResult({
        ok: Boolean(diag.ok),
        message: diag.ok
          ? `Buffer healthy: ${diag.channels?.length ?? 0} channel(s), ${diag.sent_posts_sample ?? 0} sent posts inspected.`
          : diag.error || 'Buffer diagnostic reported issues.',
      });
    } catch (e: any) {
      setTestResult({ ok: false, message: e.message || 'Buffer diagnostics failed' });
    } finally {
      setDiagLoading(false);
    }
  };

  const handleDiagnoseZernio = async () => {
    setDiagLoading(true);
    setTestResult(null);
    try {
      const diag = await api.post<any>('/api/settings/zernio/diagnose', {});
      setZernioDiag(diag);
      if (Array.isArray(diag.tiktok_accounts)) {
        setDetectedZernioAccounts(diag.tiktok_accounts);
      }
      setTestResult({
        ok: Boolean(diag.ok),
        message: diag.ok
          ? `Zernio healthy: ${diag.tiktok_accounts?.length ?? 0} TikTok account(s), analytics=${diag.analytics_readable ? 'ready' : 'limited'}.`
          : diag.error || 'Zernio diagnostics reported issues.',
      });
    } catch (e: any) {
      setTestResult({ ok: false, message: e.message || 'Zernio diagnostics failed' });
    } finally {
      setDiagLoading(false);
    }
  };

  const handleSave = async () => {
    setSaving(true);
    setTestResult(null);
    try {
      const secrets: Record<string, string> = {};
      const nonSecrets: Record<string, string> = {};

      if (service === 'cloudinary') {
        if (cloudinaryUrlPaste.trim() && (!cloudinaryKey.trim() || !cloudinarySecret.trim())) {
          secrets.CLOUDINARY_URL = cloudinaryUrlPaste.trim();
        }
        if (cloudName.trim()) nonSecrets.CLOUDINARY_CLOUD_NAME = cloudName.trim();
        if (cloudinaryKey.trim()) secrets.CLOUDINARY_API_KEY = cloudinaryKey.trim();
        if (cloudinarySecret.trim()) secrets.CLOUDINARY_API_SECRET = cloudinarySecret.trim();
        if (cloudName.trim()) secrets.CLOUDINARY_CLOUD_NAME = cloudName.trim();
        nonSecrets.MEDIA_HOST_PROVIDER = mediaHostProvider;
        nonSecrets.CLOUDINARY_UPLOAD_PRESET = cloudinaryPreset.trim();
      } else if (service === 'buffer') {
        if (bufferToken.trim()) secrets.BUFFER_ACCESS_TOKEN = bufferToken.trim();
        nonSecrets.BUFFER_CHANNEL_ID = bufferChannelId.trim();
      } else if (service === 'zernio') {
        if (zernioApiKey.trim()) secrets.ZERNIO_API_KEY = zernioApiKey.trim();
        nonSecrets.ZERNIO_ACCOUNT_ID = zernioAccountId.trim();
        nonSecrets.ZERNIO_ACCOUNT_NAME = zernioAccountName.trim();
        nonSecrets.ZERNIO_DISPATCH_MODE = zernioDispatchMode;
        nonSecrets.ZERNIO_PRIVACY_LEVEL = zernioPrivacyLevel;
        nonSecrets.ZERNIO_ALLOW_COMMENT = zernioAllowComment ? 'true' : 'false';
        nonSecrets.ZERNIO_ALLOW_DUET = zernioAllowDuet ? 'true' : 'false';
        nonSecrets.ZERNIO_ALLOW_STITCH = zernioAllowStitch ? 'true' : 'false';
      } else if (service === 'gemini') {
        if (geminiKey.trim()) secrets.GEMINI_API_KEY = geminiKey.trim();
        const selectedModel = geminiModel.trim() || 'gemini-3.5-flash-lite';
        nonSecrets.GEMINI_MODEL = selectedModel;
        nonSecrets.ai_vision_model = selectedModel;
      } else if (service === 'telegram') {
        if (telegramToken.trim()) secrets.TELEGRAM_BOT_TOKEN = telegramToken.trim();
        nonSecrets.TELEGRAM_ALLOWED_CHAT_IDS = telegramChatIds.trim();
      }

      await api.post('/api/settings/credentials/save', {
        service,
        secrets,
        settings: nonSecrets,
      });
      onSuccess(service);
      onClose();
    } catch (e: any) {
      setTestResult({ ok: false, message: `Save failed: ${e.message}` });
    } finally {
      setSaving(false);
    }
  };

  const meta: Record<
    SupportedCredService,
    { title: string; subtitle: string; icon: React.ReactNode; accent: string }
  > = {
    cloudinary: {
      title: 'Cloudinary MediaHost Credentials',
      subtitle: 'Enter Cloud Name, API Key & API Secret individually or paste CLOUDINARY_URL.',
      icon: <CloudUpload className="w-4 h-4 text-sky-400" />,
      accent: 'bg-sky-500/10 border-sky-500/20',
    },
    buffer: {
      title: 'Buffer API Credentials',
      subtitle: 'Enter your Buffer GraphQL Access Token and target TikTok Channel ID.',
      icon: <Share2 className="w-4 h-4 text-indigo-400" />,
      accent: 'bg-indigo-500/10 border-indigo-500/20',
    },
    zernio: {
      title: 'Zernio Direct Publisher Credentials',
      subtitle: 'No-Buffer & No-Cloudinary TikTok publishing via Zernio API (zernio.com).',
      icon: <Send className="w-4 h-4 text-emerald-400" />,
      accent: 'bg-emerald-500/10 border-emerald-500/20',
    },
    gemini: {
      title: 'Google Gemini AI Credentials',
      subtitle: 'Configure Gemini API Key and model for SEO hooks, transcripts & scoring.',
      icon: <Sparkles className="w-4 h-4 text-amber-400" />,
      accent: 'bg-amber-500/10 border-amber-500/20',
    },
    telegram: {
      title: 'Telegram Bot Credentials',
      subtitle: 'Enter @BotFather Bot Token and comma-separated Allowed Chat IDs.',
      icon: <Send className="w-4 h-4 text-cyan-400" />,
      accent: 'bg-cyan-500/10 border-cyan-500/20',
    },
  };

  const currentMeta = meta[service];

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-2 sm:p-4 bg-black/75 backdrop-blur-sm overflow-y-auto"
      onClick={() => !saving && onClose()}
    >
      <div
        className="w-full max-w-xl rounded-card hairline-border bg-white dark:bg-[#121212] shadow-2xl p-4 sm:p-6 space-y-4 max-h-[92vh] overflow-y-auto flex flex-col my-auto"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-start justify-between border-b border-neutral-100 dark:border-neutral-800 pb-3">
          <div className="flex items-center gap-3">
            <div className={`w-8 h-8 rounded-lg flex items-center justify-center border ${currentMeta.accent}`}>
              {currentMeta.icon}
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h3 className="text-sm font-semibold text-neutral-900 dark:text-white">{currentMeta.title}</h3>
                <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-neutral-100 dark:bg-neutral-800 text-neutral-500">
                  n8n style
                </span>
              </div>
              <p className="text-xs text-neutral-400">{currentMeta.subtitle}</p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-1 rounded-control hover:bg-neutral-100 dark:hover:bg-neutral-800 text-neutral-400"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Service Fields */}
        {service === 'cloudinary' && (
          <div className="space-y-3.5">
            <div className="space-y-1">
              <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">
                Quick Paste CLOUDINARY_URL (Optional — Auto-fills fields below)
              </label>
              <Input
                value={cloudinaryUrlPaste}
                onChange={(e) => handleCloudinaryUrlPasteChange(e.target.value)}
                placeholder="cloudinary://api_key:api_secret@cloud_name"
                className="text-xs font-mono"
              />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div className="space-y-1">
                <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">Cloud Name</label>
                <Input
                  value={cloudName}
                  onChange={(e) => setCloudName(e.target.value)}
                  placeholder="e.g. dxyz123abc"
                  className="text-xs font-mono"
                />
              </div>
              <div className="space-y-1">
                <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">Media Host Mode</label>
                <select
                  value={mediaHostProvider}
                  onChange={(e) => setMediaHostProvider(e.target.value)}
                  className="w-full h-9 text-xs rounded-xl hairline-border bg-white dark:bg-neutral-900 px-2.5 text-neutral-900 dark:text-white"
                >
                  <option value="cloudinary">Cloudinary CDN (Production)</option>
                  <option value="tunnel">Local Tunnel (/api/media/temp)</option>
                  <option value="mock">Mock Provider (Testing)</option>
                </select>
              </div>
            </div>

            <div className="space-y-1">
              <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">
                Unsigned Upload Preset (Fallback / Preset Mode)
              </label>
              <Input
                value={cloudinaryPreset}
                onChange={(e) => setCloudinaryPreset(e.target.value)}
                placeholder="e.g. tiktok"
                className="text-xs font-mono"
              />
              <p className="text-[11px] text-neutral-400">
                Used automatically if signed upload is rejected (403) or when API Key/Secret are omitted.
              </p>
            </div>

            <div className="space-y-1">
              <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">
                API Key {hasSecretVal('CLOUDINARY_API_KEY') && !cloudinaryKey && '(leave blank to keep existing)'}
              </label>
              <Input
                value={cloudinaryKey}
                onChange={(e) => setCloudinaryKey(e.target.value)}
                placeholder={hasSecretVal('CLOUDINARY_API_KEY') ? '•••••••••••• (configured)' : 'e.g. 849201928374651'}
                className="text-xs font-mono"
              />
            </div>

            <div className="space-y-1">
              <div className="flex items-center justify-between">
                <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">
                  API Secret {hasSecretVal('CLOUDINARY_API_SECRET') && !cloudinarySecret && '(leave blank to keep existing)'}
                </label>
                <button
                  type="button"
                  onClick={() => setShowSecrets((v) => !v)}
                  className="text-[11px] text-neutral-400 hover:text-neutral-200 inline-flex items-center gap-1"
                >
                  {showSecrets ? <EyeOff className="w-3 h-3" /> : <Eye className="w-3 h-3" />}
                  {showSecrets ? 'Hide' : 'Show'}
                </button>
              </div>
              <Input
                type={showSecrets ? 'text' : 'password'}
                value={cloudinarySecret}
                onChange={(e) => setCloudinarySecret(e.target.value)}
                placeholder={hasSecretVal('CLOUDINARY_API_SECRET') ? '•••••••••••• (configured)' : 'Paste your Cloudinary API Secret'}
                className="text-xs font-mono"
              />
            </div>
          </div>
        )}

        {service === 'buffer' && (
          <div className="space-y-3.5">
            <div className="space-y-1">
              <div className="flex items-center justify-between">
                <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">
                  Access Token {hasSecretVal('BUFFER_ACCESS_TOKEN') && !bufferToken && '(leave blank to keep existing)'}
                </label>
                <button
                  type="button"
                  onClick={() => setShowSecrets((v) => !v)}
                  className="text-[11px] text-neutral-400 hover:text-neutral-200 inline-flex items-center gap-1"
                >
                  {showSecrets ? <EyeOff className="w-3 h-3" /> : <Eye className="w-3 h-3" />}
                  {showSecrets ? 'Hide' : 'Show'}
                </button>
              </div>
              <Input
                type={showSecrets ? 'text' : 'password'}
                value={bufferToken}
                onChange={(e) => setBufferToken(e.target.value)}
                placeholder={hasSecretVal('BUFFER_ACCESS_TOKEN') ? '•••••••••••• (configured)' : 'Paste Buffer API token'}
                className="text-xs font-mono"
              />
            </div>

            <div className="space-y-1">
              <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">
                TikTok Channel / Profile ID (Optional)
              </label>
              <Input
                value={bufferChannelId}
                onChange={(e) => setBufferChannelId(e.target.value)}
                placeholder="Click Test Connection to auto-detect or paste channel ID"
                className="text-xs font-mono"
              />
              {detectedChannels.length > 0 && (
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {detectedChannels.map((ch) => (
                    <button
                      key={ch.id}
                      type="button"
                      onClick={() => setBufferChannelId(ch.id)}
                      className={`px-2 py-1 rounded text-[10px] font-mono border cursor-pointer ${
                        bufferChannelId === ch.id
                          ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300'
                          : 'bg-neutral-800 border-neutral-700 text-neutral-300 hover:border-neutral-500'
                      }`}
                    >
                      {ch.name || ch.id} ({ch.service || 'channel'})
                    </button>
                  ))}
                </div>
              )}
            </div>

            <div className="pt-1 flex items-center justify-between gap-2">
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={handleDiagnoseBuffer}
                disabled={diagLoading || testing || saving}
              >
                <RefreshCw className={`w-3.5 h-3.5 mr-1.5 ${diagLoading ? 'animate-spin' : ''}`} />
                {diagLoading ? 'Diagnosing...' : 'Diagnose Metrics & Channels'}
              </Button>
              {bufferDiag && (
                <span className="text-[11px] font-mono text-neutral-400">
                  insightsRead: {bufferDiag.insights_read ? 'yes' : 'unknown/restricted'}
                </span>
              )}
            </div>
            {bufferDiag?.warnings?.length > 0 && (
              <div className="p-2.5 rounded-xl bg-amber-500/10 border border-amber-500/20 text-[11px] text-amber-300 space-y-1">
                {bufferDiag.warnings.map((w: string, idx: number) => (
                  <div key={idx}>• {w}</div>
                ))}
              </div>
            )}
          </div>
        )}

        {service === 'zernio' && (
          <div className="space-y-3.5">
            <div className="space-y-1">
              <div className="flex items-center justify-between">
                <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">
                  Zernio API Key {hasSecretVal('ZERNIO_API_KEY') && !zernioApiKey && '(leave blank to keep existing)'}
                </label>
                <button
                  type="button"
                  onClick={() => setShowSecrets((v) => !v)}
                  className="text-[11px] text-neutral-400 hover:text-neutral-200 inline-flex items-center gap-1"
                >
                  {showSecrets ? <EyeOff className="w-3 h-3" /> : <Eye className="w-3 h-3" />}
                  {showSecrets ? 'Hide' : 'Show'}
                </button>
              </div>
              <Input
                type={showSecrets ? 'text' : 'password'}
                value={zernioApiKey}
                onChange={(e) => setZernioApiKey(e.target.value)}
                placeholder={hasSecretVal('ZERNIO_API_KEY') ? '•••••••••••• (configured)' : 'zernio_live_...'}
                className="text-xs font-mono"
              />
            </div>

            <div className="space-y-1">
              <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">
                TikTok Account ID in Zernio
              </label>
              <Input
                value={zernioAccountId}
                onChange={(e) => setZernioAccountId(e.target.value)}
                placeholder="Click Test Connection to auto-detect your TikTok account"
                className="text-xs font-mono"
              />
              {detectedZernioAccounts.length > 0 && (
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {detectedZernioAccounts.map((acc) => (
                    <button
                      key={acc.id}
                      type="button"
                      onClick={() => {
                        setZernioAccountId(acc.id);
                        setZernioAccountName(acc.name || '');
                      }}
                      className={`px-2 py-1 rounded text-[10px] font-mono border cursor-pointer ${
                        zernioAccountId === acc.id
                          ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300'
                          : 'bg-neutral-800 border-neutral-700 text-neutral-300 hover:border-neutral-500'
                      }`}
                    >
                      {acc.name || acc.id} ({acc.platform || 'tiktok'})
                    </button>
                  ))}
                </div>
              )}
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div className="space-y-1">
                <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">
                  Scheduling Dispatch Mode
                </label>
                <select
                  value={zernioDispatchMode}
                  onChange={(e) => setZernioDispatchMode(e.target.value)}
                  className="w-full h-9 text-xs rounded-xl hairline-border bg-white dark:bg-neutral-900 px-2.5 text-neutral-900 dark:text-white"
                >
                  <option value="app_schedule">In-App Schedule → Instant Post (Recommended)</option>
                  <option value="zernio_cloud">Zernio Cloud Schedule</option>
                </select>
              </div>
              <div className="space-y-1">
                <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">
                  TikTok Privacy Level
                </label>
                <select
                  value={zernioPrivacyLevel}
                  onChange={(e) => setZernioPrivacyLevel(e.target.value)}
                  className="w-full h-9 text-xs rounded-xl hairline-border bg-white dark:bg-neutral-900 px-2.5 text-neutral-900 dark:text-white"
                >
                  <option value="PUBLIC_TO_EVERYONE">Public to Everyone</option>
                  <option value="MUTUAL_FOLLOW_FRIENDS">Friends (Mutual Follow)</option>
                  <option value="FOLLOWER_OF_CREATOR">Followers</option>
                  <option value="SELF_ONLY">Only Me (Private)</option>
                </select>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-4 text-xs text-neutral-700 dark:text-neutral-300 pt-1">
              <label className="inline-flex items-center gap-1.5 cursor-pointer">
                <input
                  type="checkbox"
                  checked={zernioAllowComment}
                  onChange={(e) => setZernioAllowComment(e.target.checked)}
                />
                Allow Comments
              </label>
              <label className="inline-flex items-center gap-1.5 cursor-pointer">
                <input
                  type="checkbox"
                  checked={zernioAllowDuet}
                  onChange={(e) => setZernioAllowDuet(e.target.checked)}
                />
                Allow Duet
              </label>
              <label className="inline-flex items-center gap-1.5 cursor-pointer">
                <input
                  type="checkbox"
                  checked={zernioAllowStitch}
                  onChange={(e) => setZernioAllowStitch(e.target.checked)}
                />
                Allow Stitch
              </label>
            </div>

            <div className="pt-1 flex items-center justify-between gap-2">
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={handleDiagnoseZernio}
                disabled={diagLoading || testing || saving}
              >
                <RefreshCw className={`w-3.5 h-3.5 mr-1.5 ${diagLoading ? 'animate-spin' : ''}`} />
                {diagLoading ? 'Diagnosing...' : 'Diagnose Zernio'}
              </Button>
              {zernioDiag && (
                <span className="text-[11px] font-mono text-neutral-400">
                  analytics: {zernioDiag.analytics_readable ? 'ready' : 'limited'}
                </span>
              )}
            </div>
          </div>
        )}

        {service === 'gemini' && (
          <div className="space-y-3.5">
            <div className="space-y-1">
              <div className="flex items-center justify-between">
                <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">
                  Google Gemini API Key {hasSecretVal('GEMINI_API_KEY') && !geminiKey && '(leave blank to keep existing)'}
                </label>
                <button
                  type="button"
                  onClick={() => setShowSecrets((v) => !v)}
                  className="text-[11px] text-neutral-400 hover:text-neutral-200 inline-flex items-center gap-1"
                >
                  {showSecrets ? <EyeOff className="w-3 h-3" /> : <Eye className="w-3 h-3" />}
                  {showSecrets ? 'Hide' : 'Show'}
                </button>
              </div>
              <Input
                type={showSecrets ? 'text' : 'password'}
                value={geminiKey}
                onChange={(e) => setGeminiKey(e.target.value)}
                placeholder={hasSecretVal('GEMINI_API_KEY') ? '•••••••••••• (configured)' : 'AIza...'}
                className="text-xs font-mono"
              />
            </div>

            <div className="space-y-1">
              <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">
                Vision & Hook Gemini Model (500 RPD tier)
              </label>
              <select
                value={geminiModel}
                onChange={(e) => setGeminiModel(e.target.value)}
                className="w-full h-9 text-xs rounded-xl hairline-border bg-white dark:bg-neutral-900 px-2.5 text-neutral-900 dark:text-white"
              >
                <option value="gemini-3.5-flash-lite">gemini-3.5-flash-lite (Primary — 500 RPD Recommended)</option>
                <option value="gemini-3.1-flash-lite">gemini-3.1-flash-lite (Fallback — 500 RPD)</option>
                <option value="gemini-2.5-flash-lite">gemini-2.5-flash-lite (Legacy Flash-Lite)</option>
                <option value="gemini-2.5-flash">gemini-2.5-flash (Higher accuracy / Lower RPD)</option>
              </select>
            </div>
          </div>
        )}

        {service === 'telegram' && (
          <div className="space-y-3.5">
            <div className="space-y-1">
              <div className="flex items-center justify-between">
                <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">
                  Bot Token (@BotFather) {hasSecretVal('TELEGRAM_BOT_TOKEN') && !telegramToken && '(leave blank to keep existing)'}
                </label>
                <button
                  type="button"
                  onClick={() => setShowSecrets((v) => !v)}
                  className="text-[11px] text-neutral-400 hover:text-neutral-200 inline-flex items-center gap-1"
                >
                  {showSecrets ? <EyeOff className="w-3 h-3" /> : <Eye className="w-3 h-3" />}
                  {showSecrets ? 'Hide' : 'Show'}
                </button>
              </div>
              <Input
                type={showSecrets ? 'text' : 'password'}
                value={telegramToken}
                onChange={(e) => setTelegramToken(e.target.value)}
                placeholder={hasSecretVal('TELEGRAM_BOT_TOKEN') ? '•••••••••••• (configured)' : '123456789:ABCdef...'}
                className="text-xs font-mono"
              />
            </div>

            <div className="space-y-1">
              <div className="flex items-center justify-between gap-2">
                <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">
                  Allowed Chat IDs (comma-separated)
                </label>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={handleDetectTelegramChats}
                    disabled={testing || saving}
                    className="text-[11px] text-sky-400 hover:text-sky-300 font-medium cursor-pointer disabled:opacity-50"
                  >
                    Detect Chat ID
                  </button>
                  <span className="text-neutral-600">•</span>
                  <button
                    type="button"
                    onClick={handleSendTelegramTest}
                    disabled={testing || saving}
                    className="text-[11px] text-emerald-400 hover:text-emerald-300 font-medium cursor-pointer disabled:opacity-50"
                  >
                    Send Test Ping
                  </button>
                </div>
              </div>
              <Input
                value={telegramChatIds}
                onChange={(e) => setTelegramChatIds(e.target.value)}
                placeholder="e.g. 581920384, -100192837465"
                className="text-xs font-mono"
              />
              {detectedChats.length > 0 && (
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {detectedChats.map((c) => (
                    <button
                      key={c.chat_id}
                      type="button"
                      onClick={() => setTelegramChatIds(c.chat_id)}
                      className={`px-2 py-1 rounded text-[10px] font-mono border cursor-pointer ${
                        telegramChatIds.includes(c.chat_id)
                          ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300'
                          : 'bg-neutral-800 border-neutral-700 text-neutral-300 hover:border-neutral-500'
                      }`}
                    >
                      {c.first_name || c.username || 'Chat'} ({c.chat_id})
                    </button>
                  ))}
                </div>
              )}
              <span className="text-[10px] text-neutral-400">
                Send /start or any message to your bot on Telegram, then click Detect Chat ID (or Save first, then Send Test Ping).
              </span>
            </div>
          </div>
        )}

        {/* Live Test Result */}
        {testResult && (
          <div
            className={`p-3 rounded-xl text-xs space-y-1 font-mono ${
              testResult.ok
                ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20'
                : 'bg-red-500/10 text-red-400 border border-red-500/20'
            }`}
          >
            <div className="flex items-center gap-1.5 font-sans font-semibold">
              {testResult.ok ? (
                <CheckCircle2 className="w-4 h-4 text-emerald-400" />
              ) : (
                <AlertTriangle className="w-4 h-4 text-red-400" />
              )}
              {testResult.ok ? 'Connection Verified Successfully' : 'Connection Failed'}
            </div>
            <p className="text-[11px] leading-relaxed break-words">{testResult.message}</p>
          </div>
        )}

        {/* Footer Actions */}
        <div className="flex flex-col-reverse sm:flex-row items-stretch sm:items-center justify-between gap-2.5 pt-3 border-t border-neutral-100 dark:border-neutral-800 shrink-0">
          <Button type="button" variant="secondary" size="sm" onClick={handleTest} disabled={testing || saving} className="justify-center">
            {testing ? (
              <RefreshCw className="w-3.5 h-3.5 mr-1.5 animate-spin" />
            ) : (
              <Play className="w-3.5 h-3.5 mr-1.5 text-amber-500" />
            )}
            {testing ? 'Testing...' : 'Test Connection'}
          </Button>

          <div className="flex items-center gap-2">
            <Button type="button" variant="secondary" size="sm" onClick={onClose} disabled={saving} className="flex-1 sm:flex-initial justify-center">
              Cancel
            </Button>
            <Button type="button" variant="primary" size="sm" onClick={handleSave} disabled={saving} className="flex-1 sm:flex-initial justify-center">
              <KeyRound className="w-3.5 h-3.5 mr-1.5" />
              {saving ? 'Saving...' : 'Save & Encrypt'}
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
};
