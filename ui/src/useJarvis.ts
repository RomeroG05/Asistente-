import { useCallback, useEffect, useRef, useState } from "react";

export type JarvisState =
  | "offline"
  | "starting"
  | "sleeping"
  | "waking"
  | "listening"
  | "transcribing"
  | "thinking"
  | "speaking";

export interface Turn {
  id: number;
  role: "user" | "assistant";
  text: string;
  via?: string;
  t: number;
  streaming?: boolean;
  interrupted?: boolean;
}

export interface ActionEntry {
  id: number;
  kind: string;
  label: string;
  ok: boolean;
  detail?: string;
  t: number;
  seen: boolean;
}

export interface Music {
  title: string;
  open: boolean;
  playing: boolean;
  device?: string;
}

export interface Stats {
  cpu?: number;
  ram?: number;
  ram_used?: number;
  ram_total?: number;
  gpu?: number;
  vram?: number;
  gpu_temp?: number;
  gpu_name?: string;
  battery?: number;
  plugged?: boolean;
}

export interface Config {
  sensitivity: "baja" | "normal" | "alta";
  voice: string;
  rate: string;
  duck: number;
  hotkey_mute: string;
  hotkey_power: string;
}

export interface Settings {
  active: boolean;
  claps: boolean;
  wakeWord: boolean;
  muted: boolean;
  config: Config;
  hotkeyErrors: Record<string, string>;
  voices: Record<string, string>;
}

const DEFAULT_SETTINGS: Settings = {
  active: false, claps: false, wakeWord: false, muted: false,
  config: { sensitivity: "normal", voice: "es-ES-AlvaroNeural", rate: "+5%", duck: 0.2,
            hotkey_mute: "Ctrl+Alt+J", hotkey_power: "" },
  hotkeyErrors: {}, voices: {},
};

/** Niveles de audio: se leen desde el canvas sin provocar renders. */
export interface Levels {
  in: number;
  out: number;
}

type Event = Record<string, any>;

let nextId = 1;

export function useJarvis() {
  const [connected, setConnected] = useState(false);
  const [state, setState] = useState<JarvisState>("offline");
  const [detail, setDetail] = useState("");
  const [brain, setBrain] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [actions, setActions] = useState<ActionEntry[]>([]);
  const [music, setMusic] = useState<Music>({ title: "", open: false, playing: false });
  const [stats, setStats] = useState<Stats>({});
  const [settings, setSettings] = useState<Settings>(DEFAULT_SETTINGS);
  const levels = useRef<Levels>({ in: 0, out: 0 });
  const ws = useRef<WebSocket | null>(null);

  const handle = useCallback((ev: Event) => {
    switch (ev.type) {
      case "hello": {
        const snap = ev.snapshot ?? {};
        if (snap.state) handle(snap.state);
        if (snap.music) handle(snap.music);
        if (snap.stats) handle(snap.stats);
        if (snap.settings) handle(snap.settings);
        const hist: Event[] = ev.history ?? [];
        setTurns(
          hist
            .filter((h) => h.type === "user" || h.type === "assistant_done")
            .filter((h) => h.text)
            .map((h) => ({
              id: nextId++,
              role: h.type === "user" ? "user" : "assistant",
              text: h.text,
              via: h.via,
              interrupted: h.interrupted,
              t: h.t * 1000,
            })),
        );
        setActions(
          hist
            .filter((h) => h.type === "action")
            .map((h) => ({ id: nextId++, kind: h.kind, label: h.label, ok: h.ok,
                           detail: h.detail, t: h.t * 1000, seen: true }))
            .reverse(),
        );
        break;
      }
      case "settings":
        setSettings({
          active: !!ev.active, claps: !!ev.claps, wakeWord: !!ev.wake_word, muted: !!ev.muted,
          config: { ...DEFAULT_SETTINGS.config, ...(ev.config ?? {}) },
          hotkeyErrors: ev.hotkey_errors ?? {}, voices: ev.voices ?? {},
        });
        break;
      case "state":
        setState(ev.state);
        setDetail(ev.detail ?? "");
        if (ev.brain) setBrain(ev.brain);
        break;
      case "level":
        levels.current[ev.source === "out" ? "out" : "in"] = ev.value;
        break;
      case "user":
        setTurns((ts) => [...ts, { id: nextId++, role: "user", text: ev.text, via: ev.via, t: Date.now() }]);
        break;
      case "assistant_delta":
        setTurns((ts) => {
          const last = ts[ts.length - 1];
          if (last && last.role === "assistant" && last.streaming) {
            return [...ts.slice(0, -1), { ...last, text: last.text + ev.text }];
          }
          return [...ts, { id: nextId++, role: "assistant", text: ev.text.trimStart(), t: Date.now(), streaming: true }];
        });
        break;
      case "assistant_done":
        setTurns((ts) => {
          const last = ts[ts.length - 1];
          if (last && last.role === "assistant" && last.streaming) {
            return [...ts.slice(0, -1),
              { ...last, text: ev.text || last.text, streaming: false, interrupted: ev.interrupted }];
          }
          return ev.text
            ? [...ts, { id: nextId++, role: "assistant", text: ev.text, t: Date.now(), interrupted: ev.interrupted }]
            : ts;
        });
        break;
      case "action":
        setActions((as) => [
          { id: nextId++, kind: ev.kind, label: ev.label, ok: ev.ok, detail: ev.detail, t: Date.now(), seen: ev.ok },
          ...as,
        ].slice(0, 30));
        break;
      case "music":
        setMusic({ title: ev.title ?? "", open: !!ev.open, playing: !!ev.playing, device: ev.device ?? "" });
        break;
      case "stats":
        setStats(ev as Stats);
        break;
    }
  }, []);

  useEffect(() => {
    let closed = false;
    let retry = 0;
    let timer: number | undefined;

    const connect = () => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      const sock = new WebSocket(`${proto}://${location.host}/ws`);
      ws.current = sock;
      sock.onopen = () => {
        retry = 0;
        setConnected(true);
      };
      sock.onmessage = (m) => {
        try {
          handle(JSON.parse(m.data));
        } catch {
          /* mensaje no válido: se ignora */
        }
      };
      sock.onclose = () => {
        setConnected(false);
        setState("offline");
        levels.current = { in: 0, out: 0 };
        if (!closed) {
          retry = Math.min(retry + 1, 5);
          timer = window.setTimeout(connect, retry * 1000);
        }
      };
    };
    connect();
    return () => {
      closed = true;
      window.clearTimeout(timer);
      ws.current?.close();
    };
  }, [handle]);

  const send = useCallback((cmd: Event) => {
    if (ws.current?.readyState === WebSocket.OPEN) {
      ws.current.send(JSON.stringify(cmd));
      return true;
    }
    return false;
  }, []);

  const markSeen = useCallback((id: number) => {
    setActions((as) => as.map((a) => (a.id === id ? { ...a, seen: true } : a)));
  }, []);

  return { connected, state, detail, brain, turns, actions, music, stats, settings, levels, send, markSeen };
}
