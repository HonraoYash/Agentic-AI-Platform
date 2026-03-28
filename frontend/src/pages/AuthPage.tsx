import { useState, useEffect } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { Bot, Eye, EyeOff, Loader2, AlertCircle, CheckCircle2, ArrowRight } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { supabase } from '../lib/supabase';

type AuthMode = 'signin' | 'signup' | 'forgot';

// ─── Minimal UI Primitives ─────────────────────────────────────────────────────

function Input({
  type = 'text',
  placeholder,
  value,
  onChange,
  disabled,
  autoComplete,
}: {
  type?: string;
  placeholder: string;
  value: string;
  onChange: (v: string) => void;
  disabled?: boolean;
  autoComplete?: string;
}) {
  return (
    <input
      type={type}
      placeholder={placeholder}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      disabled={disabled}
      autoComplete={autoComplete}
      className="w-full px-4 py-3 rounded-xl bg-white/5 border border-white/10 text-white placeholder-white/30
                 focus:outline-none focus:border-indigo-500 focus:ring-1 focus:ring-indigo-500
                 disabled:opacity-50 disabled:cursor-not-allowed transition-all duration-200 text-sm"
    />
  );
}

function PasswordInput({
  placeholder,
  value,
  onChange,
  disabled,
  autoComplete,
}: {
  placeholder: string;
  value: string;
  onChange: (v: string) => void;
  disabled?: boolean;
  autoComplete?: string;
}) {
  const [show, setShow] = useState(false);
  return (
    <div className="relative">
      <input
        type={show ? 'text' : 'password'}
        placeholder={placeholder}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        disabled={disabled}
        autoComplete={autoComplete}
        className="w-full px-4 py-3 pr-12 rounded-xl bg-white/5 border border-white/10 text-white placeholder-white/30
                   focus:outline-none focus:border-indigo-500 focus:ring-1 focus:ring-indigo-500
                   disabled:opacity-50 disabled:cursor-not-allowed transition-all duration-200 text-sm"
      />
      <button
        type="button"
        onClick={() => setShow((s) => !s)}
        className="absolute right-3 top-1/2 -translate-y-1/2 text-white/40 hover:text-white/70 transition-colors"
        tabIndex={-1}
      >
        {show ? <EyeOff size={16} /> : <Eye size={16} />}
      </button>
    </div>
  );
}

function PrimaryButton({
  children,
  onClick,
  loading,
  disabled,
  type = 'button',
}: {
  children: React.ReactNode;
  onClick?: () => void;
  loading?: boolean;
  disabled?: boolean;
  type?: 'button' | 'submit';
}) {
  return (
    <button
      type={type}
      onClick={onClick}
      disabled={loading || disabled}
      className="w-full flex items-center justify-center gap-2 px-4 py-3 rounded-xl
                 bg-indigo-600 hover:bg-indigo-500 active:bg-indigo-700
                 text-white font-medium text-sm
                 disabled:opacity-50 disabled:cursor-not-allowed
                 transition-all duration-200 shadow-lg shadow-indigo-900/30"
    >
      {loading ? <Loader2 size={16} className="animate-spin" /> : children}
    </button>
  );
}

function GoogleButton({ onClick, disabled }: { onClick: () => void; disabled?: boolean }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className="w-full flex items-center justify-center gap-3 px-4 py-3 rounded-xl
                 bg-white/5 hover:bg-white/10 border border-white/10 hover:border-white/20
                 text-white/80 hover:text-white font-medium text-sm
                 disabled:opacity-50 disabled:cursor-not-allowed
                 transition-all duration-200"
    >
      {/* Google logo SVG */}
      <svg width="18" height="18" viewBox="0 0 18 18">
        <path d="M16.51 8H8.98v3h4.3c-.18 1-.74 1.48-1.6 2.04v2.01h2.6a7.8 7.8 0 0 0 2.38-5.88c0-.57-.05-.66-.15-1.18z" fill="#4285F4"/>
        <path d="M8.98 17c2.16 0 3.97-.72 5.3-1.94l-2.6-2a4.8 4.8 0 0 1-7.18-2.54H1.83v2.07A8 8 0 0 0 8.98 17z" fill="#34A853"/>
        <path d="M4.5 10.52a4.8 4.8 0 0 1 0-3.04V5.41H1.83a8 8 0 0 0 0 7.18l2.67-2.07z" fill="#FBBC05"/>
        <path d="M8.98 4.18c1.17 0 2.23.4 3.06 1.2l2.3-2.3A8 8 0 0 0 1.83 5.4L4.5 7.49a4.77 4.77 0 0 1 4.48-3.3z" fill="#EA4335"/>
      </svg>
      Continue with Google
    </button>
  );
}

function ErrorBanner({ message }: { message: string }) {
  return (
    <div className="flex items-start gap-3 px-4 py-3 rounded-xl bg-red-500/10 border border-red-500/20 text-red-400 text-sm">
      <AlertCircle size={16} className="mt-0.5 shrink-0" />
      <span>{message}</span>
    </div>
  );
}

function SuccessBanner({ message }: { message: string }) {
  return (
    <div className="flex items-start gap-3 px-4 py-3 rounded-xl bg-emerald-500/10 border border-emerald-500/20 text-emerald-400 text-sm">
      <CheckCircle2 size={16} className="mt-0.5 shrink-0" />
      <span>{message}</span>
    </div>
  );
}

// ─── Auth Panel Forms ─────────────────────────────────────────────────────────

function SignInForm({
  onForgotPassword,
}: {
  onForgotPassword: () => void;
}) {
  const { signInWithEmail, signInWithGoogle } = useAuth();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [googleLoading, setGoogleLoading] = useState(false);
  const [error, setError] = useState('');

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!email || !password) { setError('Please enter your email and password.'); return; }
    setLoading(true);
    setError('');
    const { error: err } = await signInWithEmail(email, password);
    setLoading(false);
    if (err) setError(err);
  };

  const handleGoogle = async () => {
    setGoogleLoading(true);
    const { error: err } = await signInWithGoogle();
    if (err) { setError(err); setGoogleLoading(false); }
  };

  return (
    <form onSubmit={(e) => { void handleSubmit(e); }} className="space-y-4">
      {error && <ErrorBanner message={error} />}

      <div className="space-y-3">
        <Input
          type="email"
          placeholder="Email address"
          value={email}
          onChange={setEmail}
          disabled={loading}
          autoComplete="email"
        />
        <PasswordInput
          placeholder="Password"
          value={password}
          onChange={setPassword}
          disabled={loading}
          autoComplete="current-password"
        />
      </div>

      <div className="flex justify-end">
        <button
          type="button"
          onClick={onForgotPassword}
          className="text-xs text-indigo-400 hover:text-indigo-300 transition-colors"
        >
          Forgot password?
        </button>
      </div>

      <PrimaryButton type="submit" loading={loading}>
        Sign in <ArrowRight size={14} />
      </PrimaryButton>

      <div className="relative flex items-center gap-3">
        <div className="flex-1 h-px bg-white/10" />
        <span className="text-white/30 text-xs">or</span>
        <div className="flex-1 h-px bg-white/10" />
      </div>

      <GoogleButton onClick={() => { void handleGoogle(); }} disabled={googleLoading || loading} />

      {googleLoading && (
        <p className="text-center text-xs text-white/40">Redirecting to Google…</p>
      )}
    </form>
  );
}

function SignUpForm({
  inviteToken,
  prefillEmail,
  orgName,
}: {
  inviteToken: string;
  prefillEmail: string;
  orgName: string;
}) {
  const { signUpWithInvite, signInWithGoogle } = useAuth();
  const navigate = useNavigate();
  const [displayName, setDisplayName] = useState('');
  const [email, setEmail] = useState(prefillEmail);
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [googleLoading, setGoogleLoading] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');

  useEffect(() => { setEmail(prefillEmail); }, [prefillEmail]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!displayName.trim()) { setError('Please enter your name.'); return; }
    if (!email) { setError('Email is required.'); return; }
    if (password.length < 8) { setError('Password must be at least 8 characters.'); return; }
    if (password !== confirmPassword) { setError('Passwords do not match.'); return; }

    setLoading(true);
    setError('');

    if (inviteToken) {
      // Invited user — validate token on backend before creating account
      const { error: err } = await signUpWithInvite(email, password, displayName.trim(), inviteToken);
      setLoading(false);
      if (err) { setError(err); return; }
    } else {
      // Direct sign-up (platform owner / self-registration)
      const { error: err } = await supabase.auth.signUp({
        email,
        password,
        options: { data: { display_name: displayName.trim() } },
      });
      setLoading(false);
      if (err) { setError(err.message); return; }
    }

    setSuccess('Account created! Check your email to confirm, then sign in.');
    setTimeout(() => { navigate('/'); }, 3000);
  };

  const handleGoogle = async () => {
    setGoogleLoading(true);
    const { error: err } = await signInWithGoogle();
    if (err) { setError(err); setGoogleLoading(false); }
  };

  return (
    <form onSubmit={(e) => { void handleSubmit(e); }} className="space-y-4">
      {orgName && (
        <div className="flex items-center gap-2 px-3 py-2 rounded-lg bg-indigo-500/10 border border-indigo-500/20 text-indigo-300 text-xs">
          <CheckCircle2 size={14} />
          You've been invited to join <strong>{orgName}</strong>
        </div>
      )}
      {error && <ErrorBanner message={error} />}
      {success && <SuccessBanner message={success} />}

      {!success && (
        <>
          <div className="space-y-3">
            <Input
              placeholder="Your full name"
              value={displayName}
              onChange={setDisplayName}
              disabled={loading}
              autoComplete="name"
            />
            <Input
              type="email"
              placeholder="Email address"
              value={email}
              onChange={setEmail}
              disabled={loading || !!prefillEmail}
              autoComplete="email"
            />
            <PasswordInput
              placeholder="Password (min 8 characters)"
              value={password}
              onChange={setPassword}
              disabled={loading}
              autoComplete="new-password"
            />
            <PasswordInput
              placeholder="Confirm password"
              value={confirmPassword}
              onChange={setConfirmPassword}
              disabled={loading}
              autoComplete="new-password"
            />
          </div>

          <PrimaryButton type="submit" loading={loading}>
            Create account <ArrowRight size={14} />
          </PrimaryButton>

          <div className="relative flex items-center gap-3">
            <div className="flex-1 h-px bg-white/10" />
            <span className="text-white/30 text-xs">or</span>
            <div className="flex-1 h-px bg-white/10" />
          </div>

          <GoogleButton onClick={() => { void handleGoogle(); }} disabled={googleLoading || loading} />
        </>
      )}
    </form>
  );
}

function ForgotPasswordForm({ onBack }: { onBack: () => void }) {
  const [email, setEmail] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [sent, setSent] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!email) { setError('Please enter your email.'); return; }
    setLoading(true);
    setError('');
    const { error: err } = await supabase.auth.resetPasswordForEmail(email, {
      redirectTo: `${window.location.origin}/auth/reset-password`,
    });
    setLoading(false);
    if (err) { setError(err.message); return; }
    setSent(true);
  };

  if (sent) {
    return (
      <div className="space-y-4">
        <SuccessBanner message={`Password reset link sent to ${email}. Check your inbox.`} />
        <button
          type="button"
          onClick={onBack}
          className="w-full text-center text-sm text-indigo-400 hover:text-indigo-300 transition-colors"
        >
          ← Back to sign in
        </button>
      </div>
    );
  }

  return (
    <form onSubmit={(e) => { void handleSubmit(e); }} className="space-y-4">
      {error && <ErrorBanner message={error} />}
      <p className="text-white/50 text-sm">
        Enter your email and we'll send you a link to reset your password.
      </p>
      <Input
        type="email"
        placeholder="Email address"
        value={email}
        onChange={setEmail}
        disabled={loading}
        autoComplete="email"
      />
      <PrimaryButton type="submit" loading={loading}>
        Send reset link <ArrowRight size={14} />
      </PrimaryButton>
      <button
        type="button"
        onClick={onBack}
        className="w-full text-center text-sm text-white/40 hover:text-white/60 transition-colors"
      >
        ← Back to sign in
      </button>
    </form>
  );
}

// ─── Main AuthPage ─────────────────────────────────────────────────────────────

export default function AuthPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { user, loading } = useAuth();

  // Invite params from the email link: /auth?token=xxx&email=user@co&org=Acme
  const inviteToken = searchParams.get('token') ?? '';
  const inviteEmail = searchParams.get('email') ?? '';
  const inviteOrg = searchParams.get('org') ?? '';

  // Determine initial mode
  const initialMode: AuthMode = inviteToken ? 'signup' : 'signin';
  const [mode, setMode] = useState<AuthMode>(initialMode);

  // Redirect if already logged in
  useEffect(() => {
    if (!loading && user) navigate('/', { replace: true });
  }, [user, loading, navigate]);

  if (loading) {
    return (
      <div className="h-screen bg-[#0a0a0f] flex items-center justify-center">
        <Loader2 size={32} className="text-indigo-500 animate-spin" />
      </div>
    );
  }

  const titles: Record<AuthMode, string> = {
    signin: 'Welcome back',
    signup: 'Create your account',
    forgot: 'Reset password',
  };

  const subtitles: Record<AuthMode, string> = {
    signin: 'Sign in to your workspace',
    signup: inviteToken ? 'You have an invitation waiting' : 'Set up your account to get started',
    forgot: 'We\'ll email you a reset link',
  };

  return (
    <div className="min-h-screen bg-[#0a0a0f] flex">

      {/* ── Left branding panel ───────────────────────────────────────── */}
      <div className="hidden lg:flex lg:w-[45%] relative overflow-hidden flex-col justify-between p-12
                      bg-gradient-to-br from-[#0d0d1a] via-[#111130] to-[#0a0a0f]
                      border-r border-white/5">

        {/* Subtle grid background */}
        <div
          className="absolute inset-0 opacity-[0.03]"
          style={{
            backgroundImage: `linear-gradient(#6366f1 1px, transparent 1px),
                              linear-gradient(90deg, #6366f1 1px, transparent 1px)`,
            backgroundSize: '60px 60px',
          }}
        />

        {/* Glow orb */}
        <div className="absolute -top-40 -left-40 w-96 h-96 bg-indigo-600/20 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute bottom-0 right-0 w-64 h-64 bg-violet-600/10 rounded-full blur-3xl pointer-events-none" />

        {/* Logo */}
        <div className="relative flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-indigo-600 flex items-center justify-center shadow-lg shadow-indigo-900/50">
            <Bot size={20} className="text-white" />
          </div>
          <div>
            <p className="text-white font-semibold text-sm leading-none">Agentic AI</p>
            <p className="text-white/40 text-xs mt-0.5">Platform</p>
          </div>
        </div>

        {/* Hero copy */}
        <div className="relative space-y-6">
          <div className="space-y-3">
            <h1 className="text-4xl font-bold text-white leading-tight">
              Build AI agents
              <br />
              <span className="text-transparent bg-clip-text bg-gradient-to-r from-indigo-400 to-violet-400">
                without code.
              </span>
            </h1>
            <p className="text-white/50 text-base leading-relaxed max-w-xs">
              Design, deploy, and manage intelligent workflows your team can use — no engineering required.
            </p>
          </div>

          {/* Feature list */}
          <ul className="space-y-3">
            {[
              'Drag-and-drop agent builder',
              'Knowledge base recipes',
              'Multi-model support',
              'Enterprise-grade security',
            ].map((feat) => (
              <li key={feat} className="flex items-center gap-3 text-white/60 text-sm">
                <div className="w-1.5 h-1.5 rounded-full bg-indigo-500 shrink-0" />
                {feat}
              </li>
            ))}
          </ul>
        </div>

        {/* Footer */}
        <p className="relative text-white/20 text-xs">
          © {new Date().getFullYear()} Agentic AI Platform. All rights reserved.
        </p>
      </div>

      {/* ── Right auth panel ──────────────────────────────────────────── */}
      <div className="flex-1 flex items-center justify-center p-6 lg:p-12">
        <div className="w-full max-w-sm space-y-8">

          {/* Mobile logo */}
          <div className="lg:hidden flex items-center gap-2">
            <div className="w-8 h-8 rounded-lg bg-indigo-600 flex items-center justify-center">
              <Bot size={16} className="text-white" />
            </div>
            <p className="text-white font-semibold text-sm">Agentic AI Platform</p>
          </div>

          {/* Header */}
          <div className="space-y-1">
            <h2 className="text-2xl font-bold text-white">{titles[mode]}</h2>
            <p className="text-white/40 text-sm">{subtitles[mode]}</p>
          </div>

          {/* Form */}
          {mode === 'signin' && (
            <SignInForm onForgotPassword={() => setMode('forgot')} />
          )}
          {mode === 'signup' && (
            <SignUpForm
              inviteToken={inviteToken}
              prefillEmail={inviteEmail}
              orgName={inviteOrg}
            />
          )}
          {mode === 'forgot' && (
            <ForgotPasswordForm onBack={() => setMode('signin')} />
          )}

          {/* Sign in ↔ sign up toggle */}
          {mode === 'signin' && (
            <p className="text-center text-sm text-white/40">
              Don't have an account?{' '}
              <button
                type="button"
                onClick={() => setMode('signup')}
                className="text-indigo-400 hover:text-indigo-300 font-medium transition-colors"
              >
                Create account
              </button>
            </p>
          )}
          {mode === 'signup' && (
            <p className="text-center text-sm text-white/40">
              Already have an account?{' '}
              <button
                type="button"
                onClick={() => setMode('signin')}
                className="text-indigo-400 hover:text-indigo-300 font-medium transition-colors"
              >
                Sign in
              </button>
            </p>
          )}
        </div>
      </div>
    </div>
  );
}
