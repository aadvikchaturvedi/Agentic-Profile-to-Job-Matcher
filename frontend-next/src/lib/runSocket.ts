export interface WsEvent {
  type: "event" | "complete" | "error";
  data: {
    agent?: string;
    status?: string;
    message?: string;
    timestamp?: string;
    run_id?: string;
    job_count?: number;
  };
}

interface Handlers {
  onOpen: () => void;
  onEvent: (event: WsEvent) => void;
  onDown: (willRetry: boolean) => void;
}

const MAX_RETRIES = 6;
const MAX_DELAY_MS = 30000;
/** Closed on purpose (1000) or refused (1008): reconnecting won't help. */
const FINAL_CODES = [1000, 1008];

/** Streams one run's events, reconnecting only after unexpected drops.
 *  Returns a function that disconnects for good. */
export function openRunSocket(url: string, clientId: string, handlers: Handlers): () => void {
  let ws: WebSocket;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let retries = 0;
  let done = false;

  function connect() {
    ws = new WebSocket(url);
    ws.onopen = () => {
      if (done) return;
      ws.send(JSON.stringify({ client_id: clientId }));
      handlers.onOpen();
    };
    ws.onmessage = (msg) => {
      if (done) return;
      let event: WsEvent;
      try {
        event = JSON.parse(msg.data);
      } catch {
        return;
      }
      // Reset only once data flows, so accept-then-drop loops still hit the cap.
      retries = 0;
      handlers.onEvent(event);
      if (event.type === "complete") {
        done = true;
        handlers.onDown(false);
        ws.close(1000);
      }
    };
    ws.onclose = (e) => {
      if (done) return;
      const willRetry = !FINAL_CODES.includes(e.code) && retries < MAX_RETRIES;
      handlers.onDown(willRetry);
      if (!willRetry) {
        done = true;
        return;
      }
      timer = setTimeout(connect, Math.min(1000 * 2 ** retries, MAX_DELAY_MS));
      retries += 1;
    };
  }

  connect();
  return () => {
    done = true;
    clearTimeout(timer);
    ws.close(1000);
  };
}
