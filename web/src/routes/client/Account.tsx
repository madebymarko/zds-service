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
