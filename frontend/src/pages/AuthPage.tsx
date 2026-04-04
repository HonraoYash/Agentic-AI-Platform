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
      className="w-full px-4 py-3 rounded-xl bg-platform-canvas border border-platform-border-input text-platform-ink placeholder:text-platform-placeholder
                 focus:outline-none focus:border-platform-accent focus:ring-1 focus:ring-platform-accent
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
        className="w-full px-4 py-3 pr-12 rounded-xl bg-platform-canvas border border-platform-border-input text-platform-ink placeholder:text-platform-placeholder
                   focus:outline-none focus:border-platform-accent focus:ring-1 focus:ring-platform-accent
                   disabled:opacity-50 disabled:cursor-not-allowed transition-all duration-200 text-sm"
      />
      <button
        type="button"
        onClick={() => setShow((s) => !s)}
        className="absolute right-3 top-1/2 -translate-y-1/2 text-platform-muted hover:text-platform-ink transition-colors"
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
                 bg-platform-accent hover:bg-platform-accent-hover active:opacity-90
                 text-platform-accent-text font-medium text-sm
                 disabled:opacity-50 disabled:cursor-not-allowed
                 transition-all duration-200 shadow-md"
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
                 bg-platform-sidebar hover:bg-platform-hover border border-platform-border
                 text-platform-muted hover:text-platform-ink font-medium text-sm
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
    <div className="flex items-start gap-3 px-4 py-3 rounded-xl bg-platform-error/10 border border-platform-error/25 text-platform-error text-sm">
      <AlertCircle size={16} className="mt-0.5 shrink-0" />
      <span>{message}</span>
    </div>
  );
}

function SuccessBanner({ message }: { message: string }) {
  return (
    <div className="flex items-start gap-3 px-4 py-3 rounded-xl bg-platform-success/10 border border-platform-success/25 text-platform-success text-sm">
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
          className="text-xs text-platform-accent hover:opacity-80 transition-colors"
        >
          Forgot password?
        </button>
      </div>

      <PrimaryButton type="submit" loading={loading}>
        Sign in <ArrowRight size={14} />
      </PrimaryButton>

      <div className="relative flex items-center gap-3">
        <div className="flex-1 h-px bg-platform-border" />
        <span className="text-platform-muted text-xs">or</span>
        <div className="flex-1 h-px bg-platform-border" />
      </div>

      <GoogleButton onClick={() => { void handleGoogle(); }} disabled={googleLoading || loading} />

      {googleLoading && (
        <p className="text-center text-xs text-platform-muted">Redirecting to Google…</p>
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
        <div className="flex items-center gap-2 px-3 py-2 rounded-lg bg-violet-50 border border-platform-border text-platform-accent text-xs">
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
            <div className="flex-1 h-px bg-platform-border" />
            <span className="text-platform-muted text-xs">or</span>
            <div className="flex-1 h-px bg-platform-border" />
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
          className="w-full text-center text-sm text-platform-accent hover:opacity-80 transition-colors"
        >
          ← Back to sign in
        </button>
      </div>
    );
  }

  return (
    <form onSubmit={(e) => { void handleSubmit(e); }} className="space-y-4">
      {error && <ErrorBanner message={error} />}
      <p className="text-platform-muted text-sm">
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
        className="w-full text-center text-sm text-platform-muted hover:text-platform-ink transition-colors"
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
      <div className="h-screen bg-platform-canvas flex items-center justify-center">
        <Loader2 size={32} className="text-platform-accent animate-spin" />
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
    <div className="min-h-screen bg-platform-canvas flex">

      {/* ── Left branding panel ───────────────────────────────────────── */}
      <div className="hidden lg:flex lg:w-[45%] relative overflow-hidden flex-col justify-between p-12
                      bg-platform-sidebar
                      border-r border-platform-border">

        {/* Subtle grid background */}
        <div
          className="absolute inset-0 opacity-[0.03]"
          style={{
            backgroundImage: `linear-gradient(var(--accent) 1px, transparent 1px),
                              linear-gradient(90deg, var(--accent) 1px, transparent 1px)`,
            backgroundSize: '60px 60px',
          }}
        />

        {/* Glow orb */}
        <div className="absolute -top-40 -left-40 w-96 h-96 bg-violet-200/40 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute bottom-0 right-0 w-64 h-64 bg-violet-100/80 rounded-full blur-3xl pointer-events-none" />

        {/* Logo */}
        <div className="relative flex items-center gap-3">
          <div
            className="w-10 h-10 rounded-xl flex items-center justify-center shadow-md"
            style={{
              backgroundColor: 'color-mix(in srgb, var(--text-highlight) 16%, transparent)',
            }}
          >
            <Bot size={20} className="text-platform-highlight" />
          </div>
          <div>
            <p className="text-platform-highlight font-semibold text-sm leading-none">FlowRAG</p>
            <p
              className="text-xs mt-0.5 font-medium"
              style={{ color: 'color-mix(in srgb, var(--text-highlight) 72%, var(--text-muted))' }}
            >
              Agentic AI Platform
            </p>
          </div>
        </div>

        {/* Hero copy */}
        <div className="relative space-y-6">
          <div className="space-y-3">
            <h1 className="text-4xl font-bold text-platform-ink leading-tight">
              Build AI agents
              <br />
              <span className="text-transparent bg-clip-text bg-gradient-to-r from-[var(--accent)] to-violet-500">
                without code.
              </span>
            </h1>
            <p className="text-platform-muted text-base leading-relaxed max-w-xs">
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
              <li key={feat} className="flex items-center gap-3 text-platform-muted text-sm">
                <div className="w-1.5 h-1.5 rounded-full bg-platform-accent shrink-0" />
                {feat}
              </li>
            ))}
          </ul>
        </div>

        {/* Footer */}
        <p className="relative text-platform-muted text-xs">
          © {new Date().getFullYear()} FlowRAG. All rights reserved.
        </p>
      </div>

      {/* ── Right auth panel ──────────────────────────────────────────── */}
      <div className="flex-1 flex items-center justify-center p-6 lg:p-12">
        <div className="w-full max-w-sm space-y-8">

          {/* Mobile logo */}
          <div className="lg:hidden flex items-center gap-2">
            <div
              className="w-8 h-8 rounded-lg flex items-center justify-center"
              style={{
                backgroundColor: 'color-mix(in srgb, var(--text-highlight) 16%, transparent)',
              }}
            >
              <Bot size={16} className="text-platform-highlight" />
            </div>
            <p className="text-sm font-semibold leading-tight">
              <span className="text-platform-highlight block">FlowRAG</span>
              <span
                className="text-xs font-medium"
                style={{ color: 'color-mix(in srgb, var(--text-highlight) 72%, var(--text-muted))' }}
              >
                Agentic AI Platform
              </span>
            </p>
          </div>

          {/* Header */}
          <div className="space-y-1">
            <h2 className="text-2xl font-bold text-platform-ink">{titles[mode]}</h2>
            <p className="text-platform-muted text-sm">{subtitles[mode]}</p>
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
            <p className="text-center text-sm text-platform-muted">
              Don't have an account?{' '}
              <button
                type="button"
                onClick={() => setMode('signup')}
                className="text-platform-accent hover:opacity-80 font-medium transition-colors"
              >
                Create account
              </button>
            </p>
          )}
          {mode === 'signup' && (
            <p className="text-center text-sm text-platform-muted">
              Already have an account?{' '}
              <button
                type="button"
                onClick={() => setMode('signin')}
                className="text-platform-accent hover:opacity-80 font-medium transition-colors"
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
