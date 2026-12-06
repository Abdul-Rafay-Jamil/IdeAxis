import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Activity, Clock3, Compass, FlaskConical, LayoutDashboard, LogOut, Settings2, ChevronRight, Columns2, Trophy, Gauge } from "lucide-react";
import { AgenticOps } from "./agenticops";
import { CompareIdeas } from "./compare";
import { History } from "./history";
import { ApiError, client, errorMessage, onboarding, parseRoute, restoreSession, signOut, type Client, type OnboardingState, type Profile, type Session } from "./api";
import { Auth, Onboarding } from "./auth";
import { Alert, Brand, Busy, Dialog } from "./components";
import { Dashboard } from "./dashboard";
import { Discover } from "./discover";
import { IdeaView } from "./idea-views";
import { ProfileEditor } from "./preferences";
import { RunPanel } from "./run";
import { Results } from "./results";
import { Validate } from "./validate";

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
    window.history.replaceState(null, "", "#/login");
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
  const dirty = useRef(false);
  const changeDirty = useCallback((value: boolean) => { dirty.current = value; }, []);
  const confirmLeave = useCallback(() => !dirty.current || window.confirm("Discard your unsaved profile changes?"), []);
  function leave() {
    if (!confirmLeave()) return;
    setLeaving(true);
    setLogoutError("");
    void onSignOut().catch((cause: unknown) => setLogoutError(errorMessage(cause))).finally(() => setLeaving(false));
  }
  const [hash, setHash] = useState(window.location.hash);
  const route = parseRoute(hash);
  const [location, query] = hash.split("?");
  const workspacePages = { "#/history": "History", "#/compare": "Compare Ideas", "#/settings": "Profile & Settings", "#/agenticops": "AgenticOps" };
  const workspacePage = workspacePages[location as keyof typeof workspacePages];
  const [profile, setProfile] = useState<Profile | null | undefined>();
  const [profileError, setProfileError] = useState("");
  const [profileRequest, setProfileRequest] = useState(0);
  const [profileEdit, setProfileEdit] = useState(0);
  const [ideaId, setIdeaId] = useState("");
  const main = useRef<HTMLElement>(null);
  const page = workspacePage ?? (route.result ? "Results & Verdict" : route.runId ? "Live Analysis" : route.page === "discover" ? "Discover" : route.page === "validate" ? "Validate" : "Dashboard");
  const orbital = page === "Dashboard" && !route.runId;
  const evaluation = route.page !== "dashboard" || !!route.runId;
  const runPath = route.runId ? `#/${route.page}/run/${route.runId}` : "";

  useEffect(() => {
    const move = () => {
      const next = window.location.hash;
      if (next === hash) return;
      if (!confirmLeave()) {
        window.history.replaceState(null, "", hash);
        return;
      }
      dirty.current = false;
      setHash(next);
    };
    window.addEventListener("hashchange", move);
    return () => window.removeEventListener("hashchange", move);
  }, [confirmLeave, hash]);
  useEffect(() => {
    if (hash) {
      main.current?.focus({ preventScroll: true });
      window.scrollTo(0, 0);
    }
  }, [hash]);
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
  const navigateRun = (type: "discover" | "validate", id: string) => { window.location.hash = `/${type}/run/${id}`; };
  const openSettings = () => { window.location.hash = "/settings"; };
  const retryProfile = () => { setProfileError(""); setProfileRequest((version) => version + 1); };
  const profileStatus = profileError
    ? <><Alert>{profileError}</Alert><button className="button secondary" onClick={retryProfile}>Retry profile</button></>
    : <div role="status"><Busy>Loading profile…</Busy></div>;

  return <div className={orbital ? "workspace orbital-workspace" : evaluation ? "workspace evaluation-workspace" : "workspace"}>
    <a className="skip-link" href="#main-content" onClick={(event) => { event.preventDefault(); main.current?.focus(); }}>Skip to content</a>
    <aside className="sidebar">
      <a className="brand-link" href="#/dashboard" aria-label="IdeAxis Dashboard"><Brand /></a>
      <nav className="navigation" aria-label="Workspace">
        <a className="nav-item" href="#/dashboard" aria-current={page === "Dashboard" ? "page" : undefined}><LayoutDashboard size={19} /><span>Dashboard</span></a>
        <a className="nav-item" href="#/discover" aria-current={route.page === "discover" && !runPath ? "page" : undefined}><Compass size={19} /><span>Discover</span></a>
        <a className="nav-item" href="#/validate" aria-current={route.page === "validate" && !runPath ? "page" : undefined}><FlaskConical size={19} /><span>Validate</span></a>
        {runPath && <a className="nav-item run-nav" href={runPath} aria-current={!route.result ? "page" : undefined}><Activity size={19} /><span>Live Analysis</span></a>}
        {route.result && <a className="nav-item run-nav" href={hash} aria-current="page"><Trophy size={19} /><span>Results &amp; Verdict</span></a>}
        <a className="nav-item" href="#/history" aria-current={page === "History" ? "page" : undefined}><Clock3 size={19} /><span>History</span></a>
        <a className="nav-item" href="#/compare" aria-current={page === "Compare Ideas" ? "page" : undefined}><Columns2 size={19} /><span>Compare</span></a>
        <a className="nav-item" href="#/settings" aria-label="Profile & Settings" aria-current={page === "Profile & Settings" ? "page" : undefined}><Settings2 size={19} /><span><span className="settings-prefix">Profile &amp; </span>Settings</span></a>
        <a className="nav-item" href="#/agenticops" aria-current={page === "AgenticOps" ? "page" : undefined}><Gauge size={19} /><span>AgenticOps</span></a>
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
      <main className={orbital ? "content orbital-content" : evaluation ? "content evaluation-content" : "content"} id="main-content" ref={main} tabIndex={-1}>
        {logoutError && <Alert>{logoutError}</Alert>}
        {page === "History" ? <History api={api} onIdea={setIdeaId} />
          : page === "Compare Ideas" ? <CompareIdeas key={hash} api={api} query={new URLSearchParams(query)} />
          : page === "AgenticOps" ? <AgenticOps api={api} />
          : page === "Profile & Settings" ? <section className="records-page">
            <header className="page-heading"><h1>Profile &amp; Settings</h1><p>Your saved preferences apply to new Discover and Validate evaluations.</p></header>
            {profile === undefined ? profileStatus : <ProfileEditor api={api} current={profile}
              onSave={(saved) => { setProfile(saved); setProfileEdit((version) => version + 1); }} onDirtyChange={changeDirty} />}
          </section>
          : route.runId ? route.result
          ? <Results api={api} key={hash} runId={route.runId} ideaId={route.ideaId} back={runPath} />
          : <RunPanel api={api} key={route.runId} runId={route.runId} back={`#/${route.page}`} />
          : route.page === "dashboard" ? <Dashboard api={api} firstName={name} email={session.email} profile={profile}
            profileStatus={profileStatus} onIdea={setIdeaId}
            onValidate={() => { window.location.hash = "/validate"; }} onSettings={openSettings} />
          : profile === undefined ? <div className="card padded">{profileStatus}</div>
          : route.page === "discover" ? <Discover api={api} profile={profile} key={profileEdit}
            onProfile={setProfile} onRun={(id) => navigateRun("discover", id)} onSettings={openSettings} />
          : <Validate api={api} profile={profile} onRun={(id) => navigateRun("validate", id)} onSettings={openSettings} />}
      </main>
    </div>
    {ideaId && <Dialog title="Idea details" onClose={() => setIdeaId("")}><IdeaView key={ideaId} id={ideaId} api={api} close={() => setIdeaId("")} /></Dialog>}
  </div>;
}
