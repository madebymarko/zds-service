import { Link } from "react-router-dom";
import { Card } from "../../components/bits";
import { InstallCard, NotificationsCard } from "../../components/Device";
import { useSession } from "../../session";
import { ClientSites } from "./Sites";

/**
 * The account page, for every role. Installing to the home screen is part of
 * the handover, not an optional extra: on iOS, Safari delivers Web Push only
 * once the app has been added there.
 */
export function Account() {
  const { me, signOut } = useSession();

  return (
    <>
      <h2>Your account</h2>
      <p className="lede">
        {me?.name} · {me?.email}
      </p>

      {me?.role === "client" ? <ClientSites /> : null}
      {me?.role === "office" ? (
        <Card>
          <h3>Clients</h3>
          <p className="muted" style={{ margin: 0 }}>
            See and edit clients' details, and email one of them or all of them.
          </p>
          <div className="actions">
            <Link className="btn" to="/clients">
              Manage clients
            </Link>
          </div>
        </Card>
      ) : null}
      {me?.role === "office" ? (
        <Card>
          <h3>Technicians</h3>
          <p className="muted" style={{ margin: 0 }}>
            Add a technician, choose what they work on, or deactivate one.
          </p>
          <div className="actions">
            <Link className="btn" to="/technicians">
              Manage technicians
            </Link>
          </div>
        </Card>
      ) : null}
      {me?.role === "office" ? (
        <Card>
          <h3>Admins</h3>
          <p className="muted" style={{ margin: 0 }}>
            Add another admin, or deactivate one.
          </p>
          <div className="actions">
            <Link className="btn" to="/admins">
              Manage admins
            </Link>
          </div>
        </Card>
      ) : null}
      <NotificationsCard />
      <InstallCard />

      <div className="actions">
        <button className="quiet" onClick={() => void signOut()}>
          Sign out
        </button>
      </div>
    </>
  );
}
