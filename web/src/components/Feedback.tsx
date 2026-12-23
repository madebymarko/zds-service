import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ApiError, api, when, type FeedbackOut } from "../api/client";
import { Card, Note } from "./bits";

export function Stars({ rating }: { rating: number }) {
  return (
    <span className="stars" aria-label={`${rating} out of 5`}>
      {"★".repeat(rating)}
      <span className="off">{"★".repeat(5 - rating)}</span>
    </span>
  );
}

/** One to five stars, as buttons. */
export function RateInput({ rating, onChange }: { rating: number; onChange: (n: number) => void }) {
  return (
    <div className="rate" role="radiogroup" aria-label="Rating">
      {[1, 2, 3, 4, 5].map((n) => (
        <button
          key={n}
          role="radio"
          aria-checked={rating === n}
          aria-label={`${n} out of 5`}
          className={n <= rating ? "on" : ""}
          onClick={() => onChange(n)}
        >
          ★
        </button>
      ))}
    </div>
  );
}

/** What the client said. Read-only: the client's own, or for the admin. */
export function FeedbackShown({ feedback }: { feedback: FeedbackOut }) {
  return (
    <Card>
      <h3>Feedback</h3>
      <dl className="facts">
        <dt>Fixed?</dt>
        <dd>{feedback.resolved === null ? "—" : feedback.resolved ? "Yes" : "No"}</dd>
        <dt>Rating</dt>
        <dd>
          <Stars rating={feedback.rating} />
        </dd>
        <dt>Given</dt>
        <dd>{when(feedback.submitted_at)}</dd>
      </dl>
      {feedback.comment ? (
        <p style={{ whiteSpace: "pre-wrap", margin: "10px 0 0" }}>{feedback.comment}</p>
      ) : null}
      {feedback.child_fault_id ? (
        <p className="muted" style={{ margin: "10px 0 0" }}>
          Reopened as a return visit.{" "}
          <Link to={`/faults/${feedback.child_fault_id}`}>See the new fault</Link>.
        </p>
      ) : null}
    </Card>
  );
}

/** The feedback on a fault, if any. Shown on the client's and the admin's fault pages. */
export function useFaultFeedback(faultId: string, state: string) {
  const [feedback, setFeedback] = useState<FeedbackOut | null>(null);
  const [loaded, setLoaded] = useState(false);
  const reload = useCallback(async () => {
    try {
      setFeedback(await api.feedback.forFault(faultId));
    } catch {
      setFeedback(null);
    }
    setLoaded(true);
  }, [faultId]);
  useEffect(() => {
    void reload();
  }, [reload, state]);
  return { feedback, loaded, reload };
}

/**
 * "Was the fault resolved?" Asked once the job is closed. "No" reopens it as a
 * return visit, so the client sees the return-visit notice before they send it.
 */
export function FeedbackAsk({ faultId, onGiven }: { faultId: string; onGiven: () => void }) {
  const navigate = useNavigate();
  const [resolved, setResolved] = useState<boolean | null>(null);
  const [rating, setRating] = useState(0);
  const [comment, setComment] = useState("");
  const [stillWrong, setStillWrong] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    if (resolved === false && notice === null) {
      void api.faults.chargeNotice(true).then((n) => setNotice(n.text));
    }
  }, [resolved, notice]);

  const ready =
    resolved !== null &&
    rating > 0 &&
    (resolved || (stillWrong.trim().length >= 3 && notice !== null));

  async function send() {
    if (resolved === null) return;
    setBusy(true);
    setProblem(null);
    try {
      const given = await api.feedback.give(faultId, {
        resolved,
        rating,
        comment: comment.trim() || null,
        still_wrong: resolved ? null : stillWrong.trim(),
        charge_notice_text: resolved ? null : notice,
      });
      if (given.child_fault_id) navigate(`/faults/${given.child_fault_id}`);
      else onGiven();
    } catch (error) {
      const detail = error instanceof ApiError ? error.detail : "Something went wrong.";
      if (detail.includes("charge notice has changed")) {
        setNotice((await api.faults.chargeNotice(true)).text);
        setProblem("The return-visit terms have just changed. Read them again, then send.");
      } else {
        setProblem(detail);
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <h3>Was the fault resolved?</h3>
      <div className="choice">
        <button
          className={resolved === true ? "" : "quiet"}
          aria-pressed={resolved === true}
          onClick={() => setResolved(true)}
        >
          Yes, it is fixed
        </button>
        <button
          className={resolved === false ? "danger" : "quiet"}
          aria-pressed={resolved === false}
          onClick={() => setResolved(false)}
        >
          No, it is not
        </button>
      </div>

      {resolved === false ? (
        <>
          {notice ? (
            <Note tone="warn" title="A return visit">
              {notice}
            </Note>
          ) : null}
          <label htmlFor="still-wrong">What is it doing now?</label>
          <textarea
            id="still-wrong"
            value={stillWrong}
            onChange={(e) => setStillWrong(e.target.value)}
            placeholder="The gate hums again and does not open."
          />
        </>
      ) : null}

      {resolved !== null ? (
        <>
          <label>How was the work?</label>
          <RateInput rating={rating} onChange={setRating} />
          <label htmlFor="comment">Anything to add? (optional)</label>
          <textarea
            id="comment"
            style={{ minHeight: 70 }}
            value={comment}
            onChange={(e) => setComment(e.target.value)}
          />
          <div className="actions">
            <button disabled={busy || !ready} onClick={() => void send()}>
              {busy ? <span className="spin" /> : null}
              {resolved ? "Send feedback" : "Send, and book a return visit"}
            </button>
          </div>
        </>
      ) : null}

      {problem ? <Note tone="bad">{problem}</Note> : null}
    </Card>
  );
}
