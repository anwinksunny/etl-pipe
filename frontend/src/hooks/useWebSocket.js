import { useEffect, useState } from "react";
import {
  connectWebSocket,
  disconnectWebSocket,
  subscribeToWebSocket,
} from "../services/websocket";

export default function useWebSocket() {
  const [status, setStatus] = useState("disconnected");
  const [lastMessage, setLastMessage] = useState(null);

  useEffect(() => {
    const unsubscribe = subscribeToWebSocket((event, payload) => {
      if (event === "connection") {
        setStatus(payload.status);
      }
      if (event === "message") {
        setLastMessage(payload);
      }
    });

    connectWebSocket();

    return () => {
      unsubscribe();
      disconnectWebSocket();
    };
  }, []);

  return { status, lastMessage };
}
