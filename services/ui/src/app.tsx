import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Clock3, Compass, FlaskConical, LayoutDashboard, LogOut, Settings2, ChevronRight, Columns2 } from "lucide-react";
import { ApiError, client, errorMessage, onboarding, parseRoute, restoreSession, signOut, type Client, type OnboardingState, type Profile, type Session } from "./api";
import { Auth, Onboarding } from "./auth";
import { Alert, Brand, Busy, Dialog } from "./components";
import { Dashboard } from "./dashboard";
import { Discover } from "./discover";
import { CompareIdeas, IdeaView } from "./idea-views";
import { ProfileEditor } from "./preferences";
import { RunPanel } from "./run";

export function App() {
  const [session, setSession] = useState<Session | null | undefined>();
  const [setup, setSetup] = useState<OnboardingState>();
  const [error, setError] = useState("");
  const [expired, setExpired] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const expire = useCallback(() => {
    if (window.location.hash === "#/sign-up") window.location.hash = "/login";
    setExpired(true);
    setSession(null);
    setSetup(undefined);
  }, []);
  const api = useMemo(() => client(expire), [expire]);

  useEffect(() => {
    const abort = new AbortController();
    restoreSession(abort.signal).then((value) => {
      if (!abort.signal.aborted) setSession(value);
    }).catch((cause: unknown) => {
      if (!abort.signal.aborted) setError(errorMessage(cause));
    });
    return () => abort.abort();
  }, [attempt]);
  useEffect(() => {
    if (!session) return;
    const abort = new AbortController();
    onboarding(abort.signal).then((value) => {
      if (abort.signal.aborted) return;
      if (!value.profile_complete) {
        window.history.replaceState(null, "", "#/onboarding");
      } else if (["#/sign-up", "#/login", "#/onboarding"].includes(window.location.hash)) {
        window.history.replaceState(null, "", "#/dashboard");
      }
      setSetup(value);
    }).catch((cause: unknown) => {
      if (abort.signal.aborted) return;
      if (cause instanceof ApiError && cause.status === 401) expire();
      else setError(errorMessage(cause));
    });
    const timer = setTimeout(expire, Math.max(0, session.expiresAt - Date.now()));
    return () => { abort.abort(); clearTimeout(timer); };
  }, [session, attempt, expire]);

  async function leave() {
    await signOut();
    window.location.hash = "/login";
    setExpired(false);
    setSession(null);
    setSetup(undefined);
  }

  if (error) return <main className="auth-screen"><div className="auth-box card">
    <Alert>{error}</Alert><button className="button secondary" onClick={() => {
      setError(""); setAttempt((value) => value + 1);
    }}>Try again</button>
  </div></main>;
  if (session === undefined || (session && !setup)) return <main className="auth-screen" role="status"><Busy>Opening your workspace…</Busy></main>;
  if (!session) return <Auth expired={expired} onSession={(value) => { setExpired(false); setSession(value); }} />;
  if (setup && !setup.profile_complete) return <Onboarding draft={setup.draft} api={api} onSignOut={leave} onComplete={() => {
    window.location.hash = "/dashboard";
    setSetup({ profile_complete: true, draft: null });
  }} />;
  return <Workspace api={api} session={session} onSignOut={leave} />;
}

function firstName(email: string) {
  const first = email.split("@")[0].split(/[._+-]/)[0];
  return /^[a-z]{2,28}$/i.test(first) ? first.charAt(0).toUpperCase() + first.slice(1).toLowerCase() : "";
}

function Workspace({ api, session, onSignOut }: { api: Client; session: Session; onSignOut: () => Promise<void> }) {
  const [leaving, setLeaving] = useState(false);
  const [logoutError, setLogoutError] = useState("");
  function leave() {
    setLeaving(true);
    setLogoutError("");
    void onSignOut().catch((cause: unknown) => setLogoutError(errorMessage(cause))).finally(() => setLeaving(false));
  }
  const [hash, setHash] = useState(window.location.hash);
  const route = parseRoute(hash);
  const history = hash === "#/history";
  const [profile, setProfile] = useState<Profile | null | undefined>();
  const [profileError, setProfileError] = useState("");
  const [profileRequest, setProfileRequest] = useState(0);
  const [profileEdit, setProfileEdit] = useState(0);
  const [modal, setModal] = useState<"settings" | "validate" | "compare" | null>(null);
  const [ideaId, setIdeaId] = useState("");
  const main = useRef<HTMLElement>(null);
  const page = history ? "History" : route.page === "discover" ? "Discover" : "Dashboard";
  const orbital = page === "Dashboard" && !route.runId;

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

  return <div className={orbital ? "workspace orbital-workspace" : "workspace"}>
    <a className="skip-link" href="#main-content" onClick={(event) => { event.preventDefault(); main.current?.focus(); }}>Skip to content</a>
    <aside className="sidebar">
      <a className="brand-link" href="#/dashboard" aria-label="IdeAxis Dashboard"><Brand /></a>
      <nav className="navigation" aria-label="Workspace">
        <a className="nav-item" href="#/dashboard" aria-current={route.page === "dashboard" && !history ? "page" : undefined}><LayoutDashboard size={19} /><span>Dashboard</span></a>
        <a className="nav-item" href="#/discover" aria-current={route.page === "discover" ? "page" : undefined}><Compass size={19} /><span>Discover</span></a>
        <button className="nav-item" type="button" onClick={() => setModal("validate")}><FlaskConical size={19} /><span>Validate</span></button>
        <a className="nav-item" href="#/history" aria-current={history ? "location" : undefined}><Clock3 size={19} /><span>History</span></a>
        <button className="nav-item" type="button" onClick={() => setModal("compare")}><Columns2 size={19} /><span>Compare</span></button>
        <button className="nav-item" type="button" aria-label="Profile & Settings" onClick={() => setModal("settings")}><Settings2 size={19} /><span><span className="settings-prefix">Profile &amp; </span>Settings</span></button>
      </nav>
      <div className="account">
        <span className="avatar" aria-hidden="true">{session.email[0].toUpperCase()}</span>
        <span className="account-copy"><strong>{name || "Account"}</strong><small>{session.email}</small></span>
        <button className="icon-button signout" type="button" aria-label="Sign out" title="Sign out" disabled={leaving} onClick={leave}><LogOut size={17} /></button>
      </div>
    </aside>
    <div className="stage">
      <div className="topbar">
        <a className="mobile-brand" href="#/dashboard"><Brand /></a>
        <span className="breadcrumb"><span>Workspace</span><ChevronRight size={14} aria-hidden="true" /><strong>{page}</strong></span>
        <button className="icon-button mobile-signout" type="button" aria-label="Sign out" disabled={leaving} onClick={leave}><LogOut size={18} /></button>
      </div>
      <main className={orbital ? "content orbital-content" : "content"} id="main-content" ref={main} tabIndex={-1}>
        {logoutError && <Alert>{logoutError}</Alert>}
        {route.runId ? <RunPanel api={api} key={route.runId} runId={route.runId} back={`#/${route.page}`} />
          : route.page === "dashboard" ? <Dashboard api={api} firstName={name} email={session.email} profile={profile}
            profileStatus={profileStatus} history={history} onIdea={setIdeaId}
            onValidate={() => setModal("validate")} onSettings={() => setModal("settings")} />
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
    {modal === "compare" && <Dialog title="Compare ideas" onClose={() => setModal(null)}><CompareIdeas api={api} /></Dialog>}
    {ideaId && <Dialog title="Idea details" onClose={() => setIdeaId("")}><IdeaView key={ideaId} id={ideaId} api={api} close={() => setIdeaId("")} /></Dialog>}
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
