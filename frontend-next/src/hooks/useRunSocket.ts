import { useEffect, useState } from "react";
import { getWsUrl } from "@/lib/api";
import { getClientId } from "@/lib/clientId";
import { openRunSocket, type WsEvent } from "@/lib/runSocket";

export type { WsEvent };

export function useRunSocket(runId: string | null) {
  const [events, setEvents] = useState<WsEvent[]>([]);
  const [connected, setConnected] = useState(false);
  const [reconnecting, setReconnecting] = useState(false);

  useEffect(() => {
    setEvents([]);
    setConnected(false);
    setReconnecting(false);
    if (!runId) return;
    return openRunSocket(getWsUrl(runId), getClientId(), {
      onOpen: () => {
        setEvents([]); // the server replays the full history on each connect
        setConnected(true);
        setReconnecting(false);
      },
      onEvent: (event) => setEvents((prev) => [...prev, event]),
      onDown: (willRetry) => {
        setConnected(false);
        setReconnecting(willRetry);
      },
    });
  }, [runId]);

  return { events, connected, reconnecting };
}
