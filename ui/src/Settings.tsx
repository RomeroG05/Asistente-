import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import type { Config, Settings } from "./useJarvis";

type Send = (cmd: Record<string, unknown>) => boolean;

const SENSITIVITY: [Config["sensitivity"], string][] = [
  ["baja", "Baja"], ["normal", "Normal"], ["alta", "Alta"],
];
const RATES: [string, string][] = [
  ["-10%", "Lenta"], ["+0%", "Normal"], ["+5%", "Ágil"], ["+15%", "Rápida"], ["+25%", "Muy rápida"],
];
const DUCK: [number, string][] = [
  [0.1, "10 %"], [0.2, "20 %"], [0.35, "35 %"], [0.5, "50 %"], [1, "Sin bajar"],
];
const SHORTCUTS: { key: "hotkey_mute" | "hotkey_power"; name: string; label: string; help: string }[] = [
  { key: "hotkey_mute", name: "silenciar", label: "Silenciar / activar micrófono",
    help: "Suena un tono grave al silenciar y uno agudo al activar." },
  { key: "hotkey_power", name: "encender", label: "Iniciar / apagar la escucha",
    help: "Como el botón Iniciar: apagado, el micrófono queda cerrado." },
];

/** "KeyM" -> "M", "Digit5" -> "5", "F9" -> "F9"... null si la tecla no vale para un atajo. */
function keyName(code: string): string | null {
  if (/^Key[A-Z]$/.test(code)) return code.slice(3);
  if (/^Digit\d$/.test(code)) return code.slice(5);
  if (/^F([1-9]|1\d|2[0-4])$/.test(code)) return code;
  const named: Record<string, string> = {
    Space: "Space", Pause: "Pause", Insert: "Insert", Delete: "Delete", Home: "Home", End: "End",
    PageUp: "PageUp", PageDown: "PageDown", ArrowUp: "Up", ArrowDown: "Down", ArrowLeft: "Left",
    ArrowRight: "Right", ScrollLock: "ScrollLock",
  };
  return named[code] ?? null;
}

const SHOWN: Record<string, string> = { Space: "Espacio", Up: "↑", Down: "↓", Left: "←", Right: "→" };

function Keys({ combo }: { combo: string }) {
  if (!combo) return <span className="no-key">Sin atajo</span>;
  return (
    <span className="keys">
      {combo.split("+").map((k, i) => <kbd key={i}>{SHOWN[k] ?? k}</kbd>)}
    </span>
  );
}

function Segmented<T extends string | number>({ label, value, options, onChange }: {
  label: string; value: T; options: [T, string][]; onChange: (v: T) => void;
}) {
  return (
    <div className="setting">
      <span className="setting-label" id={`lbl-${label}`}>{label}</span>
      <div className="segmented" role="radiogroup" aria-labelledby={`lbl-${label}`}>
        {options.map(([v, text]) => (
          <button key={String(v)} type="button" role="radio" aria-checked={v === value}
                  onClick={() => v !== value && onChange(v)}>
            {text}
          </button>
        ))}
      </div>
    </div>
  );
}

function Switch({ label, help, on, onChange }: {
  label: string; help: string; on: boolean; onChange: (on: boolean) => void;
}) {
  return (
    <div className="setting setting-row">
      <span>
        <span className="setting-label">{label}</span>
        <span className="setting-help">{help}</span>
      </span>
      <button type="button" role="switch" aria-checked={on} aria-label={label}
              className="switch" onClick={() => onChange(!on)}>
        <span className="knob" />
      </button>
    </div>
  );
}

function Shortcut({ label, help, combo, error, onChange }: {
  label: string; help: string; combo: string; error?: string; onChange: (combo: string) => void;
}) {
  const [recording, setRecording] = useState(false);
  const [hint, setHint] = useState("");
  const btn = useRef<HTMLButtonElement>(null);

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (!recording) return;
    e.preventDefault();
    e.stopPropagation(); // Esc cancela la grabación sin cerrar la ventana
    if (e.code === "Escape") {
      setRecording(false);
      setHint("");
      return;
    }
    const key = keyName(e.code);
    if (!key) return; // sólo se pulsó Ctrl, Alt o Mayús: esperamos a la tecla
    const mods = [e.ctrlKey && "Ctrl", e.altKey && "Alt", e.shiftKey && "Shift"].filter(Boolean) as string[];
    if (!mods.length && !/^F\d+$|^Pause$|^ScrollLock$/.test(key)) {
      setHint("Añada Ctrl o Alt: una tecla sola se dispararía al escribir.");
      return;
    }
    setRecording(false);
    setHint("");
    onChange([...mods, key].join("+"));
  };

  return (
    <div className="setting shortcut">
      <span>
        <span className="setting-label">{label}</span>
        <span className="setting-help">{help}</span>
      </span>
      <div className="shortcut-row">
        <button ref={btn} type="button" className="key-capture" data-recording={recording || undefined}
                onClick={() => { setRecording((r) => !r); setHint(""); }}
                onKeyDown={onKeyDown} onBlur={() => setRecording(false)}
                aria-label={recording ? "Pulse la combinación de teclas" : `Cambiar atajo: ${combo || "sin atajo"}`}>
          {recording ? <span className="no-key">Pulse la combinación…</span> : <Keys combo={combo} />}
        </button>
        {combo && !recording && (
          <button type="button" className="text-btn" onClick={() => onChange("")}>Quitar</button>
        )}
      </div>
      {(hint || error) && <p className="setting-error" role="alert">{hint || `No disponible: ${error}.`}</p>}
    </div>
  );
}

export function SettingsDialog({ open, onClose, settings, send }: {
  open: boolean; onClose: () => void; settings: Settings; send: Send;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);

  const c = settings.config;
  const set = (key: keyof Config, value: unknown) => send({ type: "config", key, value });
  const voices = Object.entries(settings.voices);

  return (
    <dialog ref={ref} className="settings" onClose={onClose} aria-labelledby="settings-title"
            onClick={(e) => e.target === ref.current && onClose()}>
      <div className="settings-body">
        <header className="settings-head">
          <h2 id="settings-title">Configuración</h2>
          <button type="button" className="icon" onClick={onClose} aria-label="Cerrar configuración">
            <X size={16} strokeWidth={1.75} />
          </button>
        </header>

        <section>
          <h3>Escucha</h3>
          <Switch label="Decir «Jarvis»" on={settings.wakeWord}
                  help="Sí: sólo obedece frases que empiezan por «Jarvis». No: atiende cualquier orden que oiga."
                  onChange={(on) => send({ type: "wake_word", on })} />
          <Switch label="Modo aplausos" on={settings.claps}
                  help="Dos aplausos ponen Back In Black y Jarvis saluda."
                  onChange={(on) => send({ type: "claps", on })} />
          <Segmented label="Sensibilidad del micrófono" value={c.sensitivity} options={SENSITIVITY}
                     onChange={(v) => set("sensitivity", v)} />
          <p className="setting-help">Alta: le oye hablando bajo, pero también más ruido de fondo.</p>
        </section>

        <section>
          <h3>Voz</h3>
          <div className="setting">
            <label className="setting-label" htmlFor="voice">Voz de Jarvis</label>
            <select id="voice" value={c.voice} onChange={(e) => set("voice", e.target.value)}>
              {voices.length === 0 && <option value={c.voice}>{c.voice}</option>}
              {voices.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
            </select>
          </div>
          <Segmented label="Velocidad al hablar" value={c.rate} options={RATES} onChange={(v) => set("rate", v)} />
        </section>

        <section>
          <h3>Música</h3>
          <Segmented label="Volumen de la música mientras Jarvis habla" value={c.duck} options={DUCK}
                     onChange={(v) => set("duck", v)} />
        </section>

        <section>
          <h3>Atajos de teclado</h3>
          <p className="setting-help">Funcionan aunque la ventana de Jarvis no esté delante. Pulse el atajo para cambiarlo.</p>
          {SHORTCUTS.map((s) => (
            <Shortcut key={s.key} label={s.label} help={s.help} combo={c[s.key]}
                      error={settings.hotkeyErrors[s.name]} onChange={(combo) => set(s.key, combo)} />
          ))}
        </section>
      </div>
    </dialog>
  );
}
