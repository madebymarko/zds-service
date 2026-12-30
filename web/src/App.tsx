import { Link, Navigate, NavLink, Route, Routes, useLocation } from "react-router-dom";
import { SessionProvider, useSession } from "./session";
import { Loading } from "./components/bits";
import { PushNudge } from "./components/Device";
import { SignIn } from "./routes/SignIn";
import { ClientFaults } from "./routes/client/Faults";
import { ReportFault } from "./routes/client/Report";
import { ClientFault } from "./routes/client/Fault";
import { Account } from "./routes/client/Account";
import { OfficeBoard } from "./routes/office/Board";
import { OfficeFault } from "./routes/office/Fault";
import { OfficeInvoices } from "./routes/office/Invoices";
import { OfficeFeedback } from "./routes/office/Feedback";
import { Unsubscribe } from "./routes/Unsubscribe";
import { OfficeClient } from "./routes/office/Client";
import { OfficeClients } from "./routes/office/Clients";
import { OfficeAdmins } from "./routes/office/Admins";
import { OfficeTechnicians } from "./routes/office/Technicians";
import { TechJobs } from "./routes/tech/Jobs";
import { TechJob } from "./routes/tech/Job";
import { InvoicePage } from "./routes/Invoice";
import { InstallationPage } from "./routes/Installation";
import { Installations } from "./routes/Installations";
import { JobCards } from "./routes/JobCards";
import { TechInstall } from "./routes/tech/Install";

/** The three role-gated areas. The server scopes the data; this only routes. */
function Areas() {
  const { me, loading, offline, refresh } = useSession();
  const location = useLocation();

  if (loading) return <Loading what="Signing you in" />;
  if (offline) return <Offline onRetry={() => void refresh()} />;
  if (!me) return <SignIn />;

  if (me.role === "office") {
    return (
      <>
        <Shell title="ZDS Admin">
          <Routes>
            <Route path="/" element={<OfficeBoard />} />
            <Route path="/faults/:id" element={<OfficeFault />} />
            <Route path="/invoices" element={<OfficeInvoices />} />
            <Route path="/invoices/:id" element={<InvoicePage />} />
            <Route path="/feedback" element={<OfficeFeedback />} />
            <Route path="/technicians" element={<OfficeTechnicians />} />
            <Route path="/clients" element={<OfficeClients />} />
            <Route path="/clients/:id" element={<OfficeClient />} />
            <Route path="/admins" element={<OfficeAdmins />} />
            <Route path="/installations" element={<Installations />} />
            <Route path="/installations/:id" element={<InstallationPage />} />
            <Route path="/job-cards" element={<JobCards />} />
            <Route path="/account" element={<Account />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Shell>
        <Tabs
          items={[
            { to: "/", label: "Board" },
            { to: "/invoices", label: "Invoices" },
            { to: "/feedback", label: "Feedback" },
            { to: "/installations", label: "Installs" },
            { to: "/job-cards", label: "Job cards" },
          ]}
          at={location.pathname}
        />
      </>
    );
  }

  if (me.role === "technician") {
    return (
      <>
        <Shell title="ZDS Jobs">
          <Routes>
            <Route path="/" element={<TechJobs />} />
            <Route path="/faults/:id" element={<TechJob />} />
            <Route path="/invoices/:id" element={<InvoicePage />} />
            <Route path="/install" element={<TechInstall />} />
            <Route path="/installations" element={<Installations />} />
            <Route path="/installations/:id" element={<InstallationPage />} />
            <Route path="/job-cards" element={<JobCards />} />
            <Route path="/account" element={<Account />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Shell>
        <Tabs
          items={[
            { to: "/", label: "Jobs" },
            { to: "/install", label: "Install" },
            { to: "/installations", label: "Reports" },
            { to: "/job-cards", label: "Job cards" },
          ]}
          at={location.pathname}
        />
      </>
    );
  }

  return (
    <>
      <Shell title="ZDS Service">
        <Routes>
          <Route path="/" element={<ClientFaults />} />
          <Route path="/report" element={<ReportFault />} />
          <Route path="/faults/:id" element={<ClientFault />} />
          <Route path="/invoices/:id" element={<InvoicePage />} />
          <Route path="/account" element={<Account />} />
          <Route path="/installations/:id" element={<InstallationPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Shell>
      <Tabs
        items={[
          { to: "/", label: "My faults" },
          { to: "/report", label: "Report" },
          { to: "/account", label: "Account" },
        ]}
        at={location.pathname}
      />
    </>
  );
}

/** No network. The shell came from the service worker; the data cannot. */
function Offline({ onRetry }: { onRetry: () => void }) {
  return (
    <main>
      <h2>No connection</h2>
      <p className="lede">
        ZDS opened from your phone, but it cannot reach the office right now.
      </p>
      <div className="card">
        <p className="muted" style={{ marginTop: 0 }}>
          Your faults and invoices all live on the server, so there is
          nothing to show until you have signal again. Nothing you have reported
          is lost.
        </p>
        <div className="actions">
          <button onClick={onRetry}>Try again</button>
        </div>
      </div>
    </main>
  );
}

function Shell({ title, children }: { title: string; children: React.ReactNode }) {
  const { me } = useSession();
  const location = useLocation();
  return (
    <>
      <header className="bar">
        <h1>{title}</h1>
        <Link className="who" to="/account" aria-label="Your account and notifications">
          {me?.name} · Account
        </Link>
      </header>
      <main>
        {location.pathname === "/" ? <PushNudge /> : null}
        {children}
      </main>
    </>
  );
}

function Tabs({
  items,
  at,
}: {
  items: { to: string; label: string }[];
  at: string;
}) {
  return (
    <nav className="tabs">
      {items.map((item) => (
        <NavLink
          key={item.to}
          to={item.to}
          className={
            item.to === "/" ? (at === "/" ? "on" : "") : at === item.to || at.startsWith(`${item.to}/`) ? "on" : ""
          }
        >
          {item.label}
        </NavLink>
      ))}
    </nav>
  );
}

export function App() {
  // Opened from an email, by someone who may not be signed in.
  if (useLocation().pathname === "/unsubscribe") return <Unsubscribe />;
  return (
    <div className="app">
      <SessionProvider>
        <Areas />
      </SessionProvider>
    </div>
  );
}
