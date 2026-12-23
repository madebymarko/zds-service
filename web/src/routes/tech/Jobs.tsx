import { useCallback, useEffect, useState } from "react";
import { api, when, type FaultOut } from "../../api/client";
import { Card, Empty, FaultRow, Loading, STATE_WORDS } from "../../components/bits";
import { useLiveUpdates } from "../../live";

export function TechJobs() {
  const [jobs, setJobs] = useState<FaultOut[] | null>(null);

  const load = useCallback(async () => {
    setJobs(await api.jobs.mine());
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useLiveUpdates(load);

  if (!jobs) return <Loading what="Fetching your jobs" />;

  return (
    <>
      <h2>Your jobs</h2>
      <p className="lede">Oldest first. Each one was assigned to you because you have the skill for it.</p>

      {jobs.length === 0 ? (
        <Card>
          <Empty>Nothing assigned to you right now.</Empty>
        </Card>
      ) : (
        <Card flush>
          {jobs.map((job) => (
            <FaultRow
              key={job.id}
              id={job.id}
              state={job.state}
              title={job.description.slice(0, 70)}
              meta={`${STATE_WORDS[job.state]} · reported ${when(job.created_at)}`}
              to={`/faults/${job.id}`}
            />
          ))}
        </Card>
      )}
    </>
  );
}
