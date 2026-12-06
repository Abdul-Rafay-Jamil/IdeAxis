import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Clock3, Compass, FlaskConical, LayoutDashboard, LogOut, Settings2, ChevronRight } from "lucide-react";
import { ApiError, client, errorMessage, parseRoute, signIn, type Client, type Profile, type Session } from "./api";
import { Alert, Brand, Busy, Dialog } from "./components";
import { Dashboard } from "./dashboard";
import { Discover } from "./discover";
import { ProfileEditor } from "./preferences";
import { RunPanel } from "./run";

export function App() {
  const [session, setSession] = useState<Session | null>(null);
  const [expired, setExpired] = useState(false);
  const expire = useCallback(() => { setExpired(true); setSession(null); }, []);
  useEffect(() => {
    if (!session) return;
    const timer = setTimeout(expire, Math.max(0, session.expiresAt - Date.now()));
    return () => clearTimeout(timer);
  }, [session, expire]);

  return session
    ? <Workspace session={session} onExpired={expire} onSignOut={() => { setExpired(false); setSession(null); }} />
    : <Auth expired={expired} onSession={(value) => { setExpired(false); setSession(value); }} />;
}

function Auth({ expired, onSession }: { expired: boolean; onSession: (value: Session) => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [register, setRegister] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const session = await signIn(email.trim().toLowerCase(), password, register);
      setPassword("");
      onSession(session);
    } catch (cause) { setError(errorMessage(cause)); }
    finally { setBusy(false); }
  }

  return <main className="auth-screen">
    <div className="auth-box card">
      <Brand />
      <h1>{register ? "Create your account" : "Sign in to IdeAxis"}</h1>
      <p>{expired ? "Your session ended. Sign in to continue." : "Discover and evaluate your next project idea."}</p>
      <form className="stack" onSubmit={(event) => void submit(event)}>
        <label>Email<input type="email" required maxLength={254} autoComplete="username" value={email} onChange={(event) => setEmail(event.target.value)} /></label>
        <label>Password<input type="password" required minLength={register ? 12 : 1} maxLength={128}
          autoComplete={register ? "new-password" : "current-password"} value={password} onChange={(event) => setPassword(event.target.value)} />
          {register && <span className="field-hint">Use at least 12 characters.</span>}</label>
        {error && <Alert>{error}</Alert>}
        <button className="button primary" disabled={busy}>{busy ? <Busy>Please wait…</Busy> : register ? "Create account" : "Sign in"}</button>
      </form>
      <button type="button" className="text-button" disabled={busy} onClick={() => { setRegister(!register); setPassword(""); setError(""); }}>
        {register ? "Already have an account? Sign in" : "New to IdeAxis? Create an account"}
      </button>
    </div>
  </main>;
}

function firstName(email: string) {
  const first = email.split("@")[0].split(/[._+-]/)[0];
  return /^[a-z]{2,28}$/i.test(first) ? first.charAt(0).toUpperCase() + first.slice(1).toLowerCase() : "";
}

function Workspace({ session, onExpired, onSignOut }: { session: Session; onExpired: () => void; onSignOut: () => void }) {
  const api = useMemo(() => client(session, onExpired), [session, onExpired]);
  const [hash, setHash] = useState(window.location.hash);
  const route = parseRoute(hash);
  const history = hash === "#/history";
  const [profile, setProfile] = useState<Profile | null | undefined>();
  const [profileError, setProfileError] = useState("");
  const [profileRequest, setProfileRequest] = useState(0);
  const [profileEdit, setProfileEdit] = useState(0);
  const [modal, setModal] = useState<"settings" | "validate" | null>(null);
  const main = useRef<HTMLElement>(null);
  const page = route.page === "discover" ? "Discover" : "Dashboard";

  useEffect(() => {
    const move = () => setHash(window.location.hash);
    window.addEventListener("hashchange", move);
    return () => window.removeEventListener("hashchange", move);
  }, []);
  useEffect(() => {
    if (history) {
      const section = document.getElementById("recent");
      section?.focus();
      section?.scrollIntoView({ block: "start" });
    } else if (hash) {
      main.current?.focus({ preventScroll: true });
      window.scrollTo(0, 0);
    }
  }, [hash, history]);
  useEffect(() => {
    const abort = new AbortController();
    api.profile(abort.signal).then((value) => {
      if (!abort.signal.aborted) setProfile(value);
    }).catch((cause: unknown) => {
      if (abort.signal.aborted) return;
      if (cause instanceof ApiError && (cause.status === 404 || cause.code === "profile_required")) setProfile(null);
      else setProfileError(errorMessage(cause));
    });
    return () => abort.abort();
  }, [api, profileRequest]);
  const name = firstName(session.email);
  const navigateRun = (type: "discover" | "dashboard", id: string) => { window.location.hash = `/${type}/run/${id}`; };
  const retryProfile = () => { setProfileError(""); setProfileRequest((version) => version + 1); };
  const profileStatus = profileError
    ? <><Alert>{profileError}</Alert><button className="button secondary" onClick={retryProfile}>Retry profile</button></>
    : <div role="status"><Busy>Loading profile…</Busy></div>;

  return <div className="workspace">
    <a className="skip-link" href="#main-content" onClick={(event) => { event.preventDefault(); main.current?.focus(); }}>Skip to content</a>
    <aside className="sidebar">
      <a className="brand-link" href="#/dashboard" aria-label="IdeAxis Dashboard"><Brand /></a>
      <nav className="navigation" aria-label="Workspace">
        <a className="nav-item" href="#/dashboard" aria-current={route.page === "dashboard" && !history ? "page" : undefined}><LayoutDashboard size={19} /><span>Dashboard</span></a>
        <a className="nav-item" href="#/discover" aria-current={route.page === "discover" ? "page" : undefined}><Compass size={19} /><span>Discover</span></a>
        <button className="nav-item" type="button" onClick={() => setModal("validate")}><FlaskConical size={19} /><span>Validate</span></button>
        <a className="nav-item" href="#/history" aria-current={history ? "location" : undefined}><Clock3 size={19} /><span>History</span></a>
        <button className="nav-item" type="button" onClick={() => setModal("settings")}><Settings2 size={19} /><span>Settings</span></button>
      </nav>
      <div className="account">
        <span className="avatar" aria-hidden="true">{session.email[0].toUpperCase()}</span>
        <span className="account-copy"><strong>{name || "Account"}</strong><small>{session.email}</small></span>
        <button className="icon-button signout" type="button" aria-label="Sign out" title="Sign out" onClick={onSignOut}><LogOut size={17} /></button>
      </div>
    </aside>
    <div className="stage">
      <div className="topbar">
        <a className="mobile-brand" href="#/dashboard"><Brand /></a>
        <span className="breadcrumb"><span>Workspace</span><ChevronRight size={14} aria-hidden="true" /><strong>{page}</strong></span>
        <button className="icon-button mobile-signout" type="button" aria-label="Sign out" onClick={onSignOut}><LogOut size={18} /></button>
      </div>
      <main className="content" id="main-content" ref={main} tabIndex={-1}>
        {route.runId ? <RunPanel api={api} key={route.runId} runId={route.runId} back={`#/${route.page}`} />
          : route.page === "dashboard" ? <Dashboard api={api} firstName={name} onValidate={() => setModal("validate")} />
          : profile !== undefined ? <Discover api={api} profile={profile} key={profileEdit}
            onProfile={setProfile} onRun={(id) => navigateRun("discover", id)} onSettings={() => setModal("settings")} />
          : <div className="card padded">{profileStatus}</div>}
      </main>
    </div>
    {modal === "settings" && <Dialog title="Profile preferences" onClose={() => setModal(null)}>
      {profile !== undefined ? <ProfileEditor api={api} current={profile} onSave={(saved) => {
        setProfile(saved); setProfileEdit((version) => version + 1); setModal(null);
      }} /> : profileStatus}
    </Dialog>}
    {modal === "validate" && <Dialog title="Validate an idea" onClose={() => setModal(null)}>
      {profile ? <QuickValidate api={api} onRun={(id) => { setModal(null); navigateRun("dashboard", id); }} />
        : profile === null ? <><p className="muted">Set your profile preferences before starting an evaluation.</p>
          <button className="button primary" onClick={() => setModal("settings")}>Set up profile</button></>
        : profileStatus}
    </Dialog>}
  </div>;
}

function QuickValidate({ api, onRun }: { api: Client; onRun: (id: string) => void }) {
  const [idea, setIdea] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const pending = useRef<{ text: string; key: string }>();
  async function submit(event: FormEvent) {
    event.preventDefault();
    const text = idea.trim();
    if (!text) { setError("Describe the idea you want to validate."); return; }
    if (pending.current?.text !== text) pending.current = { text, key: crypto.randomUUID() };
    setError("");
    setBusy(true);
    try { onRun((await api.validate(text, pending.current.key)).run_id); }
    catch (cause) { setError(errorMessage(cause)); }
    finally { setBusy(false); }
  }
  return <form className="stack" onSubmit={(event) => void submit(event)}>
    <label>Your idea<textarea required rows={4} maxLength={4096} value={idea} onChange={(event) => setIdea(event.target.value)} placeholder="Describe what you want to build and who it helps." /></label>
    {error && <Alert>{error}</Alert>}
    <button className="button primary" disabled={busy}>{busy ? <Busy>Starting evaluation…</Busy> : "Start evaluation"}</button>
  </form>;
}
