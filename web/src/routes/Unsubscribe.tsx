import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { Card, Note } from "../components/bits";

/**
 * From the link in an email to all clients; no sign-in. It takes a tap, because
 * mail scanners open every link and would otherwise unsubscribe people.
 */
export function Unsubscribe() {
  const [params] = useSearchParams();
  const [state, setState] = useState<"ask" | "busy" | "done" | "failed">("ask");

  async function leave() {
    setState("busy");
    try {
      await api.mailing.unsubscribe(params.get("token") ?? "");
      setState("done");
    } catch {
      setState("failed");
    }
  }

  return (
    <div className="app">
      <header className="bar">
        <h1>ZDS Service</h1>
      </header>
      <main>
        <h2>Mailing list</h2>
        <Card>
          {state === "done" ? (
            <Note tone="good" title="You have been unsubscribed">
              You will still get sign-in codes and emails about your own faults and installations.
            </Note>
          ) : (
            <>
              <p style={{ marginTop: 0 }}>Stop getting news emails from ZDS?</p>
              {state === "failed" ? (
                <Note tone="bad">
                  That did not work. Try again, or reply to the email and ask us to remove you.
                </Note>
              ) : null}
              <div className="actions">
                <button disabled={state === "busy"} onClick={() => void leave()}>
                  Unsubscribe
                </button>
              </div>
            </>
          )}
        </Card>
      </main>
    </div>
  );
}
