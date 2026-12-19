import { useEffect, useRef, useState } from "react";
import {
  ArrowUp, Check, Hand, Mic, MicOff, Pause, Play, Power, Settings, SkipBack, SkipForward, Square, X,
} from "lucide-react";
import { Orb } from "./Orb";
import { SettingsDialog } from "./Settings";
import { useJarvis, type ActionEntry, type JarvisState, type Stats } from "./useJarvis";

const STATE_LABEL: Record<JarvisState, string> = {
  offline: "Sin conexión",
  starting: "Iniciando",
  sleeping: "Apagado",
  waking: "Despertando",
  listening: "Escuchando",
  transcribing: "Transcribiendo",
  thinking: "Pensando",
  speaking: "Hablando",
};

const STATE_HINT: Partial<Record<JarvisState, string>> = {
  offline: "Buscando al servicio de Jarvis…",
  starting: "Cargando voz y modelos",
  sleeping: "Pulse Iniciar para que le escuche",
  listening: "Diga «Jarvis» y su orden",
  thinking: "Pulse Esc para cancelar",
  speaking: "Pulse Esc para interrumpir",
};

const ACTION_VERB: Record<string, string> = {
  abrir: "Abrir",
  cerrar: "Cerrar",
  volumen: "Volumen",
  brillo: "Brillo",
  web: "Web",
  musica: "Música",
  spotify: "Spotify",
  ventana: "Ventana",
  pestana: "Pestaña",
  diagnostico: "Diagnóstico",
  arreglar: "Arreglo",
  voz: "Voz",
};

const time = (t: number) =>
  new Date(t).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });

function splitTrack(title: string): { song: string; artist: string } {
  const i = title.indexOf(" - ");
  return i === -1 ? { song: title, artist: "" } : { artist: title.slice(0, i), song: title.slice(i + 3) };
}

// Icono de la ventana (el que se ve en la barra de tareas): azul normal; rojo y tachado
// con el micrófono silenciado.
const svgIcon = (body: string) =>
  "data:image/svg+xml," + encodeURIComponent(`<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'>${body}</svg>`);
const ICON_ON = svgIcon(
  "<circle cx='16' cy='16' r='13' fill='none' stroke='#59d6ff' stroke-width='2'/><circle cx='16' cy='16' r='6' fill='#a8ecff'/>",
);
const ICON_MUTED = svgIcon(
  "<circle cx='16' cy='16' r='13' fill='none' stroke='#ff6b5e' stroke-width='2.5'/><circle cx='16' cy='16' r='6' fill='#ff6b5e' fill-opacity='0.45'/>"
  + "<line x1='6' y1='26' x2='26' y2='6' stroke='#ff6b5e' stroke-width='3' stroke-linecap='round'/>",
);

function useWindowIcon(muted: boolean) {
  useEffect(() => {
    // Se cambia el <link> entero: algunos navegadores no repintan el icono si sólo cambia el href.
    document.querySelectorAll("link[rel~='icon']").forEach((l) => l.remove());
    const link = document.createElement("link");
    link.rel = "icon";
    link.href = muted ? ICON_MUTED : ICON_ON;
    document.head.appendChild(link);
  }, [muted]);
}

export default function App() {
  const j = useJarvis();
  const [draft, setDraft] = useState("");
  const [settingsOpen, setSettingsOpen] = useState(false);
  const muted = j.settings.muted;
  useWindowIcon(muted);
  const muteKey = j.settings.config.hotkey_mute.split("+").join(" + ");
  const transcript = useRef<HTMLOListElement>(null);
  const [scrolled, setScrolled] = useState(false);
  const awake = j.settings.active;
  // Respuesta inmediata al pulsar Despertar mientras llega el estado real.
  const [pending, setPending] = useState<"wake" | "sleep" | null>(null);
  useEffect(() => setPending(null), [j.state]);
  useEffect(() => {
    if (!pending) return;
    const t = window.setTimeout(() => setPending(null), 4000);
    return () => window.clearTimeout(t);
  }, [pending]);
  const shown: JarvisState =
    pending === "wake" && !awake ? "waking" : pending === "sleep" && awake ? "sleeping" : j.state;

  // El transcript se queda anclado al último turno salvo que el usuario suba a leer.
  const pinned = useRef(true);
  // Instantáneo: un scroll suave emitiría posiciones intermedias que desanclarían la lista.
  const pin = () => {
    const el = transcript.current;
    if (el && pinned.current) el.scrollTop = el.scrollHeight;
  };
  useEffect(pin, [j.turns]);
  useEffect(() => {
    const el = transcript.current;
    if (!el) return;
    // Cambios tardíos de tamaño (fuentes, entradas animadas) no deben dejarlo corto.
    const ro = new ResizeObserver(pin);
    ro.observe(el);
    Array.from(el.children).forEach((c) => ro.observe(c));
    document.fonts?.ready.then(pin);
    return () => ro.disconnect();
  }, [j.turns.length]);
  const onTranscriptScroll = (e: React.UIEvent<HTMLOListElement>) => {
    const el = e.currentTarget;
    setScrolled(el.scrollTop > 2);
    pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 48;
  };

  // Interrumpir como en ChatGPT: botón de parar o Esc mientras piensa o habla.
  const busy = j.state === "thinking" || j.state === "speaking";
  const interrupt = () => j.send({ type: "interrupt" });
  useEffect(() => {
    if (!busy) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        interrupt();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busy]);

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const text = draft.trim();
    if (text && j.send({ type: "text", text })) setDraft("");
  };

  const hint =
    pending === "wake" && !awake ? "Un momento, señor"
      : pending === "sleep" && awake ? "Apagando"
      : muted && awake && j.state === "listening"
        ? `Micrófono silenciado${muteKey ? ` · ${muteKey} para activarlo` : ""}`
      : j.detail
        || (j.state === "listening" && !j.settings.wakeWord ? "Le escucho: dígame qué necesita" : "")
        || STATE_HINT[j.state] || "";

  return (
    <div className="hud" data-state={shown} data-muted={(muted && awake) || undefined}>
      <header className="top">
        <h1 className="wordmark">J.A.R.V.I.S.</h1>
        <p className="link" data-on={j.connected}>
          <span className="dot" aria-hidden="true" />
          {j.connected ? "Conectado" : "Sin conexión, reintentando"}
        </p>
        {j.brain && (
          <p className="link">Cerebro: {j.brain === "claude" ? "Claude" : "Ollama local"}</p>
        )}
        <button type="button" className="link settings-open" onClick={() => setSettingsOpen(true)}
                disabled={!j.connected}>
          <Settings size={15} strokeWidth={1.75} aria-hidden="true" /> Configuración
        </button>
      </header>
      <SettingsDialog open={settingsOpen} onClose={() => setSettingsOpen(false)}
                      settings={j.settings} send={j.send} />

      <section className="side side-left" aria-label="Conversación">
        <h2>Conversación</h2>
        {j.turns.length === 0 ? (
          <p className="empty">
            Aún no hemos hablado. Aplauda dos veces o escríbame abajo.
          </p>
        ) : (
          <ol className="turns" ref={transcript} aria-live="polite" data-scrolled={scrolled || undefined}
              onScroll={onTranscriptScroll}>
            {j.turns.map((t) => (
              <li key={t.id} className="turn" data-role={t.role}>
                <p className="who">
                  {t.role === "user" ? "Tú" : "Jarvis"}
                  <time>
                    {time(t.t)}
                    {t.via === "texto" ? " · escrito" : ""}
                    {t.interrupted ? " · interrumpido" : ""}
                  </time>
                </p>
                <p className="said" data-streaming={t.streaming || undefined}>{t.text}</p>
              </li>
            ))}
          </ol>
        )}
      </section>

      <main className="core">
        <div className="orb-wrap">
          <Orb state={shown} levels={j.levels} />
        </div>
        <p className="state" role="status">
          {STATE_LABEL[shown]}
          <span className="hint">{hint}</span>
        </p>

        <form className="ask" onSubmit={submit}>
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="Escribe a Jarvis…"
            aria-label="Mensaje para Jarvis"
            disabled={!j.connected}
            maxLength={2000}
          />
          {busy && !draft.trim() ? (
            <button className="icon send stop" type="button" onClick={interrupt}
                    aria-label="Interrumpir (Esc)" title="Interrumpir (Esc)">
              <Square size={14} strokeWidth={0} fill="currentColor" />
            </button>
          ) : (
            <button className="icon send" type="submit" aria-label="Enviar" disabled={!j.connected || !draft.trim()}>
              <ArrowUp size={18} strokeWidth={2} />
            </button>
          )}
        </form>
        <div className="controls">
          <button className="wake" aria-pressed={awake}
                  onClick={() => j.send({ type: "power", on: !awake }) && setPending(awake ? "sleep" : "wake")}
                  disabled={!j.connected || pending !== null}>
            <Power size={16} strokeWidth={1.75} /> {awake ? "Apagar" : "Iniciar"}
          </button>
          <button className="wake mute" aria-pressed={muted}
                  onClick={() => j.send({ type: "mute", on: !muted })}
                  disabled={!j.connected}
                  title={`${muted ? "Activar" : "Silenciar"} el micrófono${muteKey ? ` (${muteKey})` : ""}`}>
            {muted ? <MicOff size={16} strokeWidth={1.75} /> : <Mic size={16} strokeWidth={1.75} />}
            {muted ? "Micro silenciado" : "Silenciar micro"}
          </button>
          <button className="wake mode" aria-pressed={j.settings.claps}
                  onClick={() => j.send({ type: "claps", on: !j.settings.claps })}
                  disabled={!j.connected}
                  title="Con el modo activado, dos aplausos ponen Back In Black y Jarvis saluda">
            <Hand size={16} strokeWidth={1.75} /> Modo aplausos {j.settings.claps ? "sí" : "no"}
          </button>
          <button className="wake mode" aria-pressed={j.settings.wakeWord}
                  onClick={() => j.send({ type: "wake_word", on: !j.settings.wakeWord })}
                  disabled={!j.connected}
                  title="Sí: sólo obedece frases que empiezan por «Jarvis». No: atiende cualquier orden que oiga">
            <Mic size={16} strokeWidth={1.75} /> Decir «Jarvis» {j.settings.wakeWord ? "sí" : "no"}
          </button>
        </div>
      </main>

      <aside className="side side-right" aria-label="Estado del equipo">
        <SystemPanel stats={j.stats} />
        <MusicPanel music={j.music} onMedia={(cmd) => j.send({ type: "media", cmd })} connected={j.connected} />
        <ActionsPanel actions={j.actions} onSeen={j.markSeen} />
      </aside>
    </div>
  );
}

function Meter({ label, value, extra }: { label: string; value?: number; extra?: string }) {
  const v = value ?? 0;
  return (
    <div className="meter">
      <dt>{label}</dt>
      <dd>
        {value === undefined ? "—" : `${Math.round(v)} %`}
        {extra && <span className="extra">{extra}</span>}
      </dd>
      <span className="track" aria-hidden="true">
        <span className="fill" style={{ transform: `scaleX(${Math.min(1, v / 100)})` }} />
      </span>
    </div>
  );
}

function SystemPanel({ stats }: { stats: Stats }) {
  return (
    <section className="panel">
      <h2>Sistema</h2>
      <dl className="meters">
        <Meter label="CPU" value={stats.cpu} />
        <Meter label="GPU" value={stats.gpu} extra={stats.gpu_temp !== undefined ? `${stats.gpu_temp} °C` : undefined} />
        <Meter label="RAM" value={stats.ram}
               extra={stats.ram_used !== undefined ? `${stats.ram_used} / ${stats.ram_total} GB` : undefined} />
        <Meter label="VRAM" value={stats.vram} />
        {stats.battery !== undefined && (
          <Meter label="Batería" value={stats.battery} extra={stats.plugged ? "cargando" : undefined} />
        )}
      </dl>
    </section>
  );
}

function MusicPanel({ music, onMedia, connected }: {
  music: { title: string; open: boolean; playing: boolean; device?: string };
  onMedia: (cmd: string) => void;
  connected: boolean;
}) {
  const { song, artist } = splitTrack(music.title);
  return (
    <section className="panel">
      <h2>Música</h2>
      {music.playing ? (
        <p className="track-name">
          {song}
          {artist && <span>{artist}</span>}
          {music.device && <span className="device">en {music.device}</span>}
        </p>
      ) : (
        <p className="muted">{music.open ? "Spotify en pausa" : "Spotify cerrado"}</p>
      )}
      <div className="transport">
        <button className="icon" aria-label="Anterior" onClick={() => onMedia("anterior")} disabled={!connected || !music.open}>
          <SkipBack size={16} strokeWidth={1.75} />
        </button>
        <button className="icon" aria-label={music.playing ? "Pausa" : "Reproducir"}
                onClick={() => onMedia(music.playing ? "pausa" : "play")} disabled={!connected || !music.open}>
          {music.playing ? <Pause size={16} strokeWidth={1.75} /> : <Play size={16} strokeWidth={1.75} />}
        </button>
        <button className="icon" aria-label="Siguiente" onClick={() => onMedia("siguiente")} disabled={!connected || !music.open}>
          <SkipForward size={16} strokeWidth={1.75} />
        </button>
      </div>
    </section>
  );
}

function ActionsPanel({ actions, onSeen }: { actions: ActionEntry[]; onSeen: (id: number) => void }) {
  return (
    <section className="panel panel-actions">
      <h2>Acciones</h2>
      {actions.length === 0 ? (
        <p className="muted">Nada ejecutado todavía.</p>
      ) : (
        <ul className="actions">
          {actions.map((a) => (
            <li key={a.id} className="action" data-ok={a.ok} data-unseen={!a.seen || undefined}
                onMouseEnter={() => !a.seen && onSeen(a.id)} onFocus={() => !a.seen && onSeen(a.id)}
                tabIndex={a.seen ? undefined : 0}>
              {a.ok ? <Check size={15} strokeWidth={2} aria-label="Hecho" /> : <X size={15} strokeWidth={2} aria-label="Falló" />}
              <span className="what">
                <b>{ACTION_VERB[a.kind] ?? a.kind}</b> {a.label}
                {!a.ok && a.detail && <span className="why">{a.detail}</span>}
              </span>
              <time>{time(a.t)}</time>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
